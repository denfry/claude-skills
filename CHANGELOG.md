# Changelog

## New plugins - 2026-12-10

Each new plugin starts at 1.0.0 and carries its own version in its `plugin.json`.

### Added
- `readonly-guard`: a PreToolUse hook that keeps Claude read-only against systems
  named in `.claude/readonly-guard.json`. It allows listed clients, HTTP methods and
  paths, keeps secrets files unread and asks before anyone edits its own config. A
  broken config or a missing Python fails closed. Five rounds of bypass reports from
  the security-guidance review closed holes in command splitting, quoting, curl option
  parsing, URL normalization, environment variables and glob reach.
- `triage-report`: crash signatures for Python, Rust, JVM, .NET, JavaScript, Go and
  native Windows crashes, a `.triage/known.json` registry whose fixed-in versions catch
  regressions, and safe unpacking of report archives. Skills `triage-report`,
  `fix-report` and `merge-batch`.
- `rust-desktop-windows`: `audit.py` checks a crate or workspace against a Windows
  release checklist. References cover conventions, release CI and known pitfalls.
- `docx-preflight`: `preflight.py` reports what a Word file carries but does not show,
  with an optional ГОСТ 7.32 profile. DTDs are refused at the parser.
- `github-workflow`: skills for issues, pull requests and review feedback; `ghflow.py`
  for PR status, unresolved threads, failed CI logs and text linting; a hook that
  refuses AI attribution in commits, PRs, issues and releases.
- Marketplace entries for codebase-index, build-polished-websites and agent-sync from
  their own repositories, and for the third-party humanizer and humanizing-writing,
  each pinned to a fixed commit.
- The README recommends Anthropic's `security-guidance` plugin.

## [0.5.0] - 2026-12-10

token-efficiency becomes a Claude Code plugin, and several hooks that had silently
done nothing now work.

### Added
- Plugin marketplace: `/plugin marketplace add denfry/claude-skills`, then
  `/plugin install token-efficiency@denfry-skills`. The plugin wires the hooks, so
  nothing is copied by hand and `settings.json` stays untouched.
- `/token-efficiency:stats [days]`: tokens, cache hit rate, per-task medians and
  flagged waste from the recorded metrics. Hidden from the model's skill listing, so it
  adds nothing to the context baseline.
- Plugin settings in `/config` (`userConfig`): refresh interval, warning cap, nudge
  threshold, per-task report, context audit on/off and its threshold. Env vars still
  override them.
- `run.sh` launcher that finds a working Python 3.9+ on any OS and caches the pick.
- End-to-end test suite for every hook, the installer, launcher and stats; CI on Linux,
  macOS and Windows with `claude plugin validate --strict`.
- `.skill` archive for claude.ai built by `scripts/build_skill.py` and attached to
  each GitHub release.

### Fixed
- The depth-request detector read `user_input`; Claude Code sends `prompt`. Requests
  for a detailed answer never relaxed the brevity rules.
- The blind-read check counted lines from `tool_response.text`; a Read returns
  `file.numLines`, so the check never fired.
- `NotebookEdit` reports `notebook_path`; edits to notebooks were not seen.
- The Stop hook's waste notice used `additionalContext`, which makes Claude keep
  working for an extra full-context turn. It is now attached to the next prompt.
- After `/compact` or `/clear`, re-reading a file is legitimate again and no longer
  flagged.
- The eval harness only worked on the author's machine (hard-coded paths) and never
  copied the document fixture for the non-code evals. It now runs in a temp directory
  and loads this checkout with `--plugin-dir`.
- `install.py` refuses to install hooks while the plugin is enabled (they would fire
  twice). The context-budget audit never proposes disabling this plugin.

### Security
- The eval harness no longer runs with `--dangerously-skip-permissions`; it uses
  `acceptEdits` and an explicit `--allowedTools` list (file tools and the sample repo's
  test runners).

### Changed
- Layout: the skill moved to `plugins/token-efficiency/skills/token-efficiency/`; eval
  fixtures moved under `evals/fixtures/`. Manual installs copy from the new path.
- Metrics records now carry a `ts` timestamp.
