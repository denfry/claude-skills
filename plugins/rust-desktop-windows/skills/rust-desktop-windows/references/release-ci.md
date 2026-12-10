# CI and releases (GitHub Actions)

## Checks on every push

```yaml
jobs:
  test:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@<sha>          # pin third-party actions to a full SHA
      - uses: dtolnay/rust-toolchain@<sha>
        with: { toolchain: stable, components: clippy }
      - uses: Swatinem/rust-cache@<sha>
        with:
          save-if: ${{ github.ref == 'refs/heads/main' }}   # PR caches never evict main's
      - run: cargo clippy --all-targets --locked -- -D warnings
      - run: cargo test --locked
```

Mark slow perf tests `#[ignore]` and run them in a separate job with
`cargo test --release -- --ignored`. Never raise a threshold to turn the job green.

## Release on a tag

```yaml
on: { push: { tags: ["v*"] } }
permissions: { contents: write }
jobs:
  release:
    runs-on: windows-latest
    strategy:
      matrix:
        include:
          - { target: x86_64-pc-windows-msvc,  arch: x64 }
          - { target: aarch64-pc-windows-msvc, arch: arm64 }   # cross-compiles on x64
    steps:
      - uses: actions/checkout@<sha>
      - uses: dtolnay/rust-toolchain@<sha>
        with: { toolchain: stable, targets: "${{ matrix.target }}" }
      - name: Tag matches Cargo.toml
        shell: pwsh
        run: |
          $v = (cargo metadata --no-deps --format-version 1 | ConvertFrom-Json).packages[0].version
          if ("v$v" -ne "${{ github.ref_name }}") { throw "tag ${{ github.ref_name }} != Cargo $v" }
      - run: cargo build --release --locked --target ${{ matrix.target }}
      - name: Sign                       # before packing, so the zip holds the signed exe
        run: ./scripts/sign.ps1 target/${{ matrix.target }}/release/app.exe
      - name: Pack
        shell: pwsh
        run: |
          $name = "app-${{ github.ref_name }}-${{ matrix.arch }}.zip"
          Compress-Archive target/${{ matrix.target }}/release/app.exe $name
          (Get-FileHash $name -Algorithm SHA256).Hash.ToLower() + "  $name" | Out-File "$name.sha256" -Encoding ascii
      - run: gh release create "${{ github.ref_name }}" --verify-tag --generate-notes app-*.zip app-*.sha256 || gh release upload "${{ github.ref_name }}" app-*.zip app-*.sha256
        env: { GH_TOKEN: "${{ github.token }}" }
```

For a multi-crate workspace, pick the package by name in `cargo metadata`, not
`packages[0]`.

## Signing

- Azure Trusted Signing or a cloud HSM certificate are the realistic options. EV
  certificates on USB tokens do not work in hosted CI.
- After signing, run `Get-AuthenticodeSignature app.exe` and fail the job unless
  `Status -eq 'Valid'`.
- Sign every exe and dll you ship, including helpers and the updater.
- Unsigned or newly signed binaries get SmartScreen warnings until they build up
  reputation, and some antivirus engines flag self-extracting stubs (Velopack's
  included). Submit false positives to the vendors and say so in the release notes.

## Updates and winget

- The updater replaces files in the install folder. Any process whose cwd is that
  folder blocks the replace with error 32, and that includes your own app, so the app
  should leave it at startup (`set_current_dir` to the data dir).
- Sign update packages with minisign or similar, and verify the signature before
  applying.
- The winget-releaser action fails until the first version of the package has been
  merged into winget-pkgs by hand. Submit that one with `wingetcreate`.
