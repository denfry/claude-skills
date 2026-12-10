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

## What is checked on each tool call

- `deny_tools`: the tool name against each glob (`mcp__server__tool`, `Bash` and so on).
- `protect_files`: the path given to Read, Edit, Write, MultiEdit, NotebookEdit and
  Grep, and every argument of a Bash or PowerShell command, with quotes removed and
  wildcards expanded. A glob without `/` matches the file name anywhere (`.env`). A glob
  with `/` is relative to the project (`tools/*/.env`) or absolute. `.env.example` does
  not match `.env`.
- `deny_patterns`: the regex, case-insensitive, against the shell command or against
  the JSON of any other tool's input. `tools` limits which tools it applies to.
- `systems`, each of them:
  - A call mentions the system when its text contains one of `hosts`. It goes through
    the system's client when a shell command segment starts with one of `clients`.
    Leading `VAR=value` assignments and `env` are allowed before the client.
  - `direct: deny` refuses any mention that does not go through a client, whether it is
    curl, a browser MCP tool or WebFetch.
  - A shell command is split into segments on `;`, `&`, `&&`, `||`, pipes, newlines,
    `$( )`, backticks, parentheses and `{ }` groups. The split is done twice, once
    respecting quotes and once ignoring them, and a refusal from either reading wins. A
    client vouches only for its own segment.
  - Paths come from every mention of a host, with or without a scheme, and from the
    arguments after a client (flags skipped). They are percent-decoded, and `.` and
    `..` segments are resolved before matching.
  - `deny_paths` match a trailing run of segments, and `*` spans segments, so
    `parameters/write-*` refuses `/v1/parameters/write-data/7`. A wide match is the
    safe direction to err in.
  - `allow_paths` also match a trailing run of segments, but `*` stays inside one
    segment and only `**` spans several: `device/*` allows `device/7` and refuses
    `device/7/attributes/shared`. For a client, its first argument is checked.
  - `allow_methods` reads the method from curl (`-X`, `-d`, `--json`, `-T`, `-I`,
    clustered flags like `-sXPOST`), wget, HTTPie and xh, and `Invoke-RestMethod` or
    `Invoke-WebRequest`. WebFetch is always GET. The method counts as unknown, and the
    call is refused, when the command is not one of those tools (a Python one-liner, a
    script), when curl reads options from a file (`-K`, `--config`), or when the same
    command changes the environment (`export`, `set`, `source`, `$env:`, `HOME`,
    `CURL_HOME` and similar). Many vendor APIs read with POST; for those, restrict
    paths instead of methods.
  - `scan_code` checks the new text written by Edit, Write, MultiEdit and NotebookEdit
    for anything that matches `deny_paths`, except in files matching
    `scan_code_exclude`.
- A refusal from any rule wins over an `ask` from another.

## The guard protects itself

Whatever the config says, these need the user's approval: editing any
`readonly-guard.json`, the plugin's own files or its data directory, and Claude Code's
`settings.json` or `settings.local.json`, which can disable the plugin. Shell commands
that mention any of them also ask, and write targets are compared both as given and
after resolving symlinks. One exception: `python <guard.py> --explain` or `--check`,
run with a bare interpreter name and no shell operators, only reads, so it runs
without asking.

## Failure behaviour

- With a broken config, Read, Grep, Glob and LS keep working, except on the usual
  secret files (`.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa`, `id_ed25519`). Editing the
  config asks. Everything else is refused until the JSON parses.
- `guard.sh` tries `python3`, `python` and `py` and accepts an answer only from one that
  exits cleanly. If none does while a config exists, every call is refused. No
  interpreter path is cached, so there is nothing to tamper with.
- A Grep over a directory is refused when it would read a protected file that its own
  `glob` does not exclude. The check walks up to 20,000 files and skips only `.git`.
  A search too wide to check, or a wildcard that expands to more than 500 files, asks
  instead of passing silently. A brace glob such as `*.{js,env}` is not trusted as a
  filter.

## Where configs are read from

`$CLAUDE_PROJECT_DIR/.claude/readonly-guard.json` first, then
`~/.claude/readonly-guard.json`. Rules from both apply. An unknown key is an error, so
a typo cannot quietly switch a rule off.
