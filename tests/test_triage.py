"""Tests for triage.py: parsing, signature stability, archive safety, the registry."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

TRIAGE = (Path(__file__).resolve().parent.parent / "plugins" / "triage-report" / "scripts"
          / "triage.py")

PYTHON = """\
app version 1.3.0
Traceback (most recent call last):
  File "C:\\Users\\ann\\app\\main.py", line 12, in <module>
    run()
  File "C:\\Users\\ann\\app\\worker.py", line 40, in run
    load(cfg)
  File "C:\\Python312\\Lib\\site-packages\\yaml\\__init__.py", line 81, in load
    raise KeyError(key)
KeyError: 'timeout_ms_4512'
"""

RUST = """\
thread 'main' panicked at src/scan.rs:88:14:
index out of bounds: the len is 3 but the index is 7
stack backtrace:
   0: rust_begin_unwind
             at /rustc/abc/library/std/src/panicking.rs:665:5
   1: core::panicking::panic_bounds_check
             at /rustc/abc/library/core/src/panicking.rs:208:5
   2: diskhawk::scan::walk::h1a2b3c4d5e6f7a8b
             at ./src/scan.rs:88:14
   3: diskhawk::main::h0f0e0d0c0b0a0908
             at ./src/main.rs:20:5
"""

JVM = """\
Exception in thread "main" java.lang.RuntimeException: wrapper
\tat com.acme.App.main(App.java:10)
Caused by: java.lang.NullPointerException: Cannot invoke "String.length()" because "name" is null
\tat com.acme.user.Names.normalize(Names.java:57)
\tat com.acme.user.Service.create(Service.java:22)
\tat java.base/java.util.ArrayList.forEach(ArrayList.java:1596)
"""

DOTNET = """\
Unhandled exception. System.InvalidOperationException: Sequence contains no elements
   at System.Linq.ThrowHelper.ThrowNoElementsException()
   at System.Linq.Enumerable.First[TSource](IEnumerable`1 source)
   at Acme.Billing.Invoice.Total() in C:\\src\\Acme\\Invoice.cs:line 42
   at Acme.Billing.Program.Main(String[] args) in C:\\src\\Acme\\Program.cs:line 9
"""

JS = """\
TypeError: Cannot read properties of undefined (reading 'id')
    at render (/home/bob/site/src/card.js:14:22)
    at /home/bob/site/node_modules/react-dom/cjs/react-dom.js:100:5
    at main (/home/bob/site/src/index.js:3:1)
"""

GO = """\
panic: runtime error: invalid memory address or nil pointer dereference
[signal SIGSEGV: segmentation violation code=0x1 addr=0x0 pc=0x47b0e6]

goroutine 1 [running]:
main.(*Server).handle(0x0, 0xc000010000)
\t/home/bob/srv/server.go:31 +0x26
main.main()
\t/home/bob/srv/main.go:12 +0x1d
"""

WER = """\
Faulting application name: rustyfiles.exe, version: 0.9.4.0, time stamp: 0x66aa
Faulting module name: thumbs.dll, version: 10.0.1, time stamp: 0x1234
Exception code: 0xc0000005
Fault offset: 0x000000000001a2b3
"""


def run(*args, cwd=None):
    proc = subprocess.run([sys.executable, str(TRIAGE), *args], capture_output=True, text=True,
                          encoding="utf-8", cwd=cwd, timeout=60)
    return proc


def report_json(tmp_path, text, name="crash.txt", *extra):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    proc = run("--registry", str(tmp_path / "known.json"), "report", str(f), "--json", *extra)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.parametrize("text,kind,exc,top", [
    (PYTHON, "python", "KeyError", "run"),
    (RUST, "rust", "panic", "diskhawk::scan::walk"),
    (JVM, "jvm", "java.lang.NullPointerException", "com.acme.user.Names.normalize"),
    (DOTNET, "dotnet", "System.InvalidOperationException", "Acme.Billing.Invoice.Total"),
    (JS, "js", "TypeError", "render"),
    (GO, "go", "panic", "main.(*Server).handle"),
    (WER, "native", "0xc0000005", "thumbs.dll+0x000000000001a2b3"),
])
def test_parses_each_runtime(tmp_path, text, kind, exc, top):
    [fault] = report_json(tmp_path, text)
    assert fault["kind"] == kind and fault["type"] == exc
    own = [f for f in fault["frames"] if f["own"]]
    assert own and own[0]["func"].split("::h")[0].startswith(top)


def test_library_frames_are_not_own(tmp_path):
    [fault] = report_json(tmp_path, PYTHON)
    assert [f["func"] for f in fault["frames"] if not f["own"]] == ["load"]
    [fault] = report_json(tmp_path, JS)
    assert all(f["own"] is False for f in fault["frames"] if "node_modules" in f["where"])


def test_signature_ignores_line_numbers_paths_and_volatile_message_parts(tmp_path):
    [a] = report_json(tmp_path, PYTHON)
    moved = (PYTHON.replace("line 40", "line 44").replace("ann", "zoe")
             .replace("timeout_ms_4512", "timeout_ms_17"))
    [b] = report_json(tmp_path, moved)
    assert a["signature"] == b["signature"]
    renamed = PYTHON.replace("in run", "in run_jobs")
    [c] = report_json(tmp_path, renamed)
    assert c["signature"] != a["signature"]


def test_rust_symbol_hash_does_not_change_the_signature(tmp_path):
    [a] = report_json(tmp_path, RUST)
    [b] = report_json(tmp_path, RUST.replace("h1a2b3c4d5e6f7a8b", "hffffffffffffffff"))
    assert a["signature"] == b["signature"]


def test_home_paths_are_masked(tmp_path):
    out = json.dumps(report_json(tmp_path, PYTHON) + report_json(tmp_path, JS))
    for name in ("ann", "bob"):
        assert f"\\\\{name}\\\\" not in out and f"/{name}/" not in out


def test_version_is_picked_up(tmp_path):
    assert report_json(tmp_path, PYTHON)[0]["version"] == "1.3.0"
    assert report_json(tmp_path, WER)[0]["version"] == "0.9.4.0"


def test_own_prefix_overrides_heuristics(tmp_path):
    [fault] = report_json(tmp_path, JVM, "c.txt", "--own", "com.acme.user")
    assert [f["func"] for f in fault["frames"] if f["own"]] == [
        "com.acme.user.Names.normalize", "com.acme.user.Service.create"]


def test_folder_and_zip_inputs_dedupe_signatures(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "a.log").write_text(RUST)
    (logs / "b.log").write_text(RUST.replace("88:14", "90:1"))
    (logs / "c.log").write_text(GO)
    z = tmp_path / "report.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("crash/one.txt", DOTNET)
        zf.writestr("../../escape.txt", PYTHON)  # zip-slip attempt
    proc = run("--registry", str(tmp_path / "k.json"), "report", str(logs), str(z))
    assert proc.returncode == 0, proc.stderr
    assert "3 distinct fault(s)" in proc.stdout
    assert "seen     2 times" in proc.stdout
    assert not (tmp_path.parent / "escape.txt").exists()


def test_nothing_recognised(tmp_path):
    f = tmp_path / "x.txt"
    f.write_text("all good here\n")
    assert "no crash or stack trace" in run("report", str(f), cwd=tmp_path).stdout


def test_registry_lifecycle_and_version_verdicts(tmp_path):
    reg = str(tmp_path / ".triage" / "known.json")
    [fault] = report_json(tmp_path, PYTHON)
    sig = fault["signature"]
    assert run("--registry", reg, "known", "add", sig, "--title", "KeyError on old config",
               "--ticket", "#41").returncode == 0
    assert run("--registry", reg, "known", "add", sig, "--title", "again").returncode == 1
    assert run("--registry", reg, "known", "update", sig, "--status", "fixed",
               "--fixed-in", "1.4.0").returncode == 0

    f = tmp_path / "crash.txt"
    out = run("--registry", reg, "report", str(f)).stdout
    assert "already fixed in 1.4.0" in out and "#41" in out

    f.write_text(PYTHON.replace("1.3.0", "1.5.2"), encoding="utf-8")
    out = run("--registry", reg, "report", str(f)).stdout
    assert "REGRESSION" in out

    assert run("--registry", reg, "known", "update", sig, "--seen", "1.5.2").returncode == 0
    data = json.loads(Path(reg).read_text(encoding="utf-8"))
    assert data["issues"][0]["seen"] == 2 and len(data["issues"][0]["history"]) == 3
    assert sig in run("--registry", reg, "known", "find", "keyerror", "config").stdout
    assert run("--registry", reg, "known", "find", "nothing-like-it").returncode == 1


def test_bad_signature_rejected(tmp_path):
    proc = run("--registry", str(tmp_path / "k.json"), "known", "add", "xyz", "--title", "t")
    assert proc.returncode == 2


def test_windows_zip_slip_is_refused(tmp_path):
    z = tmp_path / "r.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("C:/evil/a.txt", PYTHON)
        zf.writestr("C:evil.txt", PYTHON)
        zf.writestr("//server/share/x.txt", PYTHON)
        zf.writestr("ok/b.txt", RUST)
    proc = run("--registry", str(tmp_path / "k.json"), "report", str(z))
    assert proc.returncode == 0, proc.stderr
    assert "1 distinct fault(s) in 1 file(s)" in proc.stdout


def test_adversarial_input_stays_fast(tmp_path):
    import time
    blobs = ["Traceback (most recent call last):\n" * 20000,
             "   1: x" + " " * 200000 + "\n",
             "panic: x\ngoroutine 1\n" + "a(" * 50000,
             ("\n" + " " * 50) * 40000]
    f = tmp_path / "evil.txt"
    for blob in blobs:
        f.write_text(blob, encoding="utf-8")
        start = time.monotonic()
        assert run("--registry", str(tmp_path / "k.json"), "report", str(f)).returncode == 0
        assert time.monotonic() - start < 15
