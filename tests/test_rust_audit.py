"""Tests for the rust-desktop-windows audit script."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

AUDIT = (Path(__file__).resolve().parent.parent / "plugins" / "rust-desktop-windows"
         / "scripts" / "audit.py")

GOOD_MAIN = '''#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
fn main() {
    std::panic::set_hook(Box::new(|_| {}));
    env_logger::Builder::new().target(env_logger::Target::Pipe(todo!())).init();
    let _ = std::path::Path::new(r"\\\\?\\C:\\x");
}
'''


def audit(root, *args):
    proc = subprocess.run([sys.executable, str(AUDIT), str(root), "--json", *args],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    return proc.returncode, {(f["level"], f["check"]) for f in json.loads(proc.stdout)}


def write(root: Path, files: dict):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def good_project(root: Path):
    write(root, {
        "Cargo.toml": '[package]\nname = "app"\nversion = "1.0.0"\n\n[profile.release]\n'
                      'lto = "thin"\ncodegen-units = 4\nstrip = true\n',
        "Cargo.lock": "",
        ".cargo/config.toml": '[target.x86_64-pc-windows-msvc]\nrustflags = ["-C", "target-feature=+crt-static"]\n',
        "src/main.rs": GOOD_MAIN,
        "build.rs": 'fn main() { println!("cargo:rerun-if-changed=app.rc"); '
                    'embed_resource::compile("app.rc", embed_resource::NONE).manifest_optional(); }\n',
        "app.rc": '1 ICON "app.ico"\n1 24 "app.manifest"\n',
        ".github/workflows/ci.yml": "jobs:\n  t:\n    steps:\n      - uses: actions/checkout@v4\n"
                                   "      - run: cargo clippy --locked -- -D warnings\n",
    })


def test_clean_project_has_no_warnings(tmp_path):
    good_project(tmp_path)
    code, found = audit(tmp_path, "--strict")
    assert code == 0, found
    assert not [f for f in found if f[0] != "info"]


def test_typical_gaps_are_found(tmp_path):
    write(tmp_path, {
        "Cargo.toml": '[package]\nname = "app"\nversion = "1.0.0"\n',
        "src/main.rs": '#![windows_subsystem = "windows"]\nfn main() { env_logger::init(); }\n',
        "build.rs": 'fn main() { println!("cargo:rerun-if-changed=missing.rc"); }\n',
    })
    code, found = audit(tmp_path, "--strict")
    assert code == 1
    for check in ("release-profile", "lockfile", "static-crt", "panic-hook", "log-file",
                  "rerun", "ci"):
        assert ("warn", check) in found, check
    assert ("info", "subsystem") in found


def test_workspace_members_are_checked(tmp_path):
    good_project(tmp_path)
    (tmp_path / "src" / "main.rs").unlink()
    write(tmp_path, {
        "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nexclude = ["crates/skip"]\n\n'
                      '[profile.release]\nlto = "thin"\ncodegen-units = 4\nstrip = true\n',
        "crates/app/Cargo.toml": '[package]\nname = "app"\n',
        "crates/app/src/main.rs": GOOD_MAIN,
        "crates/app/build.rs": 'fn main() { println!("cargo:rerun-if-changed=gone.ico"); }\n',
        "crates/lib/Cargo.toml": '[package]\nname = "lib"\n',
        "crates/lib/src/lib.rs": "",
        "crates/skip/Cargo.toml": '[package]\nname = "skip"\n',
        "crates/skip/src/main.rs": "fn main() {}\n",
    })
    proc = subprocess.run([sys.executable, str(AUDIT), str(tmp_path), "--json"],
                          capture_output=True, text=True, encoding="utf-8")
    findings = json.loads(proc.stdout)
    rerun = [f for f in findings if f["check"] == "rerun" and f["level"] == "warn"]
    assert rerun and rerun[0]["file"] == "crates/app/build.rs"
    assert not any("skip" in (f["file"] or "") for f in findings)


def test_release_workflow_checks(tmp_path):
    good_project(tmp_path)
    write(tmp_path, {".github/workflows/release.yml":
                     "on: { push: { tags: ['v*'] } }\njobs:\n  r:\n    steps:\n"
                     "      - uses: someone/action@v1\n      - run: cargo build --locked\n"})
    _, found = audit(tmp_path)
    for check in ("arm64", "checksums", "signing", "tag-version", "pinning"):
        assert ("info", check) in found, check


def test_not_a_crate(tmp_path):
    code, found = audit(tmp_path)
    assert code == 1 and ("error", "cargo") in found
