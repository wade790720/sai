# Sai Agent Protocol

**Project root:** `C:\Users\Wade_TPE\Documents\Sai`

Read this file and `docs/source/BRIEF.md` (generated summary: version, phase, priorities, system status, where everything is). **Nothing else is required up front.** Detail behind each rule below: [`docs/handbook/04-developer/agent-reference.md`](docs/handbook/04-developer/agent-reference.md).

## Reading budget (DOCS-CONTEXT-BUDGET-001)

- **Never read `SPEC.yaml`, `CURRENT_STATE.json`, `DECISIONS.json` or `LOG.jsonl` whole.** The first three are indexes; their content is one file per part in `docs/source/spec/`, `state/`, `decisions/`. Read the part the task names:
  - `python scripts/ctx.py spec <key>`: one SPEC section (`ctx.py spec` lists them)
  - `python scripts/ctx.py state <key>`: one CURRENT_STATE part; `state systems.<name>` for one system
  - `python scripts/ctx.py adr <id>`: one decision
  - `python scripts/ctx.py log --task <id> --n 5` (or `devlog.py tail`): recent LOG entries
- Tier 0, always: this file and BRIEF. Tier 1, per ticket: the sections and parts it names. Tier 2, when needed: other ADRs, LOG, handbook pages.
- Code that needs a whole document loads it with `sai.docs_source` (`load_spec`, `load_state`, `load_decisions`).
- Before proposing a major product capability, read [`docs/handbook/01-vision/core-charter.md`](docs/handbook/01-vision/core-charter.md) (not for bug fixes or refactors with unchanged contracts).

## Truth

- **Two authorities, by layer** (ADR-094). **Core layer** = `docs/handbook/00-start-here/`, `01-vision/`, `02-how-sai-works/`: product direction (why Sai exists, what it is, how it works, what must not be done). It changes rarely and only by the Owner. **SPEC** = the implementation contract for each capability. It changes with features and must serve the core layer. Product direction: the core layer wins. Implementation detail: SPEC wins. Core vs SPEC conflict: **STOP** and report `CORE CONFLICT`; the Owner decides.
- Records: CURRENT_STATE = what **is** built. LOG = what **happened** (append-only). DECISIONS = **why**. ROADMAP = capability map. OPEN_QUESTIONS: open, do not invent answers. Other handbook pages and the `/?view=docs` portal only explain.
- A task may extend SPEC, never silently contradict it. On conflict: **STOP** and report `SPEC CONFLICT`. Never change SPEC because implementation is inconvenient.
- Architectural changes need **explicit Owner approval**, then: bump spec version → update SPEC → add ADR → append LOG → update CURRENT_STATE.
- Inspect the code before proposing replacement architecture. Never assume earlier work succeeded because a model said so: verify with files, tests, runtime or build output.

## Editing canonical docs

- SPEC: edit the section file in `docs/source/spec/`. A new section is a new file plus a line in `SPEC.yaml` `sections` (list order = SPEC order). A version bump changes `spec/system.yaml` `system.version` and `SPEC.yaml` `system_version`.
- CURRENT_STATE: edit the part file in `docs/source/state/`; small values sit inline in `CURRENT_STATE.json`. A new system is `state/systems/<name>.json` plus its name in `systems.order`.
- ADR: add `docs/source/decisions/ADR-NNN.json`, then `python scripts/ctx.py reindex`.
- Retiring something: `python scripts/ctx.py archive spec|state|adr ...` moves it to `archive/`; never delete (ADR-095).
- LOG: only `python scripts/devlog.py add ...`. Never rewrite or move rows (`verify_log_corrections.py` checks them by row number). `LOG.jsonl` and `executions.jsonl` merge with `merge=union` (`.gitattributes`): appended rows do not conflict, and `git rebase main` keeps the rows of `main` first. `git merge main` puts your rows above them, which moves rows.
- Then `python scripts/ctx.py brief --write` and `python scripts/validate_docs.py` (it also enforces the reading budget). `ui/src/generated/docs.bundle.json` is generated: never edit it.

## Executor rules (2026-10-26)

