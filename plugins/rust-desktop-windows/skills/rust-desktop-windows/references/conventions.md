# Conventions

## Cargo profiles

```toml
[profile.release]
opt-level = 3
lto = "thin"          # most of fat LTO's win at a fraction of the link time
codegen-units = 4
strip = true          # symbols out of the shipped exe; keep a .pdb for crash reports
# panic = "abort"     # smaller, but Drop does not run on panic: temp files and locks stay

[profile.dev.package."*"]
opt-level = 2         # dependencies fast in debug (image decoding, compression, GUI)

[profile.fast]        # release speed, quick builds, for profiling and local testing
inherits = "release"
lto = false
codegen-units = 16
```

Keep a `.pdb` per release (`split-debuginfo` is the default on MSVC) next to the build
artefacts, not in the zip. Without the exact matching pdb, a crash address cannot be
symbolized.

## Subsystem

```rust
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
```

The release build gets no console window. The debug build keeps stderr, so panics and
logs stay visible. Make it unconditional only for helpers that must never flash a
console (elevated helpers, scheduled tasks).

## Static C runtime

`.cargo/config.toml`:

```toml
[target.'cfg(all(windows, target_env = "msvc"))']
rustflags = ["-C", "target-feature=+crt-static"]
```

Without it the exe needs the VC++ redistributable. On a clean machine it fails with
"VCRUNTIME140.dll was not found", before your code ever runs.

## Resources: icon, version info, manifest

`app.rc`:

```rc
1 ICON "assets/app.ico"
1 24 "app.manifest"
1 VERSIONINFO
FILEVERSION     0,0,0,0
PRODUCTVERSION  0,0,0,0
BEGIN
  BLOCK "StringFileInfo" BEGIN BLOCK "040904b0" BEGIN
    VALUE "ProductName", "App"
    VALUE "FileDescription", "App"
    VALUE "ProductVersion", "0.0.0"
    VALUE "CompanyName", "You"
  END END
  BLOCK "VarFileInfo" BEGIN VALUE "Translation", 0x409, 1200 END
END
```

`build.rs` patches the version from `CARGO_PKG_VERSION`. Write the patched copy to
`OUT_DIR`, never back into the source tree. Then:

```rust
fn main() {
    println!("cargo:rerun-if-changed=app.rc");
    println!("cargo:rerun-if-changed=assets/app.ico");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") { return; }
    let rc = patch_version("app.rc"); // writes $OUT_DIR/app.rc, returns its path
    // No rc.exe (a build without the Windows SDK): warn and build without an icon
    // instead of failing.
    if let Err(e) = embed_resource::compile(&rc, embed_resource::NONE).manifest_optional() {
        println!("cargo:warning=resources not embedded: {e}");
    }
}
```

Every `rerun-if-changed` path must exist. A missing one makes cargo rerun build.rs
on every build.

`app.manifest`: DPI awareness (`PerMonitorV2`), `longPathAware`, Common Controls v6,
and `supportedOS` for Windows 10/11. Without it the UI is blurry on scaled screens and
paths over 260 characters fail even when the registry allows long paths.

## Errors, logs, panics

- Use `anyhow` in the application and `thiserror` in library crates. Show the user the
  message and the context chain. Never show a raw `Debug` dump.
- Use `log` with `env_logger` (default filter `warn`, override with `RUST_LOG`) and
  copy the output to a file as well. A windows-subsystem release has no stderr, so logs
  that go only there are lost:

  ```rust
  env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("warn"))
      .target(env_logger::Target::Pipe(Box::new(Tee::new(log_path()?))))
      .init();
  ```

  `Tee` writes to stderr and to the file. Rotate the file at startup when it passes a
  few MB, keep one old copy, and put it under `%LOCALAPPDATA%\<App>\logs`.
- Install a panic hook as the first thing in `main`. Write the message, location,
  thread name, app version and `Backtrace::force_capture()` to `crash.log` next to the
  logs, then call the previous hook. The user then has something to send, and
  `triage-report` can sign it.

## Process and paths

- Install per user. Data goes in `%LOCALAPPDATA%\<App>`, settings in
  `%APPDATA%\<App>` and registry keys under HKCU only. That way neither install nor
  update needs elevation.
- Portable mode (a marker file next to the exe) keeps everything beside the exe and
  must never create `%LOCALAPPDATA%\<App>`.
- Add env overrides for the config dir and for allowing a second instance (`APP_CONFIG_DIR`,
  `APP_MULTI_INSTANCE=1`) so tests and support can run a clean copy.
- Single instance: a per-user named pipe `\\.\pipe\<app>-<user-sid>`. The second
  launch sends its arguments to the first and exits. Avoid a global mutex, because it
  blocks other users on the same machine.
- Build stamp: run `git --no-optional-locks rev-parse --short HEAD` in build.rs, and
  fall back to "unknown" outside a git checkout. Without `--no-optional-locks` the
  stamp step fights an IDE for `index.lock`.

## Threads

- Blocking work (disk, network, decoding) runs on named threads
  (`std::thread::Builder::new().name(..)`) or a small pool. Never run it on the UI thread.
- To send the UI the latest state, use a single-slot channel: a `Mutex<Option<T>>` and
  a wake-up. The UI only ever draws the newest snapshot, and an unbounded queue makes it
  work through stale ones first.
- File watching: debounce (`notify-debouncer-full`, about 200 ms) and rescan when the
  watcher reports an overflow. Events get dropped under load.
- In debug builds, log a warning when one UI frame or handler takes more than 100 ms. It
  catches blocking calls early.

## i18n

Put strings in `locales/<lang>.json` and look them up with `t!("key")`. Keep keys
English-ish and stable. A missing key falls back to English, never to an empty label.
Windows fonts have no flag emoji, so do not use flags as language icons.
