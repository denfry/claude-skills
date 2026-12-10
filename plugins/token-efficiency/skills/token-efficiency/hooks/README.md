# Always-on layer

Claude loads a skill on demand: only its `name` and `description` sit in context, and
the model decides when to read the rest. That suits a workflow skill. token-efficiency
is meant to apply to every response, and loaded once it stops having an effect a few
dozen turns into a long session.

These hooks keep it in effect. They run in the harness, so they fire every time,
whatever the model decides.

| Hook | Event | What it does |
|---|---|---|
| `context_budget.py` | `SessionStart` | At most once a week, audits the always-on context: plugins, skills, agents and MCP servers unused for 30 days. It speaks only when more than 4k tokens could be recovered. After `/compact` or `/clear` it resets the read history instead. `--report`, `--fix` and `--restore` run it by hand. |
| `efficiency_core.py` | `UserPromptSubmit` | Restates the core rules each turn: the full text on turn 1 and every 10th turn, one line otherwise. When the prompt asks for thoroughness it sends the depth guardrail instead of the brevity rules. Depth requests are detected in EN, RU, UK, ES, PT, IT, FR, DE, ZH, JA and KO. |
| `trajectory_guard.py` | `PostToolUse` | Speaks only on a concrete waste pattern: re-reading an unchanged range, reading a file back after this turn's own edit, reading a large file whole without searching first, or re-running a build or test that already ran. |
| `session_report.py` | `Stop` | After each task, parses the transcript and shows a one-line report: wall-clock time, input and output tokens, cache hit rate, tool calls, and one tip. It goes out as `systemMessage`, which the terminal shows and the model never sees, so it costs no tokens. It also appends per-turn metrics to `~/.claude/state/token-efficiency/metrics.jsonl`. Once enough waste has piled up, it queues a note for your next prompt; returning the note from `Stop` would force an extra full-context turn. |

The injection costs about 130 tokens on a refresh turn and 35 on the others. Sending
the whole `SKILL.md` every turn would cost more than it saves.

## Install

The plugin wires the hooks itself; see the [repository README](../../../../../README.md#install).
`run.sh` picks a working Python 3.9+ (`python3`, `python` or `py`) and caches the
choice, so each hook costs one interpreter start.

For a manual install of the skill folder:

```bash
python hooks/install.py --dry-run   # inspect the resulting hooks block
python hooks/install.py             # write it, after backing up settings.json
```

The installer keeps hooks you already have on the same events and replaces its own
entries on a rerun. `--settings PATH` writes somewhere else, such as a project's
`.claude/settings.json`, and `--uninstall` removes the entries. It refuses to run while
the plugin is enabled, since every hook would then fire twice. Restart Claude Code
afterwards.

The hook commands use the `python` that ran `install.py`, so run it with the
interpreter you want the hooks to use.

## Usage report

`stats.py`, or `/token-efficiency:stats` from the plugin, summarizes `metrics.jsonl`:
tokens, cache hit rate, median cost per task and flagged waste.

```bash
python hooks/stats.py --days 30
```

## Tuning

With the plugin, the settings are in `/config`, and the install dialog asks for them.
An environment variable with the same meaning overrides the plugin setting. For a
manual install, environment variables are the only way to tune the hooks.

| Plugin setting | Env var | Default | Effect |
|---|---|---|---|
| none | `TOKEN_EFFICIENCY_OFF` | unset | `1` disables all hooks; the eval harness uses it for the baseline arm. Plugin users disable the plugin in `/plugin` |
| `task_report` | `TOKEN_EFFICIENCY_TASK_REPORT` | on | Usage line after each task |
| `refresh_every` | `TOKEN_EFFICIENCY_REFRESH` | `10` | Send the full rules every N turns |
| `max_warnings` | `TOKEN_EFFICIENCY_MAX_WARN` | `12` | Most trajectory warnings per session |
| `report_after` | `TOKEN_EFFICIENCY_REPORT_AT` | `3` | New waste events before a note is queued for the next prompt |
| `context_audit` | `TOKEN_EFFICIENCY_CONTEXT_AUDIT` | on | Weekly audit of unused always-on context at session start |
| `context_audit_min_tokens` | `TOKEN_EFFICIENCY_BUDGET_MIN` | `4000` | Stay silent below this many recoverable tokens per request |
| none | `TOKEN_EFFICIENCY_AUTOFIX` | unset | `1` makes the audit prune instead of only reporting; `--restore` undoes it |

## Design notes

Every warning names something you can check: a range, a turn, a command. A hook that
nags on a hunch costs tokens on every false alarm and teaches the model to ignore it.

False alarms are ruled out by the checks themselves. An `Edit` or `Write` clears the
read record for that path, so re-reading changed content stays silent. The rerun check
matches only build, test and lint runners, so `git status` can run as often as needed.

After `/compact` or `/clear` the earlier tool output is no longer in context, so the
read and command history is dropped and re-reading is fine again.

The state files are advisory. Tool calls batched in one turn race on read-modify-write,
and a lost update costs one missed warning. Nothing depends on
`~/.claude/state/token-efficiency/`: deleting it is safe, and files older than 7 days
are pruned automatically.

The hooks never break a session. Every entry point catches its exceptions and exits 0,
so a malformed payload produces silence, not a failed turn.
