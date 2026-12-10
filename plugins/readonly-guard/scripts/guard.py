"""PreToolUse guard: keep an agent read-only against systems you name.

Reads `.claude/readonly-guard.json` from the project (and `~/.claude/readonly-guard.json`
if present, merged) and refuses, before it runs, any tool call that would write to a
protected system, call a forbidden endpoint, use a forbidden tool or read a protected
secret file. A `deny` from a PreToolUse hook holds in every permission mode, including
bypassPermissions.

    python guard.py                         # hook mode: payload on stdin
    python guard.py --explain               # show the rules in force here
    python guard.py --check "curl -X POST https://api.example.com/v1/x"
    python guard.py --check '{"url": "https://..."}' --tool WebFetch

This is a seatbelt against an agent's mistakes, not a sandbox against an adversary: a
command that builds a URL at run time, or a script that writes on its own, is invisible
to it. Pair it with read-only credentials wherever the system offers them.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import glob
import os
import posixpath
import re
import shlex
import sys
from pathlib import Path
from urllib.parse import unquote

CONFIG_NAME = "readonly-guard.json"
SHELL_TOOLS = {"Bash", "PowerShell"}
FILE_TOOLS = {"Read": "file_path", "Edit": "file_path", "Write": "file_path",
              "MultiEdit": "file_path", "NotebookEdit": "notebook_path",
              "NotebookRead": "notebook_path"}
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_ONLY_TOOLS = {"Read", "Grep", "Glob", "LS", "TodoWrite"}
WALK_LIMIT = 20000         # files a Grep-scope check may visit before it gives up and asks
GLOB_LIMIT = 500
SKIP_DIRS = {".git"}
UNVERIFIABLE = "<unverifiable>"
# Fallback when the config is unreadable: the usual secret files stay closed regardless.
BUILTIN_SECRETS = [".env", ".env.*", "*.pem", "*.key", "id_rsa", "id_ed25519"]

SYSTEM_KEYS = {"name", "why", "hosts", "clients", "direct", "allow_methods", "allow_paths",
               "deny_paths", "scan_code", "action"}
TOP_KEYS = {"$schema", "version", "systems", "deny_tools", "protect_files", "deny_patterns",
            "scan_code_exclude"}
DEFAULT_CODE_EXCLUDE = ["*.md", "*.txt", "*.rst", "readonly-guard.json"]

TOKEN_SPLIT = re.compile(r"""[\s;|&<>()'"`=,]+""")
LEADING_ENV = r"^\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(?:env\s+)?"


class ConfigError(Exception):
    pass


# ------------------------------------------------------------------------ config

def _str_list(value, where: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"{where} must be a list of non-empty strings")
    return value


def _action(value, where: str) -> str:
    if value in (None, "deny"):
        return "deny"
    if value == "ask":
        return "ask"
    raise ConfigError(f"{where}.action must be \"deny\" or \"ask\"")


def parse_config(data, source: str, base: Path) -> dict:
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: top level must be an object")
    unknown = set(data) - TOP_KEYS
    if unknown:
        raise ConfigError(f"{source}: unknown key(s) {sorted(unknown)}")

    systems = []
    for i, raw in enumerate(data.get("systems") or []):
        where = f"{source}: systems[{i}]"
        if not isinstance(raw, dict):
            raise ConfigError(f"{where} must be an object")
        bad = set(raw) - SYSTEM_KEYS
        if bad:
            raise ConfigError(f"{where}: unknown key(s) {sorted(bad)}")
        if not raw.get("name"):
            raise ConfigError(f"{where}: name is required")
        hosts = [h.lower() for h in _str_list(raw.get("hosts"), f"{where}.hosts")]
        clients = _str_list(raw.get("clients"), f"{where}.clients")
        if not hosts and not clients:
            raise ConfigError(f"{where}: give at least one of hosts, clients")
        direct = raw.get("direct", "allow")
        if direct not in ("allow", "deny"):
            raise ConfigError(f"{where}.direct must be \"allow\" or \"deny\"")
        if direct == "deny" and not clients:
            raise ConfigError(f"{where}: direct \"deny\" needs clients (the approved way in)")
        systems.append({
            "name": str(raw["name"]), "why": str(raw.get("why") or ""),
            "hosts": hosts, "clients": clients, "direct": direct,
            "allow_methods": [m.upper() for m in _str_list(raw.get("allow_methods"),
                                                           f"{where}.allow_methods")],
            "allow_paths": _str_list(raw.get("allow_paths"), f"{where}.allow_paths"),
            "deny_paths": _str_list(raw.get("deny_paths"), f"{where}.deny_paths"),
            "scan_code": bool(raw.get("scan_code", False)),
            "action": _action(raw.get("action"), where),
        })

    patterns = []
    for i, raw in enumerate(data.get("deny_patterns") or []):
        where = f"{source}: deny_patterns[{i}]"
        if not isinstance(raw, dict) or not isinstance(raw.get("regex"), str):
            raise ConfigError(f"{where} must be an object with a regex")
        try:
            rx = re.compile(raw["regex"], re.I)
        except re.error as exc:
            raise ConfigError(f"{where}: bad regex ({exc})") from None
        patterns.append({"rx": rx, "regex": raw["regex"], "why": str(raw.get("why") or ""),
                         "tools": _str_list(raw.get("tools"), f"{where}.tools") or ["*"],
                         "action": _action(raw.get("action"), where)})

    tools = []
    for i, raw in enumerate(data.get("deny_tools") or []):
        where = f"{source}: deny_tools[{i}]"
        if isinstance(raw, str):
            raw = {"tool": raw}
        if not isinstance(raw, dict) or not isinstance(raw.get("tool"), str):
            raise ConfigError(f"{where} must be a tool name glob or an object with tool")
        tools.append({"tool": raw["tool"], "why": str(raw.get("why") or ""),
                      "action": _action(raw.get("action"), where)})

    return {
        "systems": systems,
        "deny_tools": tools,
        "protect_files": [(p, base) for p in _str_list(data.get("protect_files"),
                                                      f"{source}: protect_files")],
        "deny_patterns": patterns,
        "scan_code_exclude": _str_list(data.get("scan_code_exclude"),
                                       f"{source}: scan_code_exclude") or DEFAULT_CODE_EXCLUDE,
    }


def config_files(project: Path) -> list:
    home = Path.home() / ".claude" / CONFIG_NAME
    project_file = project / ".claude" / CONFIG_NAME
    files = [project_file]
    if home.resolve() != project_file.resolve():
        files.append(home)
    return [f for f in files if f.is_file()]


def load_rules(project: Path):
    """Merged rules from every config in force, or raise ConfigError naming the file."""
    merged = {"systems": [], "deny_tools": [], "protect_files": [], "deny_patterns": [],
              "scan_code_exclude": [], "sources": []}
    for path in config_files(project):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ConfigError(f"{path}: not valid JSON ({exc})") from None
        # Relative protect_files globs are relative to the project that owns the file.
        base = path.parent.parent
        rules = parse_config(data, str(path), base)
        for key in ("systems", "deny_tools", "protect_files", "deny_patterns",
                    "scan_code_exclude"):
            merged[key] += rules[key]
        merged["sources"].append(str(path))
    return merged if merged["sources"] else None


# ---------------------------------------------------------------------- matching

def _norm(path: str) -> str:
    return path.replace("\\", "/")


def split_segments(command: str) -> list:
    """Command segments, split on ; & && || | newline $( ` ( ) and { } groups, but only
    outside quotes, so `curl "https://h/x;" -X POST` stays one segment."""
    segments, buf, quote, i = [], [], None, 0
    while i < len(command):
        ch = command[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < len(command):
                buf.append(command[i:i + 2])
                i += 2
                continue
            if ch == quote:
                quote = None
            buf.append(ch)
            i += 1
            continue
        if ch in "'\"":
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < len(command):
            buf.append(command[i:i + 2])
            i += 2
            continue
        two = command[i:i + 2]
        if two in ("&&", "||", "$("):
            segments.append("".join(buf))
            buf = []
            i += 2
            continue
        if ch in ";&|\n\r`()" or (ch in "{}" and (i == 0 or command[i - 1].isspace())
                                    and (i + 1 == len(command) or command[i + 1] in " \t;\n")):
            segments.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    segments.append("".join(buf))
    return [seg for seg in segments if seg.strip()]


NAIVE_SEPARATORS = re.compile(r"&&|\|\||\$\(|[;&|\n\r`(){}#]")


def all_segments(command: str) -> list:
    """Two readings of the command: quote-aware, and naive (split on every separator
    character, quotes or not). Checks run on both and a refusal from either wins, so a
    quoting trick that fools one reading is caught by the other."""
    out = split_segments(command)
    for seg in NAIVE_SEPARATORS.split(command):
        if seg.strip() and seg not in out:
            out.append(seg)
    return out


def _shell_words(text: str) -> list:
    """Words as the shell would see them (quotes and escapes resolved); a crude split if
    the text does not parse, which only ever yields more candidates, never fewer."""
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return [t for t in TOKEN_SPLIT.split(text.replace("\\", "")) if t]


def _shell_words_all(text: str) -> list:
    """Shell words, plus the same text read with backslashes as Windows path separators:
    two readings, so a check matches whichever one the real shell would use."""
    windows = re.sub(r"\\(?![\"'\s$`])", "/", text)
    words = _shell_words(text)
    return words + [w for w in _shell_words(windows) if w not in words]


def _segments(path: str) -> list:
    """Path segments after percent-decoding and dot-segment removal, so `%2e%2e` and
    `a/../b` cannot dodge a pattern."""
    path = path.split("?", 1)[0].split("#", 1)[0]
    for _ in range(3):  # double-encoding
        decoded = unquote(path)
        if decoded == path:
            break
        path = decoded
    path = posixpath.normpath("/" + _norm(path))
    return [s for s in path.split("/") if s and s != "."]


def path_matches(path: str, pattern: str) -> bool:
    """True if any trailing run of path segments matches the glob.

    `parameters/write-*` matches `/v1/parameters/write-data`; a pattern names the
    endpoint, wherever the API mounts it."""
    segs = _segments(path)
    pat = pattern.strip("/").lower()
    return any(fnmatch.fnmatchcase("/".join(segs[i:]).lower(), pat) for i in range(len(segs)))


def _segment_glob(pattern: str) -> re.Pattern:
    """Glob where `*` stays inside one path segment and `**` spans any number."""
    out = []
    for part in re.split(r"(\*\*|\*|\?)", pattern.strip("/").lower()):
        out.append({"**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part)))
    return re.compile("".join(out) + r"\Z")


def path_allowed(path: str, pattern: str) -> bool:
    """Allowlist match: stricter than path_matches, so `device/*` does not let
    `device/7/attributes/shared` through."""
    segs = _segments(path)
    rx = _segment_glob(pattern)
    return any(rx.match("/".join(segs[i:]).lower()) for i in range(len(segs)))


def file_protected(raw_path: str, rules: dict, project: Path):
    if not raw_path:
        return None
    if any(ch in raw_path for ch in "*?["):
        # A shell glob: protected if anything it can expand to is.
        base = raw_path if Path(raw_path).is_absolute() else str(project / raw_path)
        expanded = glob.glob(base, recursive=True)
        if len(expanded) > GLOB_LIMIT:
            return UNVERIFIABLE
        for hit_path in expanded:
            found = file_protected(hit_path, rules, project)
            if found:
                return found
        return None
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = project / candidate
    full = _norm(os.path.normpath(str(candidate))).lower()
    name = full.rsplit("/", 1)[-1]
    for pattern, base in rules["protect_files"]:
        pat = _norm(pattern).lower()
        if "/" not in pat:
            if fnmatch.fnmatchcase(name, pat):
                return pattern
            continue
        anchored = pat if Path(pattern).is_absolute() else \
            _norm(os.path.normpath(str(base))).lower() + "/" + pat.lstrip("./")
        if fnmatch.fnmatchcase(full, anchored) or fnmatch.fnmatchcase(full, "*/" + pat.lstrip("./")):
            return pattern
    return None


def grep_reaches_protected(tool_input: dict, rules: dict, project: Path):
    """A Grep over a directory reads every file in it: refuse when that includes a
    protected one the Grep's own glob does not rule out."""
    pattern_glob = str(tool_input.get("glob") or "")
    if "{" in pattern_glob:
        pattern_glob = ""  # brace sets are not fnmatch: check every file instead
    if pattern_glob:
        for pattern, _ in rules["protect_files"]:
            name_pat = _norm(pattern).rsplit("/", 1)[-1]
            if fnmatch.fnmatchcase(name_pat.lower(), pattern_glob.lower()) or \
                    fnmatch.fnmatchcase(pattern_glob.lower(), name_pat.lower()):
                return pattern
    root = Path(str(tool_input.get("path") or "") or project)
    if not root.is_absolute():
        root = project / root
    if root.is_file():
        return file_protected(str(root), rules, project)
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            seen += 1
            if pattern_glob and not fnmatch.fnmatchcase(name, pattern_glob.rsplit("/", 1)[-1]):
                continue
            found = file_protected(os.path.join(dirpath, name), rules, project)
            if found:
                return found
        if seen > WALK_LIMIT:
            return UNVERIFIABLE
    return None


CURL_ARG_SHORT = set("AbcCdDeEFHKmoqrTuUwxXyYz")


def _curl_method(tokens: list):
    method, implied = None, None
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("--"):
            name, _, value = tok[2:].partition("=")
            if name == "request":
                method = (value or (tokens[i + 1] if i + 1 < len(tokens) else "")).upper()
            elif name.startswith(("data", "form")) or name == "json":
                implied = implied or "POST"
            elif name == "upload-file":
                implied = "PUT"
            elif name == "head":
                implied = "HEAD"
            elif name == "get":
                implied = "GET"
            elif name == "config":
                return None
        elif tok.startswith("-") and len(tok) > 1:
            # Clustered short options: -sXPOST, -sd@file, -sX POST.
            for j, ch in enumerate(tok[1:], start=1):
                if ch == "K":
                    return None  # options read from a config file we do not see
                if ch in CURL_ARG_SHORT:
                    arg = tok[j + 1:] or (tokens[i + 1] if i + 1 < len(tokens) else "")
                    if ch == "X":
                        method = arg.upper()
                    elif ch in "dF":
                        implied = implied or "POST"
                    elif ch == "T":
                        implied = "PUT"
                    break
                if ch == "I":
                    implied = "HEAD"
                elif ch == "G":
                    implied = "GET"
        i += 1
    return method or implied or "GET"


def detect_method(command: str):
    """HTTP method of a curl / wget / httpie / PowerShell call, or None when the command
    talks to the host some other way (a script, a language one-liner)."""
    c = command
    tool_word = re.match(LEADING_ENV + r"(?:\S*[/\\])?(curl|wget|https?|xh|Invoke-RestMethod|"
                         r"Invoke-WebRequest|irm|iwr)(?:\.exe)?(?=\s|$)", c, re.I)
    if not tool_word:
        return None  # a script or one-liner: its method cannot be read off the command
    if re.match(r"^\s*(?:[A-Za-z_]\w*=\S*\s+)*?(?:CURL_HOME|HOME|XDG_CONFIG_HOME)=", c):
        return None  # points curl at a different .curlrc
    if tool_word.group(1).lower() == "curl":
        return _curl_method(_shell_words(c)[1:])
    m = re.search(r"-Method\s+['\"]?([A-Za-z]+)", c, re.I)
    if m:
        return m.group(1).upper()
    if re.search(r"\b(Invoke-RestMethod|Invoke-WebRequest|irm|iwr)\b", c, re.I):
        return "POST" if re.search(r"\s-Body\s", c, re.I) else "GET"
    m = re.search(r"--method[=\s]['\"]?([A-Za-z]+)", c)
    if m and re.search(r"\bwget\b", c):
        return m.group(1).upper()
    if re.search(r"\bwget\b", c):
        return "POST" if re.search(r"--post-(data|file)", c) else "GET"
    m = re.search(r"\b(?:https?|http|xh)\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b", c)
    if m:
        return m.group(1).upper()
    if re.search(r"\b(?:https?|http|xh)\s+(?:-\S+\s+)*\S", c):
        return "GET"
    return None


def _invokes(segment: str, client: str):
    """The rest of the segment if it *is* an invocation of client, else None."""
    m = re.match(LEADING_ENV + re.escape(client) + r"(?=\s|$)", segment)
    return segment[m.end():] if m else None


def _host_paths(text: str, host: str) -> list:
    """Paths used on host, with or without a scheme; '/' when it is named bare."""
    rx = re.compile(r"(?<![\w.-])" + re.escape(host) + r"\.?(?::\d+)?(/[^\s'\"`<>|;)\\]*)?",
                    re.I)
    return [m.group(1) or "/" for m in rx.finditer(text)]


def _code_of(tool: str, tool_input: dict) -> str:
    if tool == "Write":
        return str(tool_input.get("content") or "")
    if tool == "Edit":
        return str(tool_input.get("new_string") or "")
    if tool == "MultiEdit":
        return "\n".join(str(e.get("new_string") or "") for e in tool_input.get("edits") or []
                         if isinstance(e, dict))
    if tool == "NotebookEdit":
        return str(tool_input.get("new_source") or "")
    return ""


def _code_tokens(code: str) -> list:
    return re.findall(r"[A-Za-z0-9_.~/{}:-]*[A-Za-z][A-Za-z0-9_.~/{}:-]*", code)


def _is_self_test(command: str) -> bool:
    """`python <this guard.py> --explain|--check ...` and nothing else: read-only, used by
    the setup skill to prove a config. No shell metacharacters, no second command."""
    if re.search(r"[\n\r;&|<>()`$#{}]", command):
        return False
    words = _shell_words(re.sub(r"\\(?![\"'\s$`])", "/", command)) if os.name == "nt" \
        else _shell_words(command)
    return (len(words) >= 3
            and re.fullmatch(r"(?:python3?|py)(?:\.exe)?", words[0], re.I) is not None
            and os.path.realpath(_norm(words[1]) if os.name == "nt" else words[1])
            == os.path.realpath(__file__)
            and words[2] in ("--explain", "--check"))


def _self_protection(tool: str, tool_input: dict, text: str, is_shell: bool):
    """Changing the guard itself, its config or the setting that enables it is the
    user's call: never silent, whatever the config says."""
    plugin_root = _norm(os.environ.get("CLAUDE_PLUGIN_ROOT") or
                        str(Path(__file__).resolve().parent.parent)).lower()
    data_dir = _norm(os.environ.get("CLAUDE_PLUGIN_DATA") or "").lower()
    plugin_root = _norm(os.path.realpath(plugin_root)).lower()
    if tool in WRITE_TOOLS:
        raw = str(tool_input.get(FILE_TOOLS.get(tool, "file_path")) or "")
        for target in {_norm(raw).lower(), _norm(os.path.realpath(raw) if raw else "").lower()}:
            name = target.rsplit("/", 1)[-1]
            if name == CONFIG_NAME or target.startswith(plugin_root) or \
                    (data_dir and target.startswith(data_dir)):
                return "this changes readonly-guard itself or its rules"
            if re.fullmatch(r"settings(\.local)?\.json", name) and "/.claude" in target:
                return "this changes Claude Code settings, which can switch readonly-guard off"
    if is_shell:
        low = _norm(" ".join(_shell_words_all(text)) + " " + text + " "
                    + re.sub(r"[\\'\"]", "", text)).lower()
        if CONFIG_NAME in low or "readonly-guard" in low or plugin_root in low or \
                (data_dir and data_dir in low):
            return "this command touches readonly-guard, its rules or its data"
        if re.search(r"\.claude[/\\]settings(\.local)?\.json", low) and \
                re.search(r"(>|\btee\b|\bsed\b.*-i|\bmv\b|\bcp\b|\brm\b|set-content|"
                          r"out-file|add-content|remove-item)", low):
            return "this command may rewrite Claude Code settings, which can switch readonly-guard off"
    return None


def evaluate(tool: str, tool_input: dict, rules: dict, project: Path):
    """Return (action, reason) for the first rule the call breaks, or None."""
    findings = []

    def hit(action, reason):
        findings.append((action, reason))

    is_shell = tool in SHELL_TOOLS
    command = str(tool_input.get("command") or "") if is_shell else ""
    text = command if is_shell else json.dumps(tool_input, ensure_ascii=False)
    for rule in rules["deny_tools"]:
        if fnmatch.fnmatchcase(tool, rule["tool"]):
            hit(rule["action"], f"the tool {tool} is not allowed here"
                + (f" ({rule['why']})" if rule["why"] else ""))
    if is_shell and _is_self_test(command) and not findings:
        return None
    guarded = _self_protection(tool, tool_input, text, is_shell)
    if guarded:
        hit("ask", guarded)

    path_key = FILE_TOOLS.get(tool)
    candidates = []
    if path_key:
        candidates = [str(tool_input.get(path_key) or "")]
    elif tool in ("Grep", "Glob"):
        found = grep_reaches_protected(tool_input, rules, project) if rules["protect_files"] \
            else None
        if found == UNVERIFIABLE:
            hit("ask", "this search is too wide to check against the protected files")
        elif found:
            hit("deny", f"this search would read files protected by {found!r}; narrow it "
                "with a path or glob that leaves them out")
    elif is_shell:
        unquoted = command.replace('"', "").replace("'", "").replace("\\\n", "")
        candidates = [t for t in _shell_words_all(command) + TOKEN_SPLIT.split(unquoted)
                      if t and not t.startswith("-")]
    too_wide = None
    for cand in candidates:
        pattern = file_protected(cand, rules, project) if cand else None
        if pattern == UNVERIFIABLE:
            too_wide = too_wide or cand
            continue
        if pattern:
            hit("deny", f"{cand} is a protected file (matches {pattern!r}); its contents "
                "must not be read, printed, copied or changed")
            break

    if too_wide:
        hit("ask", f"{too_wide} expands to too many files to check against the protected ones")

    for rule in rules["deny_patterns"]:
        if any(fnmatch.fnmatchcase(tool, t) for t in rule["tools"]) and rule["rx"].search(text):
            hit(rule["action"], rule["why"] or f"the call matches the forbidden pattern "
                f"{rule['regex']!r}")

    segments = all_segments(command) if is_shell else [text]
    # Anything that redirects curl/wget to options we cannot see makes every method in
    # this command unverifiable.
    # Any change to the environment in the same command counts: it may point curl or
    # wget at a config file we do not see.
    hidden_options = is_shell and re.search(
        r"(?:^|\s)(?:-K|--config)(?:\s|=|$)"
        r"|(?:^|[\s;&|(`{])(?:export|declare|typeset|local|readonly|read|set|setx|source|\.)\s"
        r"|printf\s+-v|\benv:|SetEnvironmentVariable|(?:^|[\s;&|(`{])[A-Za-z_]\w*\+?=(?=\S)"
        r"|\b(?:CURL_HOME|XDG_CONFIG_HOME|WGETRC|HOME|USERPROFILE|APPDATA)\b", command, re.I)
    for system in rules["systems"]:
        label = system["name"] + (f" ({system['why']})" if system["why"] else "")
        paths, first_args = [], []
        for segment in segments:
            seg_lower = segment.lower()
            seg_hosts = [h for h in system["hosts"] if h in seg_lower]
            client_rest = None
            if is_shell:
                for client in system["clients"]:
                    client_rest = _invokes(segment, client)
                    if client_rest is not None:
                        break
            if client_rest is not None:
                args = [t for t in _shell_words_all(client_rest) if t and not t.startswith("-")]
                paths += args
                for host in seg_hosts:
                    paths += _host_paths(segment, host)
                if args:
                    first_args.append(args[0])
                continue
            if not seg_hosts:
                continue
            if system["direct"] == "deny":
                hit(system["action"], f"{label}: reach it only through "
                    f"{' or '.join(repr(c) for c in system['clients'])}, not directly")
                continue
            for host in seg_hosts:
                paths += _host_paths(segment, host)
            if system["allow_methods"]:
                method = "GET" if tool == "WebFetch" else None if hidden_options \
                    else detect_method(segment) if is_shell else None
                if is_shell and method is None:
                    hit(system["action"], f"{label}: only {', '.join(system['allow_methods'])} "
                        "is allowed, and this command's HTTP method cannot be verified; use curl "
                        "with an explicit method")
                elif method and method not in system["allow_methods"]:
                    hit(system["action"], f"{label}: HTTP {method} is not allowed, only "
                        f"{', '.join(system['allow_methods'])}")

        for p in paths:
            for pattern in system["deny_paths"]:
                if path_matches(p, pattern):
                    hit(system["action"], f"{label}: {p!r} is a forbidden operation "
                        f"(matches {pattern!r})")
        if system["allow_paths"]:
            checked = [p for p in paths if p.startswith("/")] + first_args
            for p in checked:
                if not any(path_allowed(p, a) for a in system["allow_paths"]):
                    hit(system["action"], f"{label}: {p!r} is not on the read-only allowlist "
                        f"({', '.join(system['allow_paths'])})")

        if system["scan_code"] and tool in WRITE_TOOLS:
            target = str(tool_input.get(FILE_TOOLS.get(tool, "file_path")) or "")
            name = _norm(target).rsplit("/", 1)[-1].lower()
            if not any(fnmatch.fnmatchcase(name, ex.lower()) for ex in rules["scan_code_exclude"]):
                for tok in _code_tokens(_code_of(tool, tool_input)):
                    bad = next((p for p in system["deny_paths"] if path_matches(tok, p)), None)
                    if bad:
                        hit(system["action"], f"{label}: the new code calls {tok!r}, a "
                            f"forbidden operation (matches {bad!r})")
                        break

    if not findings:
        return None
    denies = [r for a, r in findings if a == "deny"]
    return ("deny", denies[0]) if denies else ("ask", findings[0][1])


# --------------------------------------------------------------------------- I/O

def _project_dir(event: dict) -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd())


def _decision(action: str, reason: str) -> dict:
    tail = ("Do not try another route to the same effect. If the user really needs this "
            "done, tell them what you were going to run and let them do it themselves."
            if action == "deny" else "Needs the user's explicit approval.")
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": action,
        "permissionDecisionReason": f"readonly-guard: {reason}. {tail}",
    }}


def hook() -> int:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        event = json.loads(raw) if raw.strip() else {}
    except ValueError:
        event = {}
    tool = str(event.get("tool_name") or "")
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    project = _project_dir(event)

    try:
        rules = load_rules(project)
    except ConfigError as exc:
        # Fail closed: a guard that silently stops guarding is worse than one that stops
        # the session until its config is fixed. Reading stays possible, and so does
        # editing the config itself (with the user's approval); the usual secrets stay shut.
        fallback = {"protect_files": [(p, project) for p in BUILTIN_SECRETS]}
        path_key = FILE_TOOLS.get(tool)
        target = str(tool_input.get(path_key) or "") if path_key else ""
        reach = grep_reaches_protected(tool_input, fallback, project) \
            if tool in ("Grep", "Glob") else file_protected(target, fallback, project)
        if tool in READ_ONLY_TOOLS and not reach:
            return 0
        if tool in WRITE_TOOLS and _norm(target).rsplit("/", 1)[-1] == CONFIG_NAME:
            print(json.dumps(_decision("ask", "this edits the readonly-guard config, which is "
                                              f"currently broken ({exc})")))
            return 0
        print(json.dumps(_decision("deny", f"its config is broken, so nothing that could "
                                           f"reach a protected system runs until it is "
                                           f"fixed — {exc}")))
        return 0
    if not rules or not tool:
        return 0

    verdict = evaluate(tool, tool_input, rules, project)
    if verdict:
        print(json.dumps(_decision(*verdict), ensure_ascii=False))
    return 0


def explain(project: Path) -> int:
    try:
        rules = load_rules(project)
    except ConfigError as exc:
        print(f"config error: {exc}")
        return 1
    if not rules:
        print(f"no {CONFIG_NAME} for {project} (looked in {project / '.claude'} and ~/.claude)")
        return 0
    print("rules from: " + ", ".join(rules["sources"]))
    for s in rules["systems"]:
        print(f"\nsystem {s['name']}" + (f" — {s['why']}" if s["why"] else ""))
        for key in ("hosts", "clients", "allow_methods", "allow_paths", "deny_paths"):
            if s[key]:
                print(f"  {key:13} {', '.join(s[key])}")
        print(f"  {'direct':13} {s['direct']}   action {s['action']}   scan_code {s['scan_code']}")
    if rules["deny_tools"]:
        print("\ndeny_tools     " + ", ".join(t["tool"] for t in rules["deny_tools"]))
    if rules["protect_files"]:
        print("protect_files  " + ", ".join(p for p, _ in rules["protect_files"]))
    for p in rules["deny_patterns"]:
        print(f"deny_pattern   {p['regex']}" + (f" — {p['why']}" if p["why"] else ""))
    return 0


def check(project: Path, tool: str, payload: str) -> int:
    try:
        rules = load_rules(project)
    except ConfigError as exc:
        print(f"config error: {exc}")
        return 1
    if not rules:
        print("allow (no config in force)")
        return 0
    try:
        tool_input = json.loads(payload)
        if not isinstance(tool_input, dict):
            raise ValueError
    except ValueError:
        tool_input = {"command": payload}
    verdict = evaluate(tool, tool_input, rules, project)
    print(f"{verdict[0]}: {verdict[1]}" if verdict else "allow")
    return 2 if verdict and verdict[0] == "deny" else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--explain", action="store_true")
    parser.add_argument("--check", metavar="COMMAND_OR_JSON")
    parser.add_argument("--tool", default="Bash")
    parser.add_argument("--project", type=Path, default=None)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    project = args.project or Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    if args.explain:
        return explain(project)
    if args.check is not None:
        return check(project, args.tool, args.check)
    return hook()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # pragma: no cover - last-resort safety net
        # Unexpected crash in hook mode: deny rather than wave everything through.
        if len(sys.argv) == 1:
            print(json.dumps(_decision("deny", f"internal error ({exc!r}); report it and "
                                               "disable the plugin if it persists")))
        sys.exit(0)  # a decision was printed: the launcher must use it, not retry
