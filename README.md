# claude-skills

A collection of skills for [Claude Code](https://claude.com/claude-code) and other
Claude agent surfaces.

## Skills

### [token-efficiency](skills/token-efficiency/SKILL.md)

A cross-cutting skill that applies to every response, not one task type. It governs
how Claude reasons and writes so output uses fewer tokens without losing accuracy —
trimming filler, redundant restatement, unnecessary verification loops, and bloated
code, while keeping reasoning sharp and structured.

## Installing a skill

Copy the skill's folder into your Claude Code skills directory, e.g.:

```bash
git clone https://github.com/denfry/claude-skills.git
cp -r claude-skills/skills/token-efficiency ~/.claude/skills/token-efficiency
```

Claude Code picks up skills from `~/.claude/skills/` (user-level) or
`.claude/skills/` (project-level) automatically — no restart required.

## Structure

Each skill lives in its own directory under `skills/` and contains a `SKILL.md`
with YAML frontmatter (`name`, `description`) followed by the skill's instructions.
See [Anthropic's skill authoring guide](https://docs.claude.com/en/docs/claude-code/skills)
for the full format.
