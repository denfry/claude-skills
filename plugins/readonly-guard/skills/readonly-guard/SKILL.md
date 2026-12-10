---
name: readonly-guard
description: Set up or change hard read-only protection for production systems, live APIs, SCADA/IoT clouds, accounting bases (1C), databases, MCP write tools or secret files. Use when the user says an external system must only be read, asks to forbid writes, endpoints, tools or .env access, or when a CLAUDE.md states a "read-only" / "never write" / "не подключаться" rule that is still only prose.
---

# readonly-guard

Claude can lose track of a rule written in CLAUDE.md. This plugin turns the rule into a
`PreToolUse` hook that refuses the call before it runs, in every permission mode,
bypassPermissions included. Rules live in the project's `.claude/readonly-guard.json`.
`~/.claude/readonly-guard.json`, if it exists, is merged in and applies everywhere.

## Turning prose rules into a config

1. Find the rules in CLAUDE.md, AGENTS.md and the README: read-only, never write, do
   not connect, do not open, do not read the credentials. Ask the user only for what
   the files leave open, usually the exact API host and the approved client command.
2. Map each rule to a field. The full schema and matching rules are in
   [references/config.md](references/config.md).

   | The rule says | Field |
   |---|---|
   | "only through `node tools/x.mjs`" | `clients` plus `"direct": "deny"` |
   | "never call write-*, modbus/*, ..." | `deny_paths` (`*` spans segments) |
   | "only these three GET methods" | `allow_methods` plus `allow_paths` (`*` is one segment) |
   | "and never write such calls into code" | `"scan_code": true` |
   | "do not use the X tool" (MCP) | `deny_tools` |
   | "do not read, print or commit .env" | `protect_files` |
   | "never the production base, Ref or context" | `deny_patterns` (regex) |
   | "ask me first" rather than "never" | `"action": "ask"` on that rule |

   Put the user's reason in `why`. The model sees it when a call is refused. Start
   from the closest file in `${CLAUDE_PLUGIN_ROOT}/examples/`.
3. Validate the config and list the rules in force:
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/guard.py" --explain`
4. Test the calls that matter, one forbidden and one legitimate. Exit code 2 means
   refused:
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/guard.py" --check "node tools/x.mjs parameters/write-data 1"`
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/guard.py" --check '{"url": "https://host/path"}' --tool WebFetch`
   If a legitimate read comes back refused, the config is wrong. Fix it before you
   finish.
5. Keep the prose rule in CLAUDE.md. The config enforces it, and the prose tells the
   next reader why it exists.

## When a call is refused

The refusal is a decision the user made in advance. Do not look for another route to
the same effect, such as a different client, a script or an encoded URL. Tell the user
what you meant to run and why, and let them run it or change the config.

## Limits to mention during setup

The guard reads the tool call. It cannot see what a program does once it runs, so a
script that builds the URL itself, or a binary with its own write path, gets past it.
It catches an agent's mistakes. A read-only account or API key is the real protection;
suggest one whenever the system offers it.

A broken config fails closed. Every call that could reach a system is refused until the
JSON is fixed, while reading files and editing the config still work, so the fix can
happen in the same session.
