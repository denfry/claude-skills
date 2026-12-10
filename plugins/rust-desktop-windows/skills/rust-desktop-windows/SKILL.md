---
name: rust-desktop-windows
description: Use when building, reviewing, releasing or debugging a Rust desktop application for Windows - Cargo release profiles, windows_subsystem, static CRT, icons and VERSIONINFO via build.rs, app manifests (DPI, long paths), panic hooks and log files, single instance, per-user install and updates, GitHub Actions releases for x64 and ARM64, code signing and checksums. Includes an audit script that checks a project against this list.
---

# Rust desktop apps on Windows

Start with the audit. It reads the project as text and changes nothing:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/audit.py" <project-root> [--json] [--strict]
```

Every finding names the file and line and what it looked for. WARN means a user will
hit it (lost logs, an exe that will not start on a clean PC, an unreproducible
release). INFO is a judgement call, so check the code before changing anything: a
helper exe with no console in every build is deliberate, not a bug. Workspaces are
handled: each binary member is checked.

Then use the references for the fix. Read only the one you need:

- `references/conventions.md` covers Cargo profiles, the subsystem attribute, the static
  CRT, build.rs resources, manifests, logging, panics, errors, single instance, per-user
  paths and threads. Each topic has a snippet to copy.
- `references/release-ci.md` covers the GitHub Actions build and release for x64 and
  ARM64, caching, clippy, the tag-version check, signing, checksums and winget.
- `references/pitfalls.md` lists failures seen in real apps: what you see, the cause and
  the fix.

Rules that hold everywhere:

- Never weaken a test or a perf threshold to make CI pass. A flaky test is a bug to
  find.
- Keep Windows-only code behind `cfg(windows)` so `cargo check` and the tests still run
  on Linux CI.
- An installer or updater change is a release risk. Test the upgrade from the previous
  release, not only a clean install.
- Run `cargo build --release --locked` and `cargo clippy --all-targets -- -D warnings`
  before you call something done. If the project has a release workflow, a dry run
  of its packaging step counts too.
