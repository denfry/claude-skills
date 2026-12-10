# Changelog

## [0.5.0] - 2026-12-10

Packaged as a Claude Code plugin, plus fixes for hooks that had been silently doing
nothing.

### Added
- Plugin marketplace: `/plugin marketplace add denfry/claude-skills`, then
  `/plugin install token-efficiency@denfry-skills`. Hooks are wired by the plugin; no
  manual copying or `settings.json` edits.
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
  working for an extra full-context turn. It now rides along with the next prompt.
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
