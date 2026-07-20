# claude-skills

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A collection of skills for [Claude Code](https://claude.com/claude-code) and other
Claude agent surfaces.

## Skills

| Skill | What it does |
|---|---|
| [token-efficiency](skills/token-efficiency/SKILL.md) | Applies to every response, not one task type. Governs how Claude reasons and writes so output uses fewer tokens without losing accuracy — trimming filler, redundant restatement, unnecessary verification loops, and bloated code, while keeping reasoning sharp and structured. Includes [worked before/after examples](skills/token-efficiency/references/examples.md). |

## Installing a skill

Copy the skill's folder into your Claude Code skills directory:

```bash
git clone https://github.com/denfry/claude-skills.git
cp -r claude-skills/skills/token-efficiency ~/.claude/skills/token-efficiency
```

Claude Code picks up skills from `~/.claude/skills/` (user-level) or
`.claude/skills/` (project-level) automatically — no restart required.

## Structure

```
skills/
└── <skill-name>/
    ├── SKILL.md          — required: YAML frontmatter (name, description) + instructions
    └── references/       — optional: supporting docs loaded on demand, not on every trigger
```

`SKILL.md` frontmatter is what Claude uses to decide *when* to consult a skill, so the
`description` field is written to trigger reliably rather than just to summarize the
skill. The body stays under ~500 lines; anything longer (worked examples, per-domain
references) lives under `references/` and is linked from the body instead of inlined.

See [Anthropic's skill authoring guide](https://docs.claude.com/en/docs/claude-code/skills)
for the full format.

## Contributing

New skills or improvements to existing ones are welcome via PR. Keep the same
structure: a lean `SKILL.md` with a pushy, specific `description`, and any bulky
reference material split out under `references/`.

## License

[MIT](LICENSE)
