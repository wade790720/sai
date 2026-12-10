# Sai agent protocol

**Project root:** `C:\Users\Wade_TPE\Documents\Sai`

Read this file and `docs/source/BRIEF.md` (generated summary: version, phase, priorities, system status, where everything is). **Nothing else is required up front.** Detail behind each rule below: [`agent-reference.md`](docs/handbook/reference/developer/agent-reference.md).

## Reading budget

- **Never read `SPEC.yaml`, `CURRENT_STATE.json`, `DECISIONS.json` or `LOG.jsonl` whole.** The first three are indexes; their content is one file per part in `docs/source/spec/`, `state/`, `decisions/`. Read the part the task names:
  - `python scripts/ctx.py spec <key>`: one SPEC section (`ctx.py spec` lists them)
  - `python scripts/ctx.py state <key>`: one CURRENT_STATE part; `state systems.<name>` for one system
  - `python scripts/ctx.py adr <id>`: one decision
  - `python scripts/ctx.py log --task <id> --n 5` (or `devlog.py tail`): recent LOG entries
- Tier 0, always: this file and BRIEF. Tier 1, per ticket: the sections and parts it names. Tier 2, when needed: other ADRs, LOG, handbook pages.
- Code that needs a whole document loads it with `sai.docs_source` (`load_spec`, `load_state`, `load_decisions`).
- For major product capabilities, read [`docs/handbook/core-charter.md`](docs/handbook/core-charter.md) and `docs/handbook/usage-scenarios.md`.

## Truth

- **Two authorities, by layer** (ADR-094). **Core layer** = `docs/handbook/*.md`: product direction (why Sai exists, what it is, how it works, what must not be done). It changes rarely and only by the Owner. **SPEC** = the implementation contract for each capability. It changes with features and must serve the core layer. Product direction: the core layer wins. Implementation detail: SPEC wins. Core vs SPEC conflict: **STOP** and report `CORE CONFLICT`; the Owner decides.
- Records: CURRENT_STATE = what **is** built. LOG = what **happened** (append-only). DECISIONS = **why**. ROADMAP = capability map. OPEN_QUESTIONS: open, do not invent answers. `docs/handbook/reference/` and the `/?view=docs` portal only explain.
- A task may extend SPEC, never silently contradict it. On conflict: **STOP** and report `SPEC CONFLICT`. Never change SPEC because implementation is inconvenient.
- Architectural changes need **explicit Owner approval**, then: bump spec version → update SPEC → add ADR → append LOG → update CURRENT_STATE.
- Inspect the code before proposing replacement architecture. Never assume earlier work succeeded because a model said so: verify with files, tests, runtime or build output.

## Editing canonical docs

Read [`working-with-docs.md`](docs/handbook/reference/developer/working-with-docs.md) only when the ticket edits SPEC, CURRENT_STATE, an ADR or a handbook page; it names the file and the command. Always:

- LOG: only `python scripts/devlog.py add ...`. Never rewrite or move rows.
- Adding an ADR: first read every ADR in effect on its subject; record `checked_against` and `replaces`; two ADRs in effect never contradict (that page, 「新增 ADR 之前」).
- Retiring a SPEC part, a state part or an ADR: `python scripts/ctx.py retire ...`. It deletes the file and leaves one index line (ADR-100), no `archive/` copy.
- `ui/src/generated/docs.bundle.json` is generated and untracked; never edit or commit it.
- A new or renamed term starts in `docs/handbook/glossary.md` and its retired-terms list.

## Executor rules

1. **The ticket is the contract.** Scope, 不做, acceptance and protected paths come from the Notion ticket (see Ticket format). Do not widen scope; report what you did not do.
2. **One ticket, one branch** from `main`. No PR. Squash to one commit, rebase on `origin/main` (never `git merge`: it moves LOG rows), push the branch. When all its CI runs are green, `git push origin HEAD:main` and delete the branch. If `main` moved, rebase and wait for CI again. Never force-push `main`.
3. **Protected paths** (architect's; touch only when the ticket says so; edit only your ticket's ROADMAP node): `docs/source/ROADMAP.yaml`, `docs/handbook/**`, `ui/src/features/dev-docs/**`, `scripts/validate_docs.py`.
4. **No model calls in tests** (mock provider). **No writes to the real `data/`.** Never stop or restart the Owner runtime on 8787.
5. **Checks before a push: run only what the change touches.**
   - Python (`sai/`, `tests/`, `scripts/`, `config/`): `pytest -q -m quick`.
   - `ui/`: `npm test` and `npm run build` (in `ui`). Both regenerate the docs bundle first.
   - `docs/source/`, `docs/handbook/` or this file: `python scripts/ctx.py brief --write`, then `python scripts/validate_docs.py`.
   - Any change: `python scripts/prose_check.py --diff main`, then `.claude/skills/review-gates`.

   Do not run the full suite locally; CI runs it on the branch. In the report, say which run each number came from.
