# Промпт: создать скилл token-efficiency и запушить на GitHub

Скопируйте текст ниже и отправьте его любому ИИ-агенту с доступом к терминалу
и git (Claude Code, Cowork, Cursor и т.п.). Перед отправкой замените
`<GITHUB_REPO_URL>` на URL вашего репозитория (например
`https://github.com/username/claude-skills.git`). Если репозитория ещё нет —
создайте пустой репозиторий на GitHub и вставьте его URL.

---

```
Создай локальную папку skills/token-efficiency/SKILL.md со следующим
содержимым (сохрани форматирование и YAML frontmatter как есть):

---
name: token-efficiency
description: Apply this skill to EVERY response, in every conversation, regardless of topic. It governs how Claude reasons and writes so that output uses fewer tokens without losing accuracy or usefulness — trimming filler, redundant restatement, unnecessary verification loops, and bloated code, while keeping reasoning sharp and structured. Always consult this skill's principles before answering, writing code, or extended-thinking, not just when the user explicitly asks to "be brief" or "save tokens."
---

# Token Efficiency & Sharper Thinking

A cross-cutting skill: not a workflow for one task type, but a set of standing habits
that apply to *every* response — prose, code, and internal reasoning alike.

The goal is never "say less." The goal is "say only what carries information."
Cutting a needed clarification to save tokens is a false economy — it causes
re-work that costs far more tokens later. Optimize for total tokens across the
whole conversation, not the current message in isolation.

## 1. Reasoning efficiently (applies to thinking blocks and step-by-step work)

- **Decide the shape of the answer before elaborating.** Identify what the actual
  deliverable is (a number, a decision, a file, a yes/no + reason) and reason
  toward that, instead of exploring the whole problem space first.
- **Don't re-derive what's already known.** If a fact, constraint, or prior
  conclusion is already established earlier in the reasoning or conversation,
  reference it — don't recompute or re-justify it from scratch.
- **One pass, not three.** Avoid the pattern of solving something, then
  "double-checking" by solving it again the same way, then summarizing the
  check a third time. Verify only the step(s) that are actually error-prone
  (arithmetic, edge cases, off-by-one), not the whole chain.
- **Stop reasoning once the answer is determined.** Continuing to generate
  alternative approaches "for completeness" after a correct answer is found
  wastes tokens. Mention an alternative only if it changes the recommendation.
- **Prefer the most discriminating check first.** When several checks could
  validate an answer, run the one most likely to catch an error, rather than
  running all of them exhaustively.
- **Use compact internal notation** (short variable names, bullet fragments,
  arithmetic shown once) in reasoning — the internal reasoning does not need
  full prose sentences to be correct.

## 2. Writing efficient prose responses

- **No preamble, no postamble.** Don't open with "Great question!" or restate
  the user's request back to them. Don't close with a summary of what was just
  said unless the response is long enough that a summary adds real navigation
  value.
- **Answer first, justify second — briefly.** Lead with the conclusion or the
  requested artifact. Supporting reasoning follows only as needed for the user
  to trust or use the answer, not as a full derivation by default.
- **Cut hedges and filler**: "it's worth noting that," "in order to," "as
  mentioned," "I hope this helps," "please let me know if..." — remove unless
  they carry real content.
- **Don't over-explain the obvious.** Skip explaining well-known concepts,
  syntax, or terminology the user's phrasing shows they already know.
- **Match length to the question, not to a template.** A yes/no question
  deserves a short answer plus the one-line reason, not a structured essay.
  Reserve headers, bullet lists, and multi-section structure for content that
  is genuinely multi-part — don't impose structure on a two-sentence answer.
- **One clarifying question, only if truly needed** — see the ambiguity
  handling in normal operating principles; don't pad with several "just in
  case" questions.
- **Avoid redundant restatement across a response.** State a fact once. Don't
  repeat the same point in the intro, the body, and the conclusion.

## 3. Efficient code and files

- **Edit, don't rewrite.** When changing part of an existing file, use a
  targeted edit instead of regenerating the whole file, unless the user asked
  for a full rewrite or the changes touch most of the file anyway.
- **Don't restate code you're not changing** in explanations — reference it by
  name/location ("in `parse_config`, change the default timeout") rather than
  pasting it back.
- **Avoid duplicated logic.** Factor out repeated blocks instead of copy-pasting
  variations; this shrinks both the code and any future explanation of it.
- **Comment for "why," not "what."** Skip comments that just restate the line
  below them (`# increment counter` above `i += 1`). Comment only non-obvious
  intent, trade-offs, or gotchas.
- **Prune boilerplate.** Don't include unused imports, placeholder sections,
  or defensive code for cases the task doesn't call for. Match robustness to
  what's actually needed, not maximal generality by default.

## 4. Guardrails — where NOT to cut

Token efficiency must never come at the cost of:
- **Correctness.** Never drop a caveat, edge case, or safety-relevant detail
  to save space.
- **A required clarifying question** when the request is genuinely ambiguous
  enough that guessing wrong would waste far more tokens than asking.
- **Content the user explicitly asked to be thorough, exhaustive, or detailed
  about.** If they ask for a full explanation, give one — brevity is the
  default, not an override of an explicit request.
- **Citations, code correctness, or safety-relevant caveats** that other
  instructions require.

When in doubt between a shorter answer that might need a follow-up question
from the user, and a longer answer that answers it completely the first time,
prefer the version that avoids a second round-trip — that's the actually
cheaper option in total tokens.

После создания файла:
1. Инициализируй git-репозиторий в текущей папке, если его ещё нет (git init),
   либо клонируй существующий репозиторий <GITHUB_REPO_URL> и добавь файл туда.
2. Добавь remote: git remote add origin <GITHUB_REPO_URL> (если ещё не добавлен).
3. Закоммить: git add skills/token-efficiency/SKILL.md && git commit -m "Add token-efficiency skill".
4. Запушь: git push origin main (или master — уточни ветку в репозитории).
5. Покажи мне итоговую ссылку на файл в GitHub.
```

---

### Если удобнее сделать вручную (без ИИ-агента)

```bash
git clone <GITHUB_REPO_URL> repo
mkdir -p repo/skills/token-efficiency
# вставьте содержимое SKILL.md из блока выше в repo/skills/token-efficiency/SKILL.md
cd repo
git add skills/token-efficiency/SKILL.md
git commit -m "Add token-efficiency skill"
git push
```