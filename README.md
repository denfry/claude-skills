# claude-skills

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A collection of skills for [Claude Code](https://claude.com/claude-code) and other
Claude agent surfaces.

## Skills

| Skill | What it does |
|---|---|
| [token-efficiency](skills/token-efficiency/SKILL.md) | Applies to every response, not one task type. Governs how Claude reasons, writes, uses tools, and manages its own context so output and context growth stay small without losing accuracy — trimming filler, redundant restatement, unnecessary verification loops, redundant re-reads, and bloated code. Ships an [always-on hook layer](skills/token-efficiency/hooks/README.md), [worked before/after examples](skills/token-efficiency/references/examples.md), and an [A/B measurement harness](skills/token-efficiency/evals/measure.py). |

## Installing a skill

Copy the skill's folder into your Claude Code skills directory:

```bash
git clone https://github.com/denfry/claude-skills.git
cp -r claude-skills/skills/token-efficiency ~/.claude/skills/token-efficiency
```

Claude Code picks up skills from `~/.claude/skills/` (user-level) or
`.claude/skills/` (project-level) automatically — no restart required.

### Always-on skills

Skills are model-invoked: only `name` and `description` sit in context, and the model
decides whether to load the body. For a skill that is supposed to govern *every*
response, that isn't enough — it fires early in a session and drifts out of effect.

`token-efficiency` solves this with hooks, which run in the harness rather than being
requests to the model:

```bash
python ~/.claude/skills/token-efficiency/hooks/install.py --dry-run
python ~/.claude/skills/token-efficiency/hooks/install.py
```

The install is additive and idempotent — existing hooks on the same events are kept.
See [hooks/README.md](skills/token-efficiency/hooks/README.md) for what each one does
and how to tune or remove them.

## Structure

```
skills/
└── <skill-name>/
    ├── SKILL.md          — required: YAML frontmatter (name, description) + instructions
    ├── CORE.md           — optional: the always-on subset, injected by a hook each turn
    ├── hooks/            — optional: harness-level enforcement + install.py
    ├── evals/            — optional: eval prompts and a measurement harness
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
