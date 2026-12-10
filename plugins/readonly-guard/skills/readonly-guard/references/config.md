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
  - paths are taken from URLs on the system's hosts, and from the arguments after a
    client (flags skipped);
  - `deny_paths` match a trailing run of segments, and `*` spans segments: the pattern
    `parameters/write-*` refuses `/v1/parameters/write-data/7`. Matching is deliberately
    wide, since a miss here is the costly direction;
  - `allow_paths` match a trailing run of segments too, but `*` stays inside one segment
    and only `**` spans several: `device/*` allows `device/7` but not
    `device/7/attributes/shared`. For a client, the first argument is checked;
  - `allow_methods` reads the method off curl (`-X`, `-d`, `--json`, `-T`, `-I`), wget,
    HTTPie/xh and `Invoke-RestMethod`/`Invoke-WebRequest`. WebFetch is always GET.
    Many vendor APIs read with POST: for those, use paths, not methods;
  - `scan_code` checks the new text of Edit/Write/MultiEdit/NotebookEdit for tokens that
    match `deny_paths`, except in files matching `scan_code_exclude`.
- A refusal from any rule wins over an `ask` from another.

## Where configs are read from

`$CLAUDE_PROJECT_DIR/.claude/readonly-guard.json`, then `~/.claude/readonly-guard.json`;
all rules from both apply. Unknown keys are an error, so a typo cannot silently disable
a rule.
