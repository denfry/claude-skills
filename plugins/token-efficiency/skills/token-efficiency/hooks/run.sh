#!/bin/sh
# Run one token-efficiency hook with whatever Python 3 this machine has:
# python3 on macOS/Linux, python or the py launcher on Windows. Each candidate is
# actually executed, which rejects the Microsoft Store "python3" stub. The pick is
# cached, so a hook normally costs a single interpreter start.
here=$(cd "$(dirname "$0")" && pwd)
script=$1
shift
cache_dir=${CLAUDE_PLUGIN_DATA:-$HOME/.claude/state/token-efficiency}
cache=$cache_dir/python-path

if [ -r "$cache" ]; then
  py=$(cat "$cache")
  if [ -n "$py" ] && [ -x "$py" ]; then
    exec "$py" "$here/$script" "$@"
  fi
fi

for name in python3 python py; do
  py=$(command -v "$name" 2>/dev/null) || continue
  if "$py" -c 'import sys; sys.exit(sys.version_info < (3, 9))' </dev/null >/dev/null 2>&1; then
    mkdir -p "$cache_dir" 2>/dev/null && printf '%s' "$py" >"$cache" 2>/dev/null
    exec "$py" "$here/$script" "$@"
  fi
done

# No usable Python. A hook must never break the session: drain stdin, stay silent.
cat >/dev/null
exit 0
