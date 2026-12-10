#!/bin/sh
# Launch guard.py with whatever Python 3.9+ this machine has (python3, python, py).
# Unlike a convenience hook, a guard must fail closed: if a readonly-guard.json is in
# force and no Python can be found, every tool call is refused with the reason, rather
# than waved through unchecked.
here=$(cd "$(dirname "$0")" && pwd)
cache_dir=${CLAUDE_PLUGIN_DATA:-$HOME/.claude/state/readonly-guard}
cache=$cache_dir/python-path

if [ -r "$cache" ]; then
  py=$(cat "$cache")
  if [ -n "$py" ] && [ -x "$py" ]; then
    exec "$py" "$here/guard.py"
  fi
fi

for name in python3 python py; do
  py=$(command -v "$name" 2>/dev/null) || continue
  if "$py" -c 'import sys; sys.exit(sys.version_info < (3, 9))' </dev/null >/dev/null 2>&1; then
    mkdir -p "$cache_dir" 2>/dev/null && printf '%s' "$py" >"$cache" 2>/dev/null
    exec "$py" "$here/guard.py"
  fi
done

cat >/dev/null
project=${CLAUDE_PROJECT_DIR:-$PWD}
if [ -f "$project/.claude/readonly-guard.json" ] || [ -f "$HOME/.claude/readonly-guard.json" ]; then
  printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"readonly-guard: a readonly-guard.json is in force but no Python 3.9+ was found to check this call against it, so it is refused. Install Python (python3, python or py on PATH) or disable the readonly-guard plugin."}}'
fi
exit 0