1. **The ticket is the contract**: scope, 不做, acceptance and protected paths come from the Notion ticket. Do not widen scope; report what you did not do.
2. **One ticket, one branch** from `main`. Never commit to `main`; the Owner merges. PRs merge by **squash only**, so `main` stays linear. Never merge a branch into `main` locally. To bring a branch up to date, use `git rebase main`, never `git merge main`.
3. **Protected paths** (architect's; touch only when the ticket says so): `docs/source/ROADMAP.yaml`, `docs/handbook/00-start-here/**`, `docs/handbook/01-vision/**`, `docs/handbook/02-how-sai-works/**`, `docs/handbook/05-tester/**`, `docs/handbook/03-architecture/architecture.md`, `ui/src/features/dev-docs/**`, `scripts/validate_docs.py`.
4. **No model calls in tests** (mock provider). **No writes to the real `data/`.** Never stop or restart the Owner runtime on 8787.
5. **Closing a ticket**: paste four checks in the report: `python scripts/validate_docs.py`, pytest, `npx vitest run --dir src` and `npx vite build` (in `ui`). Add one LOG entry, the matching CURRENT_STATE line, and a report (did, did not, needs a decision). Developer pytest: `pytest -q -m quick`. Full suite (`pytest -q -n 4 --dist loadgroup`): CI (`.github/workflows/ci.yml`) runs it with validate_docs, vitest, lint and build on every PR; a PR merges only green. The verifier and the architect read that run. Say which run each number came from.
6. Docs rules: `docs/handbook/04-developer/working-with-docs.md`. Use Taiwan punctuation in zh-TW prose, and no ADR or SPEC codes in 00/01 pages.
7. A ticket that changes what a person sees or does ends its report with `## 測試指引`: steps for the matching `docs/handbook/05-tester/` page (click path, exact UI labels, expected result, what not to do). The architect edits that page; the executor does not. With no visible change, write `測試指引：無`.
8. **One ticket, one session.** The aim is to keep each session's context small. Start each ticket in its own session: a new one, or one started from the current session. Sessions can run at the same time: a ticket does not wait for another ticket's PR, unless its `Depends On` names that ticket. Each session works on its own branch (a worktree when sessions share a checkout). When the ticket's PR merges, end that session; do not take the next ticket there. The next session reads this file and BRIEF for state. Subagents for parts of the same ticket are fine.
9. **Replace means delete.** When a ticket replaces code, a config key, a flag or a UI path, the same PR deletes the old one and its tests. Do not leave it "for later". Canonical docs (SPEC parts, state parts, ADRs) are archived with `ctx.py archive`, not deleted (ADR-095). List what you deleted in the report.
10. **Dead-code scan per milestone.** When a milestone closes, run `vulture sai --min-confidence 80` (Python) and `npx knip` (in `ui`). Check each hit by hand before deleting: dynamic imports, routes and test fixtures give false positives. Delete in one cleanup PR, and log the scan in LOG.

## Hard rules

- **PERSONAL DATA MUST NEVER BECOME KERNEL LOGIC.** Kernel = reusable contracts; Workspace = one person's data boundary. Every Knowledge bundle declares `scope {kind, id}`. Ingestion starts in STAGING. No Workspace registry, multi-tenant or Knowledge Pack runtime exists.
- Tests are sandboxed by `tests/conftest.py` (temp `SAI_ROOT`, no keys, no network). Do not work around it. Real-provider tests need `@pytest.mark.real_provider` and `SAI_TEST_REAL_PROVIDERS=1`. UI smokes use `SAI_AUTOSTART=isolated`, a scratch `SAI_ROOT` and a port that is not 8787.
- Model keys come only from env, `.env` or `.env.local`; never YAML, LOG, UI or Knowledge.
- A new stored format carries a version field; changing one ships a test that today's rows still load. Never rewrite append-only rows (`docs/handbook/04-developer/data-safety.md`).
- Label mocks **MOCK**. Log failures; never hide them. Prefer exists-unverified over a false SUCCESS.
- Code comments say why, not which ticket. History lives in LOG. Do not mass-rewrite old comments.

## Completion sequence (mandatory)

```
IMPLEMENT → VERIFY → UPDATE CURRENT_STATE → APPEND LOG → BRIEF + VALIDATE DOCS → REPORT (with 測試指引)
```

Never `IMPLEMENT → CLAIM SUCCESS`.
