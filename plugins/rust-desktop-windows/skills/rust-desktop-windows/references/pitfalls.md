# Pitfalls seen in real apps

| Symptom | Cause | Fix |
|---|---|---|
| Exe does nothing on a clean PC, "VCRUNTIME140.dll was not found" | dynamic CRT | `+crt-static` (conventions.md) |
| Release crashes leave no trace | no panic hook, logs only on stderr | panic hook to crash.log, tee logs to a file |
| Update fails with error 32 / "file in use" | some process's cwd is the install folder | leave it at startup; close helpers before updating |
| App hangs on exit | GDI+ (or COM) shut down while another thread still uses it | keep it alive for the whole process; shut down after joining workers |
| "There is no disk in the drive" dialog while scanning | touching an empty card reader or CD drive | `SetErrorMode(SEM_FAILCRITICALERRORS)` before enumerating drives |
| Explorer or the shell crashes after uninstall | a registered shell extension or COM DLL points to a deleted file | unregister before deleting; never register a path that may vanish |
| Portable copy writes to `%LOCALAPPDATA%` | path helper creates the dir before checking portable mode | decide the mode first, create dirs lazily |
| Every `cargo build` reruns build.rs | `rerun-if-changed` on a file that does not exist | point it only at existing files |
| Blurry UI on 150 % scaling | no DPI-aware manifest | manifest with PerMonitorV2 |
| "Path too long" on deep folders | no `longPathAware`, no `\\?\` paths | manifest flag plus verbatim paths for file operations |
| wgpu shows nothing in a VM or over RDP | WARP fallback needs the DX12 backend feature | enable `dx12` in wgpu features |
| PDF rendering crashes under load | PDFium is not thread-safe | one PDFium thread, requests through a channel |
| Flag emoji show as letters | Windows fonts have no flag glyphs | text or bundled images |
| Perf test flakes on CI | shared runners are noisy | `#[ignore]` plus a separate job; never loosen the threshold |
| Antivirus quarantines the installer | heuristics on unsigned or self-extracting stubs | sign everything; report the false positive |
| `cargo check` fails on Linux CI | Windows-only crates or code without `cfg(windows)` | `[target.'cfg(windows)'.dependencies]` and cfg-gated modules |
