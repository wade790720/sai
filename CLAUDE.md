# Sai

Writing rules for every comment, docstring, doc, report, commit, PR and UI
string: `.claude/skills/unslop/SKILL.md` (AGENTS.md rule 7). A hook in
`.claude/settings.json` runs `scripts/prose_check.py` on each file you edit
and reports the lines to fix. Before a push, run
`python scripts/prose_check.py --diff main`.

Executor work follows `AGENTS.md`.

## Enforced rules

`scripts/agent_guard.py` runs before every Bash and PowerShell call (`.claude/settings.json`).

Each rule an agent broke more than once, and what stops the next one. A rule with nothing in the last column is a judgment call.

| Rule | Past mistake | Enforced by |
| --- | --- | --- |
| Stop only PIDs you started; never kill processes by name | 2026-10-24 `taskkill /F /IM python.exe` killed the Owner's runtime on :8787 | `scripts/agent_guard.py` (PreToolUse hook), `tests/test_agent_guard.py` |
| Run `git push` alone, after reading the result of the step before it | 2026-10-31 push chained after a failing test run; 2026-11-08 push chained after a failed rebase force-pushed main's commit onto PR #110 | `scripts/agent_guard.py` |
| Unhook junctions before `git worktree remove` | 2026-10-25 removal followed the `ui/node_modules` junction and deleted the Owner's packages | `scripts/agent_guard.py` (blocks while a junction or link remains) |
| Before removing a worktree, check no process runs from it | 2026-10-31 a worktree was removed under a running vite on :5173 | not enforced |
| Every commit pushed to main names its ticket (SAI-n) | 2026-12-20 the library redesign (7bf3dd3b) landed with no ticket, branch or ROADMAP entry | `scripts/agent_guard.py` |
| Writing rules (rule 7) | | `scripts/prose_check.py` (PostToolUse hook, CI) |
| UI uses shared controls only | | `nativeControls.lint.test.ts` |
