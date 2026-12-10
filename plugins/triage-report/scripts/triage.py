"""Turn crash reports into stable signatures, and keep a registry of known issues.

    python triage.py report <file|folder|zip> ... [--own PREFIX ...] [--json]
    python triage.py known find <signature | words>
    python triage.py known add <signature> --title "..." [--ticket ID] [--status open]
    python triage.py known update <signature> [--status fixed --fixed-in 1.4.2] [--seen 1.3.0]
    python triage.py known list [--status open]

A signature is the exception type plus the top frames of *your* code, hashed: it stays
the same across versions (line numbers are ignored) and across machines (paths are
ignored), so the same bug reported twice gets the same id. Supported: Python, Rust,
JVM (Java/Kotlin/Scala), .NET, JavaScript/Node, Go, and native Windows crashes (WER
"Faulting module" reports, module+offset frames).

Reports are data: archives are unpacked with size and path checks into a temp folder,
nothing in them is ever executed, and user home paths are masked in all output.
The registry lives in .triage/known.json in the project (override with --registry).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_ZIP_TOTAL = 200 * 1024 * 1024
MAX_ZIP_MEMBERS = 2000
TEXT_SUFFIXES = {".txt", ".log", ".out", ".err", ".crash", ".trace", ".json", ".md", ""}
TOP_FRAMES = 3

STATUSES = ("open", "fixed", "wontfix", "not-reproduced", "duplicate")

# Frames that belong to runtimes and common libraries, never to "your" code.
LIBRARY_FRAME = re.compile(
    r"^(?:std::|core::|alloc::|rust_begin_unwind|__rust|<?(?:std|core|alloc)::|"
    r"backtrace::|tokio::runtime|"
    r"java\.|javax\.|jdk\.|sun\.|com\.sun\.|kotlin\.|kotlinx\.|scala\.|org\.junit\.|"
    r"System\.|Microsoft\.|"
    r"node:|internal/|runtime\.|runtime/|"
    r"ntdll|kernel32|kernelbase|ucrtbase|msvcrt|vcruntime|user32)",
    re.I,
)
PY_LIBRARY_PATH = re.compile(r"(site-packages|dist-packages|[/\\]lib[/\\]python\d|"
                             r"<frozen |importlib)", re.I)
JS_LIBRARY_PATH = re.compile(r"(node_modules|node:internal|^internal/)", re.I)

HOME_PATH = re.compile(r"(?i)([A-Z]:[\\/](?:Users|Documents and Settings)[\\/]|/home/|/Users/)"
                       r"[^\\/\s'\"]+")


# ---------------------------------------------------------------- normalisation

def mask(text: str) -> str:
    """Hide the user's name in home paths: C:\\Users\\ann\\x -> ~\\x."""
    return HOME_PATH.sub("~", text)


def normalize_message(msg: str) -> str:
    msg = mask(msg.strip())
    msg = re.sub(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
                 "<uuid>", msg, flags=re.I)
    msg = re.sub(r"0x[0-9a-f]+", "0x?", msg, flags=re.I)
    msg = re.sub(r"(['\"])(?:(?!\1).){0,200}\1", r"\1…\1", msg)
    msg = re.sub(r"\d+", "N", msg)
    return re.sub(r"\s+", " ", msg)[:200]


def _func_only(frame: str) -> str:
    """Strip arguments, generics and closures noise so a frame survives refactors of
    its signature but not a rename."""
    f = re.sub(r"\(.*\)$", "", frame.strip())
    f = re.sub(r"::h[0-9a-f]{16}$", "", f)            # Rust symbol hash
    f = re.sub(r"\{\{closure\}\}", "{closure}", f)
    f = re.sub(r"\$\$Lambda\$?\d*(/0x[0-9a-f]+)?", "$$Lambda", f)
    f = re.sub(r"\+0x[0-9a-f]+$", "", f, flags=re.I)  # Go/native offsets
    return f


