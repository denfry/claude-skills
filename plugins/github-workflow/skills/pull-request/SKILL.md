---
name: pull-request
description: Use when asked to open, describe, update or prepare a GitHub pull request - branch, commits, a description reviewers can act on, linked issues, draft vs ready, checks green before asking for review. Uses the gh CLI.
---

# Pull requests

Push and open the PR only when the user asked for it. Until then, prepare the branch
and the description and show them.

1. **Branch and commits.** Work on a branch, never on main. Commits follow the
   repository's style (check `git log --oneline -15`). Each commit should be one
   logical change with a subject under 72 characters and a body that says why. No AI
   attribution in commits or PR text. The plugin's hook blocks it.

2. **Before opening:** run the tests, the linters and the build the project uses, and
   rebase on the base branch if it moved (`git fetch && git rebase origin/main`). Then
   read `git diff origin/main...HEAD` once as a reviewer would, looking for debug
   leftovers, unrelated changes and secrets.

3. **Description**, short and specific:

   ```markdown
   <what changes and why, in two or three sentences; the problem first>

   Fixes #123

   ## How it was tested
   <commands run and what they showed; what was checked by hand>

   ## Risk
   <what could break, who is affected, how to roll back; "low: docs only" is fine>
   ```

   Add screenshots for UI changes and a migration note for data or config changes.
   Leave out a file-by-file list (the diff shows it) and closing summaries.

4. **Check the text, then open:**
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/ghflow.py" lint pr.md --kind pr`, then
   `gh pr create --base main --title "..." --body-file pr.md [--draft]`. Open a draft
   while CI is still running or the work is incomplete, and use `gh pr ready` when it
   is done. Request reviewers only if the user named them or the repo has CODEOWNERS.

5. **After opening:** `ghflow.py status` shows checks, reviews and unresolved threads.
   When a check fails, `ghflow.py failed` prints the failing jobs' log tails. Fix the
   cause and push again. Never disable or skip a check to make it pass. Never merge
   unless the user asked.
