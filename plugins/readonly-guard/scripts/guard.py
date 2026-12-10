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
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

CONFIG_NAME = "readonly-guard.json"
SHELL_TOOLS = {"Bash", "PowerShell"}
FILE_TOOLS = {"Read": "file_path", "Edit": "file_path", "Write": "file_path",
              "MultiEdit": "file_path", "NotebookEdit": "notebook_path",
              "NotebookRead": "notebook_path"}
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SAFE_WHEN_BROKEN = {"Read", "Grep", "Glob", "Edit", "Write", "MultiEdit", "LS", "TodoWrite"}

SYSTEM_KEYS = {"name", "why", "hosts", "clients", "direct", "allow_methods", "allow_paths",
               "deny_paths", "scan_code", "action"}
TOP_KEYS = {"$schema", "version", "systems", "deny_tools", "protect_files", "deny_patterns",
            "scan_code_exclude"}
DEFAULT_CODE_EXCLUDE = ["*.md", "*.txt", "*.rst", "readonly-guard.json"]

URL_RE = re.compile(r"""(?:https?|wss?)://[^\s'"`<>|;)]+""", re.I)
TOKEN_SPLIT = re.compile(r"""[\s;|&<>()'"`=,]+""")
SEPARATORS = re.compile(r"(?:&&|\|\||[;|\n])")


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


def path_matches(path: str, pattern: str) -> bool:
    """True if any trailing run of path segments matches the glob.

    `parameters/write-*` matches `/v1/parameters/write-data`; a pattern names the
    endpoint, wherever the API mounts it."""
    path = path.split("?", 1)[0].split("#", 1)[0]
    segs = [s for s in _norm(path).split("/") if s]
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
    path = path.split("?", 1)[0].split("#", 1)[0]
    segs = [s for s in _norm(path).split("/") if s]
    rx = _segment_glob(pattern)
    return any(rx.match("/".join(segs[i:]).lower()) for i in range(len(segs)))


def file_protected(raw_path: str, rules: dict, project: Path):
    if not raw_path:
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


def detect_method(command: str):
    """HTTP method of a curl / wget / httpie / PowerShell call, if one can be read off."""
    c = command
    m = re.search(r"(?:-X|--request)\s*['\"]?([A-Za-z]+)", c)
    if m and re.search(r"\bcurl\b", c, re.I):
        return m.group(1).upper()
    if re.search(r"\bcurl\b", c, re.I):
        if re.search(r"\s(-T|--upload-file)\s", c):
            return "PUT"
        if re.search(r"\s(-d|--data[\w-]*|-F|--form[\w-]*|--json)(\s|=|$)", c):
            return "POST"
        if re.search(r"\s(-I|--head)(\s|$)", c):
            return "HEAD"
        return "GET"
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
    return None


def _client_args(command: str, client: str) -> list:
    """Non-flag arguments that follow each invocation of `client` in a shell command."""
    args = []
    for segment in SEPARATORS.split(command):
        idx = segment.find(client)
        if idx < 0:
            continue
        rest = segment[idx + len(client):]
        for tok in TOKEN_SPLIT.split(rest):
            if tok and not tok.startswith("-"):
                args.append(tok)
    return args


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


def evaluate(tool: str, tool_input: dict, rules: dict, project: Path):
    """Return (action, reason) for the first rule the call breaks, or None."""
    findings = []

    def hit(action, reason):
        findings.append((action, reason))

    is_shell = tool in SHELL_TOOLS
    command = str(tool_input.get("command") or "") if is_shell else ""
    text = command if is_shell else json.dumps(tool_input, ensure_ascii=False)
    lowered = text.lower()

    for rule in rules["deny_tools"]:
        if fnmatch.fnmatchcase(tool, rule["tool"]):
            hit(rule["action"], f"the tool {tool} is not allowed here"
                + (f" ({rule['why']})" if rule["why"] else ""))

    path_key = FILE_TOOLS.get(tool)
    candidates = []
    if path_key:
        candidates = [str(tool_input.get(path_key) or "")]
    elif tool == "Grep":
        candidates = [str(tool_input.get("path") or "")]
    elif is_shell:
        candidates = [t for t in TOKEN_SPLIT.split(command) if t and not t.startswith("-")]
    for cand in candidates:
        pattern = file_protected(cand, rules, project) if cand else None
        if pattern:
            hit("deny", f"{cand} is a protected file (matches {pattern!r}); its contents "
                "must not be read, printed, copied or changed")
            break

    for rule in rules["deny_patterns"]:
        if any(fnmatch.fnmatchcase(tool, t) for t in rule["tools"]) and rule["rx"].search(text):
            hit(rule["action"], rule["why"] or f"the call matches the forbidden pattern "
                f"{rule['regex']!r}")

    for system in rules["systems"]:
        label = system["name"] + (f" ({system['why']})" if system["why"] else "")
        mentions = any(h in lowered for h in system["hosts"])
        via_client = is_shell and any(c in command for c in system["clients"])

        if mentions and system["direct"] == "deny" and not via_client:
            hit(system["action"], f"{label}: reach it only through "
                f"{' or '.join(repr(c) for c in system['clients'])}, not directly")
            continue

        paths, first_args = [], []
        if mentions:
            for url in URL_RE.findall(text):
                parts = urlsplit(url)
                if (parts.hostname or "").lower() in system["hosts"]:
                    paths.append(parts.path or "/")
            if system["allow_methods"]:
                method = "GET" if tool == "WebFetch" else detect_method(command) if is_shell else None
                if method and method not in system["allow_methods"]:
                    hit(system["action"], f"{label}: HTTP {method} is not allowed, only "
                        f"{', '.join(system['allow_methods'])}")
        if via_client:
            for client in system["clients"]:
                args = _client_args(command, client)
                paths += args
                if args:
                    first_args.append(args[0])

        for p in paths:
            for pattern in system["deny_paths"]:
                if path_matches(p, pattern):
                    hit(system["action"], f"{label}: {p!r} is a forbidden operation "
                        f"(matches {pattern!r})")
        if system["allow_paths"]:
            checked = [p for p in paths if p.startswith("/")] + first_args
            for p in checked:
                if p.strip("/") and not any(path_allowed(p, a) for a in system["allow_paths"]):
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
        # the session until its config is fixed. Reading and fixing files stays possible.
        if tool in SAFE_WHEN_BROKEN:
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
        sys.exit(0)