6. **Closing a ticket has two levels.**
   - **Wording only** (typo, comment, formatting, wording of a handbook page): the checks in rule 5 and a short report. No LOG entry and no CURRENT_STATE change.
   - **Everything else** needs one LOG entry, the matching CURRENT_STATE line, and a report (did, did not, deleted, needs a decision) that ends with the test guide of rule 8.
   - **Notion status follows the work.** Start: In Progress. Branch pushed: Review. On `main`: Done, append the report to the ticket; the architect runs `python docs/atlas/sync_progress.py`.
7. Writing follows `.claude/skills/unslop/SKILL.md`; core handbook pages carry no ADR or SPEC codes.
8. A ticket that changes what a person sees or does ends its report with `## 測試指引`: steps for the matching `docs/handbook/reference/tester/` page (click path, exact UI labels, expected result, what not to do). The architect edits that page; the executor does not. With no visible change, write `測試指引：無`.
9. **One ticket, one session**, to keep context small. Sessions can run at the same time; a ticket waits only for its `Depends On`. Each session works on its own branch (a worktree when sessions share a checkout). When the ticket is on `main`, end that session; do not take the next ticket there. Subagents for parts of the same ticket are fine.
10. **Replace means delete.** When a ticket replaces code, a config key, a flag or a UI path, the same commit deletes the old one and its tests. A retired canonical doc is deleted too; its index keeps one line (see above).

## Ticket format

Any model that opens a Notion ticket uses this body, with these seven sections in this order. Do not add other sections.

```
Repository: <專案名稱或工作目錄路徑>
Task / Goal: <具體描述要變更或調查的系統行為>

Expected Result / Done Condition:
- <可被明確驗證、非黑即白的成功狀態（Pass/Fail）>

Evidence Required:
- <要求 AI 交付的真實執行產物、Log 日誌或驗證數據>

Clues & Context:
- <目前已知受影響的檔案、相關 Ticket ID 或錯誤訊息>

Constraints:
- <例如：必須先重現 Bug (Repro first) / 不能更改既有公開 API 簽章 / 零行為改變等>

Testing Guide:
Step1
Step2..
```

- Acceptance goes in Expected Result / Done Condition.
- 不做 and protected paths go in Constraints.
- Depends On, related ticket IDs and the scenario (S01–S08, or 基礎能力) go in Clues & Context.
- Testing Guide: the click path a person follows to check the result. With no visible change, write 「無」.
- Name branches and commits by the Notion ID (SAI-n). Fill Type, Layer, Feature, Atlas Card.

## Hard rules

- **PERSONAL DATA MUST NEVER BECOME KERNEL LOGIC.** Kernel = reusable contracts; Workspace = one tenant's data boundary (`workspace_id`). Every Knowledge bundle declares `scope {kind, id}`. Ingestion starts in STAGING. Direction: cloud data, desktop/web clients. No cloud, multi-tenant or Knowledge Pack runtime exists.
- Tests are sandboxed by `tests/conftest.py` (temp `SAI_ROOT`, no keys, no network). Do not work around it. Real-provider tests need `@pytest.mark.real_provider` and `SAI_TEST_REAL_PROVIDERS=1`; a real-model run uses Qwen first (agent-reference). UI smokes use `SAI_AUTOSTART=isolated`, a scratch `SAI_ROOT` and a port that is not 8787.
- Model keys come only from env, `.env` or `.env.local`; never YAML, LOG, UI or Knowledge.
- A new stored format carries a version field; changing one ships a test that today's rows still load. Never rewrite append-only rows (`docs/handbook/reference/developer/data-safety.md`).
- Label mocks **MOCK**. Log failures; never hide them. Prefer exists-unverified over a false SUCCESS.
- Code comments say why, not which ticket. History lives in LOG. Do not mass-rewrite old comments.
- UI: build only from the shared controls in `ui/src/components` and follow [`DESIGN.md`](DESIGN.md). A new native control fails `nativeControls.lint.test.ts`.

## Enforced rules

Each rule an agent broke more than once, and what stops the next one. A rule with nothing in the last column is a judgment call.

| Rule | Past mistake | Enforced by |
| --- | --- | --- |
| Stop only PIDs you started; never kill processes by name | 2026-10-24 `taskkill /F /IM python.exe` killed the Owner's runtime on :8787 | `scripts/agent_guard.py` (PreToolUse hook), `tests/test_agent_guard.py` |
| Run `git push` alone, after reading the result of the step before it | 2026-10-31 push chained after a failing test run; 2026-11-08 push chained after a failed rebase force-pushed main's commit onto PR #110 | `scripts/agent_guard.py` |
| Unhook junctions before `git worktree remove` | 2026-10-25 removal followed the `ui/node_modules` junction and deleted the Owner's packages | `scripts/agent_guard.py` (blocks while a junction or link remains) |
| Before removing a worktree, check no process runs from it | 2026-10-31 a worktree was removed under a running vite on :5173 | not enforced |
| Writing rules (rule 7) | | `scripts/prose_check.py` (PostToolUse hook, CI) |
| UI uses shared controls only | | `nativeControls.lint.test.ts` |

## Completion sequence

```
IMPLEMENT → VERIFY (rule 5) → CLOSE (rule 6) → REPORT
```

Never `IMPLEMENT → CLAIM SUCCESS`.
