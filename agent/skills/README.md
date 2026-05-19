# Agent Built-in Skills

This directory contains the small built-in skill set shipped with the agent runtime.
The bundle is intentionally minimal so the runtime stays lightweight.

## Included Skills

- `skill-creator` - Guidance for creating or updating skills.

## Loading Skills

List bundled skills in the Textual TUI:

```powershell
uv run sprite
# then enter /skills
```

Show the load command and metadata for one skill in the Textual TUI:

```powershell
uv run sprite
# then enter /skill skill-creator
```

Inside an agent run, load a skill's full guidance with:

```text
get_skill(skill_name="skill-creator")
```

For natural-language tasks, it is also enough to ask the agent to load the
skill before working:

```text
Please load the skill-creator skill, then help me design a new skill.
```

## Adding Custom Skills

A skill is a directory containing a `SKILL.md` file with YAML frontmatter:

```markdown
---
name: my-skill
description: This skill should be used when ...
---

# My Skill

Instructions for the agent.
```

Place custom skills in a separate directory and point `tools.skills_dir` in
`config.yaml` to that directory when you do not want them bundled with the
package.
