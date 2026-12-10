# claude-skills

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Claude Code](https://img.shields.io/badge/Claude%20Code-compatible-blueviolet)](https://claude.com/claude-code)
[![CI](https://github.com/denfry/claude-skills/actions/workflows/ci.yml/badge.svg)](https://github.com/denfry/claude-skills/actions/workflows/ci.yml)
[![claude.ai](https://img.shields.io/badge/claude.ai-compatible-blue)](https://claude.ai)

Plugins and skills for [Claude Code](https://claude.com/claude-code) that I use in my
own work: keeping Claude away from production systems, triaging crash reports,
shipping Rust apps on Windows, checking Word documents before they go out, and
handling GitHub issues and pull requests. Everything installs from one marketplace.

## Install

In Claude Code:

```text
/plugin marketplace add denfry/claude-skills
/plugin install readonly-guard@denfry-skills
```

Install the others the same way, `/plugin install <name>@denfry-skills`, then run
`/reload-plugins` or start a new session. Claude Code 2.1.275 and later also accept
`/plugin install <name> --marketplace denfry/claude-skills` in one step.

The bundled scripts need Python 3.9 or newer on `PATH` (`python3`, `python` or the
Windows `py` launcher) and no packages. codebase-index and agent-sync also need their
CLI from pip.

## What's in it

| Plugin | What it does |
|---|---|
| [readonly-guard](#readonly-guard) | Keeps Claude read-only against systems you name: a production API, a SCADA cloud, a database, an MCP server. |
| [triage-report](#triage-report) | Crash signatures, a known-issues registry, and a reproduce-first fix workflow. |
| [rust-desktop-windows](#rust-desktop-windows) | Audits a Rust desktop app against a Windows release checklist. |
| [docx-preflight](#docx-preflight) | Finds what a .docx carries but does not show, with an optional ГОСТ 7.32 check. |
| [github-workflow](#github-workflow) | Issues, PRs and review feedback through `gh`, with no AI attribution. |
| [token-efficiency](#token-efficiency) | Shorter answers and less context churn, without cutting what the task needs. |
| [codebase-index](https://github.com/denfry/codebase-index) | A local map of a codebase: implementations, callers and change impact with `file:line` evidence. Needs `pip install codebase-index`. |
| [build-polished-websites](https://github.com/denfry/build-polished-websites) | Designing and reviewing production websites: layout, accessibility, technical SEO, Lighthouse budgets. |
| [agent-sync](https://github.com/denfry/agent-sync) | Lets several Claude Code sessions share one repository: presence, task claims, file locks, messages. Needs `pip install claude-agent-sync`. |
| [humanizer](https://github.com/blader/humanizer) | By blader. Rewrites AI-sounding prose and keeps what it says. |
| [humanizing-writing](https://github.com/AshwinSathian/humanize-writing-skill) | By Ashwin Sathian. Rules for writing prose that does not read as machine-made, from the first draft. |

The last five live in their own repositories; this marketplace points at them. The two
writing plugins are other people's work, pinned to a fixed commit, so an upstream change
reaches you only when the pin moves. Neither ships hooks or MCP servers.

I also recommend Anthropic's
[security-guidance](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/security-guidance)
plugin. It warns about risky patterns as Claude edits, reviews the diff at the end of
each turn, and reviews every commit. It comes from the official marketplace that ships
with Claude Code:

```text
/plugin install security-guidance@claude-plugins-official
```

It found every readonly-guard bypass listed in the changelog.

## readonly-guard

Some projects have systems Claude may read but must never change: a cloud SCADA
account, a customer's database, a 1C base. A rule in `CLAUDE.md` is a request. This
plugin enforces the rule. A PreToolUse hook checks every tool call against
`.claude/readonly-guard.json` and refuses what the config does not allow, in every
permission mode, `bypassPermissions` included.

For each system you list its hosts, the clients allowed to reach it (say, a read-only
wrapper script), the HTTP methods and paths that are fine, and which files hold
secrets. A direct `curl -X POST` to the host is refused, and so is a `.env` read or a
Grep that would sweep one up. An edit to the guard's own config needs your
confirmation.

Ask Claude to "set up readonly-guard for this project" and the skill writes the config
from the rules already in your `CLAUDE.md`. To test a config by hand:

```bash
python plugins/readonly-guard/scripts/guard.py --explain
python plugins/readonly-guard/scripts/guard.py --check "curl -X POST https://api.example.com/v1/x"
```

The full schema is in
[references/config.md](plugins/readonly-guard/skills/readonly-guard/references/config.md),
with sample configs in [examples/](plugins/readonly-guard/examples/). If the config is
broken, ordinary reads still work and everything else is refused. If no Python can be
found while a config exists, every tool call is refused.

## triage-report

Give Claude a crash log, a stack trace or a zip of logs from a user and it answers
three things. Which bug is this, have we seen it, and was it already fixed?

```bash
python plugins/triage-report/scripts/triage.py report crash.zip --own mycrate
python plugins/triage-report/scripts/triage.py known add 3f9a1c0b77de --title "Panic on empty playlist" --ticket "#41"
```

The signature is the exception type plus the top frames of your own code, hashed. Line
numbers, paths, Rust symbol hashes and numbers in the message do not change it, so the
same bug gets the same id across versions and machines. Python, Rust, Java/Kotlin,
.NET, JavaScript, Go and native Windows crashes (WER reports, `module+offset` frames)
are supported. The registry lives in `.triage/known.json` and records which version
fixed each issue. A report from an older version gets "ask them to update". A report
from the fixed version or later is flagged as a regression.

Two more skills come with it. `fix-report` writes a test that fails before it touches
the code. `merge-batch` lands several fix branches from parallel agents one at a time,
with tests after each merge. Report archives are unpacked with size and path limits,
and nothing in them is ever run.

## rust-desktop-windows

```bash
python plugins/rust-desktop-windows/scripts/audit.py path/to/app
```

The audit reads a crate or workspace as text and lists, with `file:line`, what a
Windows release usually lacks:

- LTO and stripping in the release profile, and a committed `Cargo.lock`;
- a statically linked C runtime, so the exe starts on a PC without the VC++
  redistributable;
- `windows_subsystem` only in release builds;
- an icon, version info and a DPI- and long-path-aware manifest from `build.rs`;
- a panic hook and a log file, so a release crash leaves a trace;
- CI with `--locked` and clippy, an ARM64 build, checksums, signing, and a check that
  the tag matches the Cargo version.

The skill's references cover the fixes: Cargo profiles, resources, logging, single
instance and per-user paths, a release workflow for x64 and ARM64, and a table of
failures from real apps (error 32 on update, a GDI+ deadlock at exit, the "no disk in
drive" dialog).

## docx-preflight

```bash
python plugins/docx-preflight/scripts/preflight.py report.docx --profile gost-7.32
```

It reports what a reader or a plagiarism checker will find and you might not:

- tracked changes and comments;
- hidden text, white text and 1-pt text;
- zero-width characters;
- words that mix Cyrillic and Latin letters;
- author, company and generator traces (python-docx, pandoc) in the properties;
- "Ошибка! Источник ссылки не найден" and other broken cross-references;
- placeholders and stale fields;
- macros.

`--profile gost-7.32` also checks A4, 30/15/20/20 mm margins, 14 pt Times New Roman,
1.5 spacing and a 1.25 cm indent. The file is never modified, and DTDs are refused at
the parser. The skill tells Claude how to fix each finding in Word.

## github-workflow

Three skills: `issue`, `pull-request` and `pr-feedback`. They cover searching for
duplicates before opening an issue, a PR description that says why and how it was
tested, and going through review threads one by one. The helper does what `gh` cannot
do in one call:

```bash
python plugins/github-workflow/scripts/ghflow.py status        # checks, reviews, open threads
python plugins/github-workflow/scripts/ghflow.py threads       # unresolved review threads with ids
python plugins/github-workflow/scripts/ghflow.py failed        # tails of failed CI logs
python plugins/github-workflow/scripts/ghflow.py lint pr.md    # stock AI phrasing, empty sections
```

A hook refuses any `git commit`, tag, PR, issue, comment or release whose text names an
AI as author: `Co-Authored-By: Claude`, "Generated with Claude Code", the robot emoji.
It also checks `--body-file` and `git commit -F` files. Turn it off with the
`block_ai_attribution` setting in `/plugin`.

## token-efficiency

The aim is the fewest tokens that still get the task right, counted over the whole
session. A clarifying question or a test run that prevents a second attempt is
cheaper overall, so the skill keeps them.

- [SKILL.md](plugins/token-efficiency/skills/token-efficiency/SKILL.md) holds the habits:
  reasoning, prose, code, tool use, context management, where not to cut, and a check
  before sending.
- [Hooks](plugins/token-efficiency/skills/token-efficiency/hooks/README.md) restate
  the core rules each turn and flag re-reads of unchanged files and repeated commands.
  They print a usage report per task and relax the brevity rules when you ask for
  depth, which they detect in more than 12 languages.
- `/token-efficiency:stats [days]` shows tokens, cache hit rate and flagged waste. It
  stays out of the model's skill list, so it costs nothing until you run it.
- [Before/after examples](plugins/token-efficiency/skills/token-efficiency/references/examples.md)
  for code and non-code tasks, and an [A/B harness](plugins/token-efficiency/skills/token-efficiency/evals/)
  to measure the skill against no skill on your machine.

Four tasks, each run with and without the skill. Every run passed all content checks.

| Task | Without skill | With skill | Change |
|---|---|---|---|
| Explain config wiring (depth requested) | 644 words | 421 words | −35% |
| "Which internet plan should I get?" | 255 words | 122 words | −52% |
| "Anything to worry about in these SaaS terms?" | 441 words | 302 words | −32% |
| Targeted repo edit and test run | 61 words | 50 words | −18% |

These numbers predate 0.5.0. Back then the hook that detects depth requests read the
wrong payload field and never fired, so the first row reflects the skill body alone.

If you installed token-efficiency by hand before it was a plugin, remove the old hooks
first, or every hook fires twice:

```bash
python ~/.claude/skills/token-efficiency/hooks/install.py --uninstall
rm -rf ~/.claude/skills/token-efficiency
```

Without plugins, copy the skill folder and let the installer add the hooks to
`settings.json`. It keeps hooks you already have, does not duplicate its own on a
rerun, and refuses to run while the plugin is enabled:

```bash
git clone https://github.com/denfry/claude-skills.git
cp -r claude-skills/plugins/token-efficiency/skills/token-efficiency ~/.claude/skills/
python ~/.claude/skills/token-efficiency/hooks/install.py --dry-run   # inspect first
python ~/.claude/skills/token-efficiency/hooks/install.py
```

On claude.ai, desktop and mobile, upload `token-efficiency.skill` from the
[latest release](https://github.com/denfry/claude-skills/releases/latest) under
Settings → Capabilities → Skills, or build it with `python scripts/build_skill.py`.
The skill works there; the hooks need Claude Code.

## Repository layout

```
.claude-plugin/marketplace.json   the marketplace
plugins/
├── readonly-guard/               scripts/guard.py, examples/, skill and config reference
├── triage-report/                scripts/triage.py; skills triage-report, fix-report, merge-batch
├── rust-desktop-windows/         scripts/audit.py; skill with references/
├── docx-preflight/               scripts/preflight.py; skill
├── github-workflow/              scripts/ghflow.py, attribution hook; skills issue, pull-request, pr-feedback
└── token-efficiency/
    ├── .claude-plugin/plugin.json
    ├── hooks/hooks.json          wires the hook scripts
    └── skills/
        ├── stats/SKILL.md        /token-efficiency:stats
        └── token-efficiency/
            ├── SKILL.md
            ├── CORE.md           the subset a hook injects each turn
            ├── hooks/            hook scripts, launcher, install.py, stats.py
            ├── evals/            A/B harness, prompts, fixtures
            └── references/       worked examples
scripts/                          .skill packaging, release-notes helper
tests/                            tests for every hook and script
```

## Development

```bash
python -m pip install pytest
python -m pytest -q tests
for p in plugins/*/; do claude plugin validate "$p" --strict; done
claude plugin validate .
claude --plugin-dir ./plugins/readonly-guard      # try a plugin from the working tree
```

The tests run hooks and scripts as subprocesses with real Claude Code payloads and a
throwaway `HOME`, so your own settings stay untouched. CI runs them on Linux, macOS and
Windows with Python 3.9 and 3.13. The token-efficiency eval harness
(`evals/measure.py --reps 3`) makes real, billed `claude -p` calls against this
checkout.

To release token-efficiency, bump `version` in its `plugin.json`, add a `CHANGELOG.md`
section, and push a `vX.Y.Z` tag. The release workflow checks the tag against the
manifest and attaches the `.skill` archive.

## Contributing

Pull requests are welcome. A new skill goes in as its own plugin under
`plugins/<name>/`, with an entry in `.claude-plugin/marketplace.json`. Write the
`description` so Claude can tell when to use the skill, keep `SKILL.md` short and move
long material to `references/`. Anything that runs code needs tests. CI has to pass,
`claude plugin validate --strict` included.

## License

[MIT](LICENSE)
