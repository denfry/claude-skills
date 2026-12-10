---
name: rust-desktop-windows
description: Use when building, reviewing, releasing or debugging a Rust desktop application for Windows - Cargo release profiles, windows_subsystem, static CRT, icons and VERSIONINFO via build.rs, app manifests (DPI, long paths), panic hooks and log files, single instance, per-user install and updates, GitHub Actions releases for x64 and ARM64, code signing and checksums. Includes an audit script that checks a project against this list.
---

# Rust desktop apps on Windows

Start with the audit. It reads the project as text and changes nothing:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/audit.py" <project-root> [--json] [--strict]
```

Each finding names the file, the line and what the script looked for. WARN means a
user will run into it: lost logs, an exe that will not start on a clean PC, a release
nobody can rebuild. INFO is a judgement call, so read the code before changing
anything; a helper exe that never shows a console, even in debug builds, is usually
deliberate. In a workspace, every binary member is checked.

The references explain the fixes. Read only the one you need:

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
- An installer or updater change can break existing users. Test an upgrade from the
  previous release as well as a clean install.
- Run `cargo build --release --locked` and `cargo clippy --all-targets -- -D warnings`
  before you call something done, and dry-run the packaging step if the project has a
  release workflow.
