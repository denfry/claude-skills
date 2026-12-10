"""Audit a Rust desktop app for the Windows release checklist.

    python audit.py [PROJECT_DIR] [--json] [--strict]

Reads Cargo.toml, .cargo/config.toml, build.rs, src/ and .github/workflows/ as text
and reports what is missing or risky, each with the file and line it concerns. It
changes nothing and runs nothing. Exit code 0, or 1 with --strict when any warning
is found. Findings are heuristics: each one names what it looked for, so a false
alarm is easy to dismiss.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKIP_DIRS = {"target", ".git", "node_modules", "vendor"}


class Audit:
    def __init__(self, root: Path):
        self.root = root
        self.findings = []

    def add(self, level: str, check: str, message: str, path=None, line=None):
        rel = None
        if path is not None:
            try:
                rel = str(Path(path).relative_to(self.root)).replace("\\", "/")
            except ValueError:
                rel = str(path)
        self.findings.append({"level": level, "check": check, "message": message,
                              "file": rel, "line": line})

    def read(self, rel: str):
        p = self.root / rel
        try:
            return p, p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return p, None


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _section(text: str, name: str):
    """Body of a TOML table such as [profile.release] and the line it starts on."""
    m = re.search(r"^\[" + re.escape(name) + r"\]\s*$", text, re.M)
    if not m:
        return None, None
    end = re.search(r"^\[", text[m.end():], re.M)
    body = text[m.end(): m.end() + end.start()] if end else text[m.end():]
    return body, _line_of(text, m.start())


def _rust_files(root: Path) -> list:
    out = []
    for p in root.rglob("*.rs"):
        if not SKIP_DIRS.intersection(p.relative_to(root).parts):
            out.append(p)
    return sorted(out)


def packages(root: Path) -> list:
    """The root package plus workspace members (globs expanded), excluding excludes."""
    _, text = Audit(root).read("Cargo.toml")
    found = []
    if text and re.search(r"^\[package\]", text, re.M):
        found.append(root)
    body, _ = _section(text or "", "workspace")
    if body:
        def strings(key):
            m = re.search(key + r"\s*=\s*\[(.*?)\]", body, re.S)
            return re.findall(r'"([^"]+)"', m.group(1)) if m else []
        excluded = {(root / e).resolve() for e in strings("exclude")}
        for member in strings("members"):
            for d in sorted(root.glob(member)):
                if (d / "Cargo.toml").exists() and d.resolve() not in excluded:
                    found.append(d)
    return found


def binary_packages(root: Path) -> list:
    return [d for d in packages(root)
            if (d / "src" / "main.rs").exists() or (d / "src" / "bin").is_dir()]


def check_cargo(a: Audit) -> dict:
    path, text = a.read("Cargo.toml")
    if text is None:
        a.add("error", "cargo", "no Cargo.toml here: run from the crate or workspace root")
        return {}
    info = {"workspace": "[workspace]" in text,
            "bin": bool(binary_packages(a.root))}
    body, line = _section(text, "profile.release")
    if body is None:
        a.add("warn", "release-profile", "no [profile.release]: the defaults keep symbols and "
              "skip LTO; see references/conventions.md for the profile", path)
    else:
        want = {"lto": r'lto\s*=\s*("thin"|"fat"|true)', "codegen-units": r"codegen-units\s*=",
                "strip": r'strip\s*=\s*(true|"symbols"|"debuginfo")'}
        for key, rx in want.items():
            if not re.search(rx, body):
                a.add("warn", "release-profile", f"[profile.release] has no {key}", path, line)
        if re.search(r'panic\s*=\s*"abort"', body):
            a.add("info", "release-profile", 'panic = "abort": a panic hook still runs, but '
                  "nothing unwinds, so Drop-based cleanup (temp files, locks) is skipped", path, line)
    if info["bin"]:
        lock = a.root / "Cargo.lock"
        if not lock.exists():
            a.add("warn", "lockfile", "no Cargo.lock for an application: releases are not "
                  "reproducible; commit it and build with --locked")
    if re.search(r'^windows\s*=\s*"', text, re.M) and not _section(text, 'target.\'cfg(windows)\'.dependencies')[0]:
        m = re.search(r'^windows\s*=', text, re.M)
        a.add("info", "windows-crate", "the windows crate is an unconditional dependency; "
              "put it under [target.'cfg(windows)'.dependencies] so `cargo check` works "
              "elsewhere", path, _line_of(text, m.start()))
    return info


def check_crt(a: Audit) -> None:
    for rel in (".cargo/config.toml", ".cargo/config"):
        _, text = a.read(rel)
        if text and "crt-static" in text:
            return
    a.add("warn", "static-crt", "the MSVC C runtime is linked dynamically: the exe fails "
          "on a clean machine without the VC++ redistributable. Add target-feature=+crt-static "
          "for *-pc-windows-msvc in .cargo/config.toml")


def check_main(a: Audit) -> None:
    for pkg in binary_packages(a.root):
        path = pkg / "src" / "main.rs"
        if path.exists():
            _check_main_file(a, path, path.read_text(encoding="utf-8", errors="replace"))


def _check_main_file(a: Audit, path: Path, text: str) -> None:
    m = re.search(r"#!\[(cfg_attr\([^\]]*)?windows_subsystem\s*=\s*\"windows\"", text)
    if m and not m.group(1):
        a.add("info", "subsystem", 'windows_subsystem = "windows" in every build: debug '
              "builds lose their console and panics vanish. Right for a helper that must never "
              "show a console; for the app itself use "
              '#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]',
              path, _line_of(text, m.start()))
    elif not m:
        a.add("info", "subsystem", "no windows_subsystem attribute: a GUI app opens a "
              "console window next to itself in release", path, 1)


def check_sources(a: Audit) -> None:
    files = _rust_files(a.root)
    blob = {p: p.read_text(encoding="utf-8", errors="replace") for p in files}
    every = "\n".join(blob.values())
    if files and "set_hook" not in every:
        a.add("warn", "panic-hook", "no panic::set_hook: in a release GUI build a panic "
              "leaves no trace. Write the message, location and backtrace to a crash log")
    uses_env_logger = "env_logger" in every
    file_log = re.search(r"(tracing_appender|flexi_logger|simplelog|fern|log4rs|"
                         r"WriteLogger|rolling::|Target::Pipe)", every)
    if uses_env_logger and not file_log:
        a.add("warn", "log-file", "logs go to stderr only (env_logger): a windows-subsystem "
              "release has no stderr, so the logs are lost. Tee them to a file under "
              "%LOCALAPPDATA%")
    for p, text in blob.items():
        for m in re.finditer(r"\bset_current_dir\s*\(", text):
            a.add("info", "cwd", "set_current_dir: never leave the cwd inside the install "
                  "folder, or the updater cannot replace files there (error 32)",
                  p, _line_of(text, m.start()))
    long_path = re.search(r"longPathAware|\\\\\\\\\?\\\\\\\\|dunce|verbatim", every)
    if files and not long_path:
        manifests = [p for p in a.root.rglob("*.manifest") if "target" not in p.parts]
        if not any("longPathAware" in m.read_text(errors="replace") for m in manifests):
            a.add("info", "long-paths", "no long-path handling (no longPathAware manifest, no "
                  "\\\\?\\ paths): file tools fail past 260 characters")


def check_build_rs(a: Audit) -> None:
    for pkg in binary_packages(a.root):
        path = pkg / "build.rs"
        if not path.exists():
            name = "" if pkg == a.root else f" in {pkg.relative_to(a.root).as_posix()}"
            a.add("info", "resources", f"no build.rs{name}: the exe has no icon and no "
                  "version info (Explorer's Details tab is empty, SmartScreen shows no "
                  "publisher data)")
            continue
        _check_build_file(a, pkg, path, path.read_text(encoding="utf-8", errors="replace"))


def _check_build_file(a: Audit, pkg: Path, path: Path, text: str) -> None:
    if not re.search(r"embed_resource|winres|winresource|tauri_build", text):
        a.add("info", "resources", "build.rs embeds no Windows resources (icon, VERSIONINFO, "
              "manifest)", path)
    for m in re.finditer(r'rerun-if-changed=([^"\)\s]+)', text):
        target = m.group(1)
        if "{" not in target and not (pkg / target).exists():
            a.add("warn", "rerun", f"rerun-if-changed={target} names a missing file: cargo "
                  "reruns build.rs on every build", path, _line_of(text, m.start()))
    if "rerun-if-changed" not in text:
        a.add("info", "rerun", "build.rs has no rerun-if-changed: it reruns whenever any "
              "file in the package changes", path)
    manifests = re.search(r"\.manifest|manifest_optional|manifest_required|set_manifest", text)
    rc_text = "".join(p.read_text(errors="replace") for p in pkg.rglob("*.rc")
                      if "target" not in p.parts)
    if not manifests and "RT_MANIFEST" not in rc_text and " 24 " not in rc_text:
        a.add("info", "manifest", "no application manifest: no DPI awareness (blurry on "
              "scaled screens), no long paths, no modern common controls", path)


def check_ci(a: Audit) -> None:
    wf_dir = a.root / ".github" / "workflows"
    flows = sorted(wf_dir.glob("*.y*ml")) if wf_dir.is_dir() else []
    if not flows:
        a.add("warn", "ci", "no GitHub workflow: nothing builds or tests on push, and "
              "releases are built by hand")
        return
    allw = {p: p.read_text(encoding="utf-8", errors="replace") for p in flows}
    every = "\n".join(allw.values())
    for p, text in allw.items():
        for m in re.finditer(r"uses:\s*([\w.-]+/[\w./-]+)@([\w.-]+)", text):
            ref = m.group(2)
            if not re.fullmatch(r"[0-9a-f]{40}", ref) and not m.group(1).startswith("actions/"):
                a.add("info", "pinning", f"{m.group(1)}@{ref} is pinned to a tag, not a commit "
                      "SHA: a moved tag changes what runs with your release secrets",
                      p, _line_of(text, m.start()))
    if "cargo" in every and "--locked" not in every:
        a.add("warn", "ci-locked", "CI builds without --locked: a release can pick up "
              "dependency versions nobody tested")
    if "clippy" not in every:
        a.add("info", "ci-clippy", "CI does not run clippy (cargo clippy --all-targets -- -D warnings)")
    elif "-D warnings" not in every and "-Dwarnings" not in every:
        a.add("info", "ci-clippy", "clippy runs but warnings do not fail the build")
    release = [p for p, t in allw.items() if re.search(r"tags:|release", t)]
    if release:
        rel = "\n".join(allw[p] for p in release)
        if "aarch64-pc-windows-msvc" not in rel:
            a.add("info", "arm64", "the release builds no aarch64-pc-windows-msvc binary "
                  "(Windows on ARM runs x64 under emulation, slower)")
        if not re.search(r"sha256|Get-FileHash|checksum", rel, re.I):
            a.add("info", "checksums", "the release publishes no checksums")
        if not re.search(r"signtool|azure/trusted-signing|sign", rel, re.I):
            a.add("info", "signing", "the release is not code-signed: SmartScreen warns "
                  "every first-time user")
        if not re.search(r"Cargo\.toml.*version|version.*Cargo\.toml|cargo metadata|pkgid", rel):
            a.add("info", "tag-version", "the release does not check the tag against the "
                  "Cargo.toml version: a mistyped tag ships a binary with the wrong version")
    if "rust-cache" in every and "save-if" not in every:
        a.add("info", "cache", "rust-cache saves from every branch: PR caches evict main's; "
              "set save-if: ${{ github.ref == 'refs/heads/main' }}")


def run(root: Path) -> list:
    a = Audit(root)
    check_cargo(a)
    if not any(f["level"] == "error" for f in a.findings):
        check_crt(a)
        check_main(a)
        check_sources(a)
        check_build_rs(a)
        check_ci(a)
    order = {"error": 0, "warn": 1, "info": 2}
    return sorted(a.findings, key=lambda f: (order[f["level"]], f["check"]))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="exit 1 when there is any warning")
    args = ap.parse_args()
    root = Path(args.project).resolve()
    findings = run(root)
    if args.json:
        print(json.dumps(findings, indent=2, ensure_ascii=False))
    else:
        if not findings:
            print("nothing to report")
        for f in findings:
            where = f" ({f['file']}" + (f":{f['line']}" if f["line"] else "") + ")" if f["file"] else ""
            print(f"{f['level'].upper():5} {f['check']:15} {f['message']}{where}")
        counts = {lvl: sum(f["level"] == lvl for f in findings) for lvl in ("error", "warn", "info")}
        print(f"\n{counts['error']} error(s), {counts['warn']} warning(s), {counts['info']} note(s)")
    bad = any(f["level"] == "error" for f in findings) or \
        (args.strict and any(f["level"] == "warn" for f in findings))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
