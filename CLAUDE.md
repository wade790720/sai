# Sai

Writing rules for every comment, docstring, doc, report, commit, PR and UI
string: `.claude/skills/unslop/SKILL.md` (AGENTS.md rule 7). A hook in
`.claude/settings.json` runs `scripts/prose_check.py` on each file you edit
and reports the lines to fix. Before a push, run
`python scripts/prose_check.py --diff main`.

Executor work follows `AGENTS.md`.