def make_signature(kind: str, exc_type: str, frames: list, message: str) -> str:
    own = [_func_only(f["func"]) for f in frames if f.get("own")][:TOP_FRAMES]
    basis = [kind, exc_type] + (own or [_func_only(f["func"]) for f in frames][:TOP_FRAMES])
    if len(basis) <= 2:
        basis.append(message)
    return hashlib.sha1("|".join(basis).encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------------- parsers

def _own(func: str, path: str, own_prefixes: list, library_path=None) -> bool:
    if own_prefixes:
        hay = f"{func} {path}".lower()
        return any(p.lower() in hay for p in own_prefixes)
    if LIBRARY_FRAME.match(func.strip()):
        return False
    if library_path and path and library_path.search(path):
        return False
    return True


def parse_python(text: str, own: list) -> list:
    faults = []
    for block in re.finditer(r"Traceback \(most recent call last\):\n((?:[ \t][^\n]*\n)*)([^\n]*)",
                             text):
        frames = []
        for m in re.finditer(r'File "([^"]+)", line (\d+), in (\S+)', block.group(1)):
            path, line, func = m.group(1), m.group(2), m.group(3)
            frames.append({"func": func, "where": f"{mask(path)}:{line}",
                           "own": _own(func, path, own, PY_LIBRARY_PATH)})
        frames.reverse()  # newest first
        last = block.group(2).strip()
        exc_type, _, msg = last.partition(":")
        faults.append(_fault("python", exc_type.strip(), msg, frames))
    # Chained exceptions repeat the whole report; the last one is the one that escaped.
    return faults[-1:] if faults else []


def parse_rust(text: str, own: list) -> list:
    m = re.search(r"thread '([^']*)' panicked at (?:'(.*?)', )?([^\s:]+:\d+:\d+):?\n?(.*)?",
                  text)
    if not m:
        return []
    msg = m.group(2) or (m.group(4) or "").strip()
    frames = []
    for fm in re.finditer(r"^[ \t]*\d+:[ \t]+(?:0x[0-9a-f]+ - )?(\S[^\n]*)\n"
                          r"(?:[ \t]+at (\S+))?", text, re.M):
        func, where = fm.group(1).rstrip(), fm.group(2) or ""
        frames.append({"func": func, "where": mask(where), "own": _own(func, where, own)})
    if not frames:
        loc = m.group(3)
        frames.append({"func": loc.rsplit(":", 2)[0], "where": mask(loc), "own": True})
    return [_fault("rust", "panic", msg, frames)]


def parse_jvm(text: str, own: list) -> list:
    heads = list(re.finditer(r"^(?:Exception in thread \"[^\"]*\" |Caused by: )?"
                             r"((?:[a-zA-Z_$][\w$]*\.)+[A-Z][\w$]*(?:Exception|Error|Throwable))"
                             r"(?::\s*(.*))?$", text, re.M))
    if not heads:
        return []
    # The root cause is the last "Caused by" — that is where the bug is.
    head = heads[-1]
    tail = text[head.end():]
    frames = []
    for fm in re.finditer(r"^[ \t]+at ([\w$.<>/]+)\(([^)\n]*)\)", tail, re.M):
        func, where = fm.group(1), fm.group(2)
        frames.append({"func": func, "where": where, "own": _own(func, "", own)})
        if len(frames) > 60:
            break
    return [_fault("jvm", head.group(1), head.group(2) or "", frames)]


def parse_dotnet(text: str, own: list) -> list:
    head = re.search(r"^(?:Unhandled exception\. )?((?:[A-Z]\w*\.)+\w*Exception)(?::\s*(.*))?$",
                     text, re.M)
    if not head:
        return []
    frames = []
    for fm in re.finditer(r"^[ \t]+at ([\w.`<>\[\]+]+)\([^)\n]*\)(?: in ([^\n]+?):line (\d+))?",
                          text[head.end():], re.M):
        func = fm.group(1)
        where = f"{mask(fm.group(2))}:{fm.group(3)}" if fm.group(2) else ""
        frames.append({"func": func, "where": where, "own": _own(func, "", own)})
    return [_fault("dotnet", head.group(1), head.group(2) or "", frames)] if frames else []


def parse_js(text: str, own: list) -> list:
    head = re.search(r"^(?:Uncaught )?(\w*(?:Error|Exception))(?::\s*(.*))?\n\s+at ", text, re.M)
    if not head:
        return []
    frames = []
    for fm in re.finditer(r"^[ \t]+at (?:(\S+?) \()?([^()\s]+?):(\d+):\d+\)?$",
                          text[head.start():], re.M):
        func = fm.group(1) or "<anonymous>"
        path = fm.group(2)
        frames.append({"func": func, "where": f"{mask(path)}:{fm.group(3)}",
                       "own": _own(func, path, own, JS_LIBRARY_PATH)})
    return [_fault("js", head.group(1), head.group(2) or "", frames)] if frames else []


def parse_go(text: str, own: list) -> list:
    head = re.search(r"^panic: (.*)$", text, re.M) or \
        re.search(r"^fatal error: (.*)$", text, re.M)
    if not head or "goroutine " not in text:
        return []
    frames = []
    for fm in re.finditer(r"^([\w./*-]+(?:\(\*?[\w.]+\)[\w./-]*)*)\([^\n]*\)\n[ \t]+(\S+?):(\d+)",
                          text[head.end():], re.M):
        func, path = fm.group(1), fm.group(2)
        frames.append({"func": func, "where": f"{mask(path)}:{fm.group(3)}",
                       "own": _own(func, path, own)})
    return [_fault("go", "panic", head.group(1), frames)]


def parse_native(text: str, own: list) -> list:
    """Windows Error Reporting text and module+offset frames."""
    faults = []
    wer = re.search(r"Faulting application name: ([^,\n]+)(?:, version: ([\d.]+))?", text)
    if wer:
        module = re.search(r"Faulting module name: ([^,\n]+)(?:, version: ([\d.]+))?", text)
        code = re.search(r"Exception code: (0x[0-9a-f]+)", text, re.I)
        offset = re.search(r"Fault offset: (0x[0-9a-f]+)", text, re.I)
        mod_name = module.group(1).strip() if module else "?"
        off = offset.group(1).lower() if offset else "?"
        frames = [{"func": f"{mod_name}+{off}", "where": "", "own": _own(mod_name, "", own)}]
        f = _fault("native", code.group(1).lower() if code else "crash",
                   f"in {wer.group(1).strip()}", frames)
        # The offset *is* the location for native code: keep it in the signature.
        f["signature"] = hashlib.sha1(f"native|{f['type']}|{mod_name.lower()}|{off}"
                                      .encode()).hexdigest()[:12]
        f["version"] = wer.group(2) or (module.group(2) if module else None)
        faults.append(f)
        return faults
    frames = []
    for fm in re.finditer(r"([\w.-]+\.(?:dll|exe|so|dylib))\+(0x[0-9a-f]+)", text, re.I):
        frames.append({"func": f"{fm.group(1)}+{fm.group(2).lower()}", "where": "",
                       "own": _own(fm.group(1), "", own)})
    if len(frames) >= 2:
        code = re.search(r"(?:exception|code)[: ]+(0x[0-9a-f]{8})", text, re.I)
        f = _fault("native", code.group(1).lower() if code else "crash", "", frames)
        top = next((fr for fr in frames if fr["own"]), frames[0])
        f["signature"] = hashlib.sha1(f"native|{f['type']}|{top['func'].lower()}".encode()) \
            .hexdigest()[:12]
        faults.append(f)
    return faults


PARSERS = [parse_python, parse_rust, parse_jvm, parse_dotnet, parse_go, parse_js, parse_native]


def _fault(kind, exc_type, msg, frames) -> dict:
    exc_type = exc_type.strip() or "error"
    message = normalize_message(msg or "")
    return {
        "kind": kind,
        "type": exc_type,
        "message": message,
        "frames": frames,
        "signature": make_signature(kind, exc_type, frames, message),
        "title": "",
        "version": None,
    }


VERSION_RE = re.compile(r"(?i)\b(?:version|ver|v)[\s:=]*v?(\d+\.\d+(?:\.\d+)?(?:[-+][\w.]+)?)")


def analyse_text(text: str, source: str, own: list) -> list:
    text = text.replace("\r\n", "\n")
    faults = []
    for parser in PARSERS:
        try:
            faults = parser(text, own)
        except re.error:
            faults = []
        if faults:
            break
    version = VERSION_RE.search(text)
    for f in faults:
        f["source"] = mask(source)
        if not f.get("version") and version:
            f["version"] = version.group(1)
        top = next((fr for fr in f["frames"] if fr["own"]), f["frames"][0] if f["frames"] else None)
        where = _func_only(top["func"]) if top else "?"
        f["title"] = f"{f['type']} in {where}" + (f": {f['message'][:60]}" if f["message"] else "")
    return faults


# ------------------------------------------------------------------------ input

def _safe_extract(archive: Path, dest: Path) -> list:
    out, total = [], 0
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        if len(members) > MAX_ZIP_MEMBERS:
            raise ValueError(f"{archive.name}: {len(members)} entries, over the limit")
        for info in members:
            if info.is_dir():
                continue
            raw = info.filename.replace("\\", "/")
            win, posix = PureWindowsPath(raw), PurePosixPath(raw)
            if win.anchor or posix.anchor or ".." in posix.parts or ":" in raw:
                continue  # zip-slip: never write outside dest
            name = Path(*posix.parts)
            total += info.file_size
            if info.file_size > MAX_FILE_BYTES or total > MAX_ZIP_TOTAL:
                raise ValueError(f"{archive.name}: unpacked size over the limit")
            target = (dest / name).resolve()
            if dest.resolve() not in target.parents:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                dst.write(src.read(MAX_FILE_BYTES + 1)[:MAX_FILE_BYTES])
            out.append(target)
    return out


def collect(inputs: list, workdir: Path) -> list:
    files = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            files += [f for f in sorted(p.rglob("*")) if f.is_file()]
        elif p.suffix.lower() == ".zip" and p.is_file():
            files += _safe_extract(p, Path(tempfile.mkdtemp(dir=workdir)))
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(raw)
    return [f for f in files if f.suffix.lower() in TEXT_SUFFIXES and
            f.stat().st_size <= MAX_FILE_BYTES]


# --------------------------------------------------------------------- registry

def _registry_path(arg) -> Path:
    if arg:
        return Path(arg)
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    return root / ".triage" / "known.json"


def load_registry(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "issues": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
        raise SystemExit(f"error: {path} is not a triage registry")
    return data


def save_registry(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _ver(v) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:4]) or (0,)


def verdict(issue: dict, report_version) -> str:
    status = issue.get("status", "open")
    if status == "fixed":
        fixed_in = issue.get("fixed_in")
        if not fixed_in or fixed_in == "unreleased":
            return "fixed, not released yet"
        if report_version and _ver(report_version) < _ver(fixed_in):
            return f"already fixed in {fixed_in}: the report is from {report_version}, ask for an update"
        if report_version:
            return (f"REGRESSION or another path: marked fixed in {fixed_in}, but this report "
                    f"is from {report_version}")
        return f"fixed in {fixed_in}; the report has no version, check what they run"
    return {"open": "known and still open: add this report to it",
            "wontfix": "known, wontfix",
            "not-reproduced": "known, never reproduced: this report may be the missing repro",
            "duplicate": f"duplicate of {issue.get('ticket') or '?'}"}.get(status, status)


def find_issues(data: dict, query: str) -> list:
    q = query.lower()
    exact = [i for i in data["issues"] if i["signature"] == q]
    if exact:
        return exact
    words = q.split()
    return [i for i in data["issues"]
            if all(w in json.dumps(i, ensure_ascii=False).lower() for w in words)]


# -------------------------------------------------------------------------- CLI

def _print_fault(f: dict, matches: list) -> None:
    print(f"\n[{f['signature']}] {f['title']}")
    print(f"  kind     {f['kind']}   version {f.get('version') or '?'}   from {f['source']}")
    own = [fr for fr in f["frames"] if fr["own"]][:5] or f["frames"][:5]
    for fr in own:
        print(f"  frame    {fr['func']}" + (f"  ({fr['where']})" if fr["where"] else ""))
    if matches:
        for issue in matches:
            print(f"  known    {issue.get('ticket') or issue['signature']}: {issue['title']} "
                  f"— {verdict(issue, f.get('version'))}")
    else:
        print("  known    no: new issue")


def cmd_report(args) -> int:
    registry = load_registry(_registry_path(args.registry))
    with tempfile.TemporaryDirectory(prefix="triage-") as tmp:
        try:
            files = collect(args.inputs, Path(tmp))
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        faults = []
        for f in files:
            faults += analyse_text(f.read_text(encoding="utf-8", errors="replace"),
                                   str(f.name), args.own or [])
    # One line per distinct signature, with how often it appeared.
    unique = {}
    for f in faults:
        unique.setdefault(f["signature"], {**f, "count": 0})["count"] += 1
    results = [{**f, "known": [i for i in registry["issues"] if i["signature"] == sig]}
               for sig, f in unique.items()]
    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return 0
    if not results:
        print(f"no crash or stack trace recognised in {len(files)} file(s)")
        return 0
    print(f"{len(results)} distinct fault(s) in {len(files)} file(s)")
    for r in results:
        _print_fault(r, r["known"])
        if r["count"] > 1:
            print(f"  seen     {r['count']} times in this input")
    return 0


def cmd_known(args) -> int:
    path = _registry_path(args.registry)
    data = load_registry(path)
    today = _dt.date.today().isoformat()
    if args.action == "find":
        hits = find_issues(data, " ".join(args.query))
        for i in hits:
            print(f"{i['signature']}  {i.get('status', 'open'):14} {i.get('ticket') or '-':12} "
                  f"{i['title']}" + (f"  (fixed in {i['fixed_in']})" if i.get("fixed_in") else ""))
        if not hits:
            print("no match")
        return 0 if hits else 1
    if args.action == "list":
        for i in data["issues"]:
            if args.status and i.get("status") != args.status:
                continue
            print(f"{i['signature']}  {i.get('status', 'open'):14} {i.get('seen', 1):4}x  "
                  f"{i.get('ticket') or '-':12} {i['title']}")
        return 0
    sig = args.signature.lower()
    if not re.fullmatch(r"[0-9a-f]{12}", sig):
        print("error: a signature is 12 hex characters, as `report` prints it", file=sys.stderr)
        return 2
    existing = next((i for i in data["issues"] if i["signature"] == sig), None)
    if args.action == "add":
        if existing:
            print(f"error: {sig} is already known: {existing['title']}", file=sys.stderr)
            return 1
        issue = {"signature": sig, "title": args.title, "status": args.status or "open",
                 "ticket": args.ticket, "fixed_in": args.fixed_in, "first_seen": today,
                 "last_seen": today, "seen": 1, "history": [f"{today} added"]}
        data["issues"].append(issue)
    else:
        if not existing:
            print(f"error: {sig} is not in the registry; add it first", file=sys.stderr)
            return 1
        issue = existing
        changes = []
        for field in ("title", "status", "ticket", "fixed_in"):
            value = getattr(args, field, None)
            if value:
                issue[field] = value
                changes.append(f"{field}={value}")
        if args.seen:
            issue["seen"] = int(issue.get("seen", 1)) + 1
            issue["last_seen"] = today
            changes.append(f"seen in {args.seen}")
        if args.note:
            changes.append(args.note)
        issue.setdefault("history", []).append(f"{today} " + (", ".join(changes) or "touched"))
    save_registry(path, data)
    print(f"{'added' if args.action == 'add' else 'updated'} {sig} in {path}")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--registry", help="path to known.json (default .triage/known.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    rep = sub.add_parser("report", help="signatures for crash files, folders or zips")
    rep.add_argument("inputs", nargs="+")
    rep.add_argument("--own", action="append",
                     help="substring marking your code in frames (crate, package, namespace); "
                          "repeatable. Default: anything not in a runtime or library")
    rep.add_argument("--json", action="store_true")
    rep.set_defaults(func=cmd_report)

    known = sub.add_parser("known", help="the registry of known issues")
    ksub = known.add_subparsers(dest="action", required=True)
    f = ksub.add_parser("find")
    f.add_argument("query", nargs="+")
    lst = ksub.add_parser("list")
    lst.add_argument("--status", choices=STATUSES)
    for name in ("add", "update"):
        k = ksub.add_parser(name)
        k.add_argument("signature")
        k.add_argument("--title", required=(name == "add"))
        k.add_argument("--status", choices=STATUSES)
        k.add_argument("--ticket")
        k.add_argument("--fixed-in", dest="fixed_in")
        if name == "update":
            k.add_argument("--seen", metavar="VERSION", help="another report, from this version")
            k.add_argument("--note")
    known.set_defaults(func=cmd_known)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
