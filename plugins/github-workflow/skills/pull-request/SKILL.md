---
name: pull-request
description: Use when asked to open, describe, update or prepare a GitHub pull request - branch, commits, a description reviewers can act on, linked issues, draft vs ready, checks green before asking for review. Uses the gh CLI.
---

# Pull requests

Push and open the PR only when the user asked for it. Until then, prepare the branch
and the description and show them.

1. Work on a branch, never on main. Match the repository's commit style
   (`git log --oneline -15`): one logical change per commit, a subject under 72
   characters, a body that says why. Leave AI attribution out of commits and PR text;
   the plugin's hook refuses it anyway.

2. Before opening, run the tests, linters and build the project uses, and rebase on the
   base branch if it moved (`git fetch && git rebase origin/main`). Read
   `git diff origin/main...HEAD` once the way a reviewer would, looking for debug
   leftovers, unrelated changes and secrets.

3. Keep the description short and specific:

   ```markdown
   <what changes and why, in two or three sentences, problem first>

   Fixes #123

   ## How it was tested
   <commands run and what they showed; what was checked by hand>

   ## Risk
   <what could break, who is affected, how to roll back; "low: docs only" is fine>
   ```

   Add screenshots for UI changes and a migration note for data or config changes. Skip
   the file-by-file list, since the diff shows it, and skip closing summaries.

4. Check the text with `python "${CLAUDE_PLUGIN_ROOT}/scripts/ghflow.py" lint pr.md --kind pr`,
   then open it with `gh pr create --base main --title "..." --body-file pr.md [--draft]`.
   Open a draft while CI runs or the work is unfinished, and run `gh pr ready` when it
   is done. Request reviewers only when the user named them or the repo has CODEOWNERS.

5. After opening, `ghflow.py status` shows checks, reviews and unresolved threads. When
   a check fails, `ghflow.py failed` prints the tail of the failing jobs' logs. Fix the
   cause and push again. Never disable or skip a check to turn it green, and never merge
   unless the user asked.
