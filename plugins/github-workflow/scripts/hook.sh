#!/bin/sh
# PreToolUse launcher: first working Python 3 runs ghflow.py hook. No Python, no check:
# this hook guards wording, not security, so it fails open.
here=$(cd "$(dirname "$0")" && pwd)
payload=$(cat)
for py in python3 python py; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    printf '%s' "$payload" | "$py" "$here/ghflow.py" hook
    exit 0
  fi
done
exit 0
