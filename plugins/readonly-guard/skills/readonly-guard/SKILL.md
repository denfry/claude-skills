---
name: readonly-guard
description: Set up or change hard read-only protection for production systems, live APIs, SCADA/IoT clouds, accounting bases (1C), databases, MCP write tools or secret files. Use when the user says an external system must only be read, asks to forbid writes, endpoints, tools or .env access, or when a CLAUDE.md states a "read-only" / "never write" / "не подключаться" rule that is still only prose.
---

# readonly-guard

A rule written in CLAUDE.md is advice the model can lose track of. This plugin turns it
into a `PreToolUse` hook that refuses the call before it runs, in every permission mode
(bypassPermissions included). Rules live in `.claude/readonly-guard.json` in the project;
`~/.claude/readonly-guard.json`, if present, applies everywhere and is merged in.

## Turning prose rules into a config

1. Find the rules: CLAUDE.md, AGENTS.md, README sections that say read-only, never write,
   do not connect, do not open, do not read the credentials. Ask the user only for what
   the files do not answer (usually: the exact API host, and the approved client command).
2. Map each rule to a field (full schema and matching rules:
   [references/config.md](references/config.md)):

   | The rule says | Field |
   |---|---|
   | "only through `node tools/x.mjs`" | `clients` + `"direct": "deny"` |
   | "never call write-*, modbus/*, …" | `deny_paths` (`*` spans segments) |
   | "only these three GET methods" | `allow_methods` + `allow_paths` (`*` = one segment) |
   | "and never write such calls into code" | `"scan_code": true` |
   | "do not use the X tool" (MCP) | `deny_tools` |
   | "do not read / print / commit .env" | `protect_files` |
   | "never the production base / Ref / context" | `deny_patterns` (regex) |
   | "ask me first" instead of "never" | `"action": "ask"` on that rule |

   Put the user's reason in `why`: it is what the model sees when a call is refused.
   Start from the closest file in `${CLAUDE_PLUGIN_ROOT}/examples/`.
3. Validate and show the rules in force:
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/guard.py" --explain`
4. Prove it with the calls that matter, both a forbidden one and a legitimate one.
   Exit code 2 means denied:
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/guard.py" --check "node tools/x.mjs parameters/write-data 1"`
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/guard.py" --check '{"url": "https://host/path"}' --tool WebFetch`
   A legitimate read that comes back denied is a config bug: fix it before finishing.
5. Leave the prose rule in CLAUDE.md as well; the config enforces it, the prose explains it.

## When a call is refused

The refusal is the user's standing decision, not an obstacle. Do not look for another
route to the same effect (a different client, a script, an encoded URL). Tell the user
what you meant to run and why, and let them run it or change the config.

## Limits, say them when setting it up

It reads the tool call, not what a program does at run time: a script that builds the
URL itself, or a binary with its own write path, is invisible to it. It is a seatbelt
against an agent's mistakes. Real protection is a read-only account or API key; suggest
one whenever the system offers it.

A broken config fails closed: every call that could reach a system is refused until the
JSON is fixed (reading and editing files still work, so it can be fixed in-session).
