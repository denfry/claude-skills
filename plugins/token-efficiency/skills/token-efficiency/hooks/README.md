# Always-on layer

A skill body is model-invoked: only its `name` and `description` sit in context, and
the model decides whether to load the rest. That is the right design for a workflow
skill, and the wrong one for a skill whose whole premise is "apply this to every
response" — it fires on the first turn and drifts out of effect over a long session.

These hooks close that gap. They run in the harness, not the model, so they are
deterministic rather than advisory.

| Hook | Event | What it does |
|---|---|---|
| `context_budget.py` | `SessionStart` | Audits the always-on context baseline (plugins, skills, agents, MCP servers unused for 30 days) at most weekly and mentions it only above 4k recoverable tokens. After `/compact` or `/clear` it resets the read history instead. `--report`, `--fix`, `--restore` for manual use. |
| `efficiency_core.py` | `UserPromptSubmit` | Re-injects the core contract every turn. Full text on turn 1 and every 10th turn, one line otherwise, and the depth *guardrail* instead of the brevity rules when the prompt asks for thoroughness (detected in 12+ languages: EN, RU, UK, ES, PT, IT, FR, DE, ZH, JA, KO). |
| `trajectory_guard.py` | `PostToolUse` | Watches the trajectory and speaks only on a concrete waste pattern: re-reading an unchanged range, reading a file back after this turn's own edit, reading a large file whole with no prior search, or re-running a build/test that already ran. |
| `session_report.py` | `Stop` | On every task completion, parses the transcript and shows the user a one-line usage report — wall-clock time, input/output tokens, cache hit rate, tool calls — plus one targeted optimization tip. Sent as `systemMessage`, so it displays in the terminal but costs zero model tokens. Also appends per-turn metrics to `~/.claude/state/token-efficiency/metrics.jsonl`, and, once enough waste has piled up to be worth saying, queues a note that rides along with the user's *next* prompt — a `Stop` hook that returned it directly would force an extra full-context model turn. |

The injection budget is deliberately small: roughly 130 tokens on a refresh turn and 35
on the others. A hook that re-sent the whole `SKILL.md` every turn would cost more than
the behaviour it buys.

## Install

As a plugin (recommended), the hooks come wired up and need no setup — see the
[repository README](../../../../../README.md#installing). `run.sh` picks a working Python
3.9+ (`python3`, `python` or `py`) and caches the choice, so each hook costs one
interpreter start.

For a manual install of the skill folder:

```bash
python hooks/install.py --dry-run   # inspect the resulting hooks block
python hooks/install.py             # write it, after backing up settings.json
```

Additive and idempotent: existing hooks on the same events are kept, and re-running
replaces this skill's entries instead of stacking duplicates. Point it elsewhere with
`--settings PATH` (e.g. a project's `.claude/settings.json`), and undo with
`--uninstall`. It refuses to install while the plugin is enabled, since every hook
would then fire twice. Restart Claude Code afterwards.

The commands are written with the `python` that ran `install.py`, so run it with the
interpreter you want the hooks to use.

## Usage report

`stats.py` (or `/token-efficiency:stats` from the plugin) summarizes
`metrics.jsonl`: tokens, cache hit rate, median per-task cost and flagged waste.

```bash
python hooks/stats.py --days 30
```

## Tuning

Installed as a plugin, the settings are in `/config` (or asked for in the install
dialog). An env var with the same meaning overrides the plugin setting, and is the only
way to tune a manual install.

| Plugin setting | Env var | Default | Effect |
|---|---|---|---|
| — | `TOKEN_EFFICIENCY_OFF` | unset | `1` disables all hooks (the eval harness uses it for the baseline arm); plugin users disable the plugin in `/plugin` |
| `task_report` | `TOKEN_EFFICIENCY_TASK_REPORT` | on | Per-task usage line after each task |
| `refresh_every` | `TOKEN_EFFICIENCY_REFRESH` | `10` | Re-inject the full contract every N turns |
| `max_warnings` | `TOKEN_EFFICIENCY_MAX_WARN` | `12` | Cap trajectory warnings per session |
| `report_after` | `TOKEN_EFFICIENCY_REPORT_AT` | `3` | New waste events before a note rides along with the next prompt |
| `context_audit` | `TOKEN_EFFICIENCY_CONTEXT_AUDIT` | on | Weekly audit of unused always-on context at session start |
| `context_audit_min_tokens` | `TOKEN_EFFICIENCY_BUDGET_MIN` | `4000` | Stay silent below this many recoverable tokens per request |
| — | `TOKEN_EFFICIENCY_AUTOFIX` | unset | `1` makes the audit prune instead of only reporting (reversible with `--restore`) |

## Design notes

- **Every warning is checkable.** The guard never says "that felt verbose" — it fires
  on a fact it can point at (this range, that turn, this command). Advisory nagging
  from a hook is worse than no hook, because it costs tokens on every false positive.
- **False positives were designed out, not tuned out.** An `Edit`/`Write` clears the
  read record for that path, so re-reading genuinely changed content is silent. The
  rerun check ignores cheap, legitimately-repeated commands like `git status` and only
  matches build/test/lint runners.
- **Compaction resets the record.** After `/compact` or `/clear` the earlier tool output is
  gone from context, so the read/command history is dropped and re-reading is silent again.
- **State is advisory.** Batched tool calls in one turn race on read-modify-write, so
  an occasional lost update just means one missed warning. Nothing about the session
  depends on `~/.claude/state/token-efficiency/`; deleting it is always safe, and files
  older than 7 days are pruned automatically.
- **The hooks never break the session.** Every entry point swallows exceptions and
  exits 0. A malformed payload produces silence, not a failed turn.
