---
name: stats
description: Show token usage, cache hit rate and flagged waste measured by the token-efficiency hooks.
argument-hint: "[days, default 7; 0 for all]"
disable-model-invocation: true
---

!`sh "${CLAUDE_PLUGIN_ROOT}/skills/token-efficiency/hooks/run.sh" stats.py $ARGUMENTS`

Show the report above to the user verbatim in a code block. Add at most one sentence
of interpretation, and only if a line in it points at something actionable.
