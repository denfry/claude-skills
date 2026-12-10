# claude-skills

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Claude Code](https://img.shields.io/badge/Claude%20Code-compatible-blueviolet)](https://claude.com/claude-code)
[![CI](https://github.com/denfry/claude-skills/actions/workflows/ci.yml/badge.svg)](https://github.com/denfry/claude-skills/actions/workflows/ci.yml)
[![claude.ai](https://img.shields.io/badge/claude.ai-compatible-blue)](https://claude.ai)

A collection of skills for [Claude Code](https://claude.com/claude-code), claude.ai,
and other Claude agent surfaces.

## Plugins

All of them install from one marketplace (see [Installing](#installing)).

| Plugin | What it does |
|---|---|
| [token-efficiency](plugins/token-efficiency/skills/token-efficiency/SKILL.md) | Governs how Claude reasons, writes, uses tools and manages context on every response, so output and context growth stay small without losing accuracy. Hooks flag blind re-reads and repeated commands; `/token-efficiency:stats` shows the session numbers. |
| [readonly-guard](plugins/readonly-guard/skills/readonly-guard/SKILL.md) | A PreToolUse hook that keeps Claude read-only against systems you name (a production API, a SCADA cloud, a database, an MCP server): only allowed clients, methods and paths go through, secrets files stay unread, and the rules hold in every permission mode. |
| [triage-report](plugins/triage-report/skills/triage-report/SKILL.md) | From a crash log or user bug report to a fix with a test: stable crash signatures for Python, Rust, JVM, .NET, JS, Go and native Windows crashes, a known-issues registry that spots regressions, and skills for reproduce-first fixing and merging parallel fix branches. |
| [rust-desktop-windows](plugins/rust-desktop-windows/skills/rust-desktop-windows/SKILL.md) | Shipping Rust desktop apps on Windows: an audit script that checks a crate or workspace (release profile, static CRT, subsystem, icon and manifest, panic hook and log file, CI, signing, ARM64), plus conventions, release CI and a pitfalls table. |
| [docx-preflight](plugins/docx-preflight/skills/docx-preflight/SKILL.md) | Checks a Word document before it goes out: tracked changes, comments, hidden, white and tiny text, invisible characters, Cyrillic-Latin homoglyphs, names in the properties, broken cross-references, placeholders, macros, and an optional ГОСТ 7.32 profile. Read-only, no dependencies. |
| [github-workflow](plugins/github-workflow/skills/pull-request/SKILL.md) | Issues, pull requests and review feedback with `gh`, written like a person wrote them: PR status, unresolved review threads and failed CI logs in one command, a linter for stock AI phrasing, and a hook that blocks AI attribution in commits, PRs, issues and releases. |
| [codebase-index](https://github.com/denfry/codebase-index) | A local map of your codebase: find implementations, trace behaviour and predict change impact with `file:line` evidence. Needs `pip install codebase-index`. |
| [build-polished-websites](https://github.com/denfry/build-polished-websites) | Design, build or review production websites without the generic AI look: layout, accessibility, technical SEO, Lighthouse quality gates. |
| [agent-sync](https://github.com/denfry/agent-sync) | Several Claude Code sessions in one repository: presence, task claims, file locks and messages. Needs `pip install claude-agent-sync`. |
| [humanizer](https://github.com/blader/humanizer) | By blader. An editing pass that rewrites AI-sounding prose without changing what it says. |
| [humanizing-writing](https://github.com/AshwinSathian/humanize-writing-skill) | By Ashwin Sathian. Rules for prose that does not read as machine-written, applied while drafting. |

The last two are other people's work, listed from their own repositories and pinned to
a reviewed commit (neither ships hooks or MCP servers). Together with github-workflow's
linter they cover text Claude writes for people: the hook stops attribution, the
linter flags stock phrasing in PRs and issues, and the two writing plugins fix the
prose itself.

### Works well with

[`security-guidance`](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/security-guidance),
Anthropic's official security plugin: pattern warnings on edits, an LLM review of
the diff when Claude finishes a turn, and an agentic review on every `git commit`.
It comes from the official marketplace, which Claude Code ships with:

```text
/plugin install security-guidance@claude-plugins-official
```

It pairs naturally with readonly-guard: one stops Claude from touching what it must
not, the other catches what Claude writes. Every readonly-guard bypass fixed so far
was first reported by it.

## token-efficiency

**The core idea:** the goal is never "say less" — it is the smallest set of
high-signal tokens that gets the outcome right, measured across the whole session,
not one message. Cutting a needed clarifying question or a verification run to save
tokens is a false economy the skill explicitly forbids.

### What you get

- **The skill body** ([SKILL.md](plugins/token-efficiency/skills/token-efficiency/SKILL.md)) — seven sections
  of standing habits: efficient reasoning, prose, code, agentic tool use, context-window
  management, guardrails on where *not* to cut, and a pre-send self-check.
- **A usage report you can ask for** — `/token-efficiency:stats` summarizes tokens,
  cache hit rate and flagged waste over the last N days.
- **An always-on hook layer** ([hooks/](plugins/token-efficiency/skills/token-efficiency/hooks/README.md)),
  Claude Code only — re-injects the core contract every turn, flags concrete tool-use
  waste (redundant re-reads, needless re-runs) as it happens, and prints a per-task
  usage report. Detects explicit requests for depth in 12+ languages and backs off
  the brevity rules when it sees one.
- **Worked before/after examples** ([references/examples.md](plugins/token-efficiency/skills/token-efficiency/references/examples.md))
  — code *and* non-code: repo edits, contract review, plan comparison, email drafting.
- **An A/B eval harness** ([evals/](plugins/token-efficiency/skills/token-efficiency/evals/)) for measuring
  the skill against a no-skill baseline on your own machine.

### Measured results

Four eval tasks (two agentic repo tasks, two everyday non-developer tasks), each run
with and without the skill. All runs pass 100% of the content assertions — the skill
does not trade correctness for brevity. The difference is size:

| Task | Without skill | With skill | Reduction |
|---|---|---|---|
| Explain config wiring (explicit depth requested) | 644 words | 421 words | −35% |
| "Which internet plan should I get?" | 255 words | 122 words | −52% |
| "Anything to worry about in these SaaS terms?" | 441 words | 302 words | −32% |
| Targeted repo edit + test run | 61 words | 50 words | −18% |

Same coverage of the substance in every case — the guardrails kept the safety caveats
and the explicitly-requested depth intact. These numbers predate 0.5.0: back then the
hook-side depth detector read the wrong payload field and never fired, so the depth row
reflects the skill body alone. Reproduce with the harness in
[evals/](plugins/token-efficiency/skills/token-efficiency/evals/).

## Installing

### Claude Code (recommended: as a plugin)

Inside Claude Code:

```text
/plugin marketplace add denfry/claude-skills
/plugin install token-efficiency@denfry-skills
```

Every other plugin installs the same way: `/plugin install <name>@denfry-skills`,
for example `readonly-guard@denfry-skills` or `docx-preflight@denfry-skills`. All the
bundled scripts need Python 3.9+ and nothing else; codebase-index and agent-sync also
need their CLI from pip.

Or in one step on Claude Code 2.1.275 or later:

```text
/plugin install token-efficiency --marketplace denfry/claude-skills
```

That is the whole setup. The plugin brings the skill and wires the hooks itself, with
nothing copied by hand and no `settings.json` edits. Updates arrive through `/plugin`,
and disabling the plugin there switches everything off at once. Run `/reload-plugins`
or start a new session to pick it up.

The hooks need Python 3.9+ on `PATH` (`python3`, `python` or the Windows `py`
launcher; the first that works is used). Without Python the hooks stay silent and the
skill still works.

Check what it has measured at any time:

```text
/token-efficiency:stats        # last 7 days
/token-efficiency:stats 30
```

The command costs nothing until you run it: it is hidden from the model's skill
listing.

**Migrating from a manual install?** Remove the old hooks first, or every hook will
fire twice:

```bash
python ~/.claude/skills/token-efficiency/hooks/install.py --uninstall
rm -rf ~/.claude/skills/token-efficiency
```

### Claude Code (manual)

If you'd rather not use plugins:

```bash
git clone https://github.com/denfry/claude-skills.git
cp -r claude-skills/plugins/token-efficiency/skills/token-efficiency ~/.claude/skills/
python ~/.claude/skills/token-efficiency/hooks/install.py --dry-run   # inspect first
python ~/.claude/skills/token-efficiency/hooks/install.py
```

The install is additive and idempotent: hooks you already have on the same events are
kept, re-running replaces this skill's entries instead of stacking duplicates, and
`--uninstall` removes them. It refuses to run while the plugin is enabled. See
[hooks/README.md](plugins/token-efficiency/skills/token-efficiency/hooks/README.md)
for what each hook does and the env vars that tune them.

### claude.ai / desktop / mobile

Download `token-efficiency.skill` from the
[latest release](https://github.com/denfry/claude-skills/releases/latest) (or build it
with `python scripts/build_skill.py`) and upload it under **Settings → Capabilities →
Skills**. Everything except the hooks works there: hooks need the Claude Code harness,
and the skill body does not depend on them.

## Repository layout

```
.claude-plugin/marketplace.json   — this repo as a plugin marketplace
plugins/
├── readonly-guard/               — PreToolUse guard: scripts/guard.py, examples/, skill
├── triage-report/                — scripts/triage.py, skills triage-report, fix-report, merge-batch
├── rust-desktop-windows/         — scripts/audit.py, skill with references/
├── docx-preflight/               — scripts/preflight.py, skill
├── github-workflow/              — scripts/ghflow.py, attribution hook, skills issue, pull-request, pr-feedback
└── token-efficiency/
    ├── .claude-plugin/plugin.json
    ├── hooks/hooks.json          — wires the hook scripts when installed as a plugin
    └── skills/
        ├── stats/SKILL.md        — /token-efficiency:stats (user-invoked only)
        └── token-efficiency/
            ├── SKILL.md          — the skill: frontmatter (name, description) + body
            ├── CORE.md           — the always-on subset, injected by a hook each turn
            ├── hooks/            — hook scripts, launcher, install.py, stats.py
            ├── evals/            — A/B harness, eval prompts and fixtures
            └── references/       — worked examples, loaded on demand
scripts/                          — .skill packaging, release-notes helper
tests/                            — end-to-end tests for every hook and script
```

`SKILL.md` frontmatter is what Claude uses to decide *when* to consult a skill, so the
`description` is written to trigger reliably rather than just to summarize. The body
stays under ~500 lines; bulky material lives under `references/` and is linked from it.

## Development

```bash
python -m pip install pytest
python -m pytest -q tests                              # hooks, installer, launcher, stats
claude plugin validate ./plugins/token-efficiency --strict
claude --plugin-dir ./plugins/token-efficiency         # try the working tree live
python plugins/token-efficiency/skills/token-efficiency/evals/measure.py --reps 3
```

The tests run each hook as a subprocess with a real Claude Code payload and a
throwaway `HOME`, so they never touch your own settings or state. CI runs them on
Linux, macOS and Windows. The eval harness makes real, billed `claude -p` calls; it
loads this checkout as a plugin for the skill arm, so it measures the code in front of
you, not whatever version is installed.

Releasing: bump `version` in `plugin.json`, add a `CHANGELOG.md` section, tag `vX.Y.Z`
and push the tag. The release workflow checks the tag against `plugin.json` and
attaches the `.skill` archive.

## Contributing

New skills or improvements are welcome via PR. A new skill goes in as its own plugin
under `plugins/<name>/` with an entry in `.claude-plugin/marketplace.json`: a lean
`SKILL.md` with a specific, trigger-ready `description`, bulky material under
`references/`, and tests for anything that runs code. CI must pass, including
`claude plugin validate --strict`.

## License

[MIT](LICENSE)
