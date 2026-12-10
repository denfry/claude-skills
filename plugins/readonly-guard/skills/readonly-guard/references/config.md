# readonly-guard.json reference

```jsonc
{
  "version": 1,
  "systems": [{
    "name": "SCADA cloud",                 // required, shown in refusals
    "why": "a write can stop pumps",       // shown to the model when it is refused
    "hosts": ["api.vendor.example"],       // any mention in a tool call = this system
    "clients": ["node tools/x/x.mjs"],     // approved commands that talk to it
    "direct": "deny",                      // "deny": hosts only via clients (needs clients)
    "allow_methods": ["GET"],              // HTTP methods allowed on direct calls
    "allow_paths": ["v1/device/*"],        // if set, everything else is refused
    "deny_paths": ["parameters/write-*"],  // always refused
    "scan_code": true,                     // refuse writing code that calls deny_paths
    "action": "deny"                       // or "ask" to let the user approve each time
  }],
  "deny_tools": ["mcp__onec__onec_write", {"tool": "mcp__*__delete*", "why": "...", "action": "ask"}],
  "protect_files": [".env", "tools/*/.env", "*.pem"],
  "deny_patterns": [{"regex": "terraform\\s+apply", "why": "...", "tools": ["Bash"], "action": "deny"}],
  "scan_code_exclude": ["*.md", "*.txt", "*.rst", "readonly-guard.json"]
}
```

## What is checked, per tool call

- **deny_tools**: the tool name against each glob (`mcp__server__tool`, `Bash`, …).
- **protect_files**: the path of Read/Edit/Write/MultiEdit/NotebookEdit/Grep, and every
  argument of a Bash/PowerShell command. A glob without `/` matches the file name
  anywhere (`.env`); one with `/` is relative to the project (`tools/*/.env`) or absolute.
  `.env.example` does not match `.env`.
- **deny_patterns**: the regex (case-insensitive) against the Bash/PowerShell command, or
  against the JSON of any other tool's input. `tools` limits which tools it applies to.
- **systems**, for each one:
  - a call mentions the system if its text contains one of `hosts`; it goes through the
    system if a Bash/PowerShell command contains one of `clients`;
  - `direct: deny` refuses any mention that does not go through a client — curl, a
    browser MCP tool, WebFetch alike;
  - a shell command is checked segment by segment (`;`, `&&`, `||`, pipes, `$( )`,
    backticks): a client only vouches for its own segment, and only when the segment
    starts with it (leading `VAR=value` allowed);
  - paths are taken from every mention of the host, with or without a scheme, and from
    the arguments after a client (flags skipped). They are percent-decoded and `..`
    removed before matching;
  - `deny_paths` match a trailing run of segments, and `*` spans segments: the pattern
    `parameters/write-*` refuses `/v1/parameters/write-data/7`. Matching is deliberately
    wide, since a miss here is the costly direction;
  - `allow_paths` match a trailing run of segments too, but `*` stays inside one segment
    and only `**` spans several: `device/*` allows `device/7` but not
    `device/7/attributes/shared`. For a client, the first argument is checked;
  - `allow_methods` reads the method off curl (`-X`, `-d`, `--json`, `-T`, `-I`), wget,
    HTTPie/xh and `Invoke-RestMethod`/`Invoke-WebRequest`, including clustered short
    flags (`-sXPOST`). WebFetch is always GET. A shell command that reaches the host in
    a way whose method cannot be read off (a Python one-liner, a script) is refused.
    Many vendor APIs read with POST: for those, use paths, not methods;
  - `scan_code` checks the new text of Edit/Write/MultiEdit/NotebookEdit for tokens that
    match `deny_paths`, except in files matching `scan_code_exclude`.
- A refusal from any rule wins over an `ask` from another.

## The guard protects itself

Whatever the config says, these need the user's approval (`ask`): editing any
`readonly-guard.json`, the plugin's own files or its data directory, Claude Code
`settings.json`/`settings.local.json` (they can disable the plugin), and shell commands
that mention any of them. `guard.py --explain` and `--check` are exempt: they only read.

## Failure behaviour

- Broken config: reads keep working, editing the config asks, the usual secret files
  (`.env`, `.env.*`, `*.pem`, `*.key`, SSH keys) stay closed, everything else is refused
  until the JSON is fixed.
- No working Python: `guard.sh` tries `python3`, `python` and `py`, accepts an answer
  only from one that exits cleanly, and refuses the call if none does while a config is
  in force. There is no cached interpreter path to tamper with.
- Grep over a directory is refused when it would read a protected file the Grep's own
  `glob` does not exclude (the walk stops after 5000 entries and skips `.git`,
  `node_modules`, `target`, virtualenvs and build output).

## Where configs are read from

`$CLAUDE_PROJECT_DIR/.claude/readonly-guard.json`, then `~/.claude/readonly-guard.json`;
all rules from both apply. Unknown keys are an error, so a typo cannot silently disable
a rule.
