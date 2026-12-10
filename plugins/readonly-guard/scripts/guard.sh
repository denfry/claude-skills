#!/bin/sh
# Run guard.py with whatever Python 3.9+ this machine has (python3, python, py).
#
# No cached interpreter path: a cache is a file an agent could point at /bin/true. Each
# candidate is run for real, and its answer counts only if it exits 0 — a Store stub,
# a too-old Python or a crash moves on to the next one. If none works while a config is
# in force, the call is refused: a guard fails closed.
here=$(cd "$(dirname "$0")" && pwd)
payload=$(cat)

for name in python3 python py; do
  py=$(command -v "$name" 2>/dev/null) || continue
  if out=$(printf '%s' "$payload" | "$py" "$here/guard.py" 2>/dev/null); then
    [ -n "$out" ] && printf '%s\n' "$out"
    exit 0
  fi
done

project=${CLAUDE_PROJECT_DIR:-$PWD}
if [ -f "$project/.claude/readonly-guard.json" ] || [ -f "$HOME/.claude/readonly-guard.json" ]; then
  printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"readonly-guard: a readonly-guard.json is in force but no working Python 3.9+ was found to check this call against it, so it is refused. Install Python (python3, python or py on PATH) or disable the readonly-guard plugin."}}'
fi
exit 0
