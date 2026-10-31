# Sai Agent Protocol

**Project root:** `C:\Users\Wade_TPE\Documents\Sai`

This is the first document any future agent, coding model, or human engineer must read before changing Sai.

Sai documentation is a **Living Documentation System**:
- **Canonical (machine):** `docs/source/*`
- **Human portal:** the dev-only docs portal at `/?view=docs` (bundle from `scripts/build_docs_bundle.py`; `/next` redirects to `/` since LEGACY-ROUTES-002, the old `/docs` routes are gone)

Never treat the visual portal or Markdown prose as the sole source of truth.

**Before proposing a major product capability**, read the
[Core Charter](docs/handbook/01-vision/core-charter.md) — the product's
purpose, boundaries, self-evolution limits and feature decision filter. It is
narrative, not machine truth, and it does **not** apply to ordinary bug fixes,
refactors or implementation work whose contracts are unchanged.

---

## Before ANY implementation task

1. Read:
   - `AGENTS.md` (this file)
   - `docs/source/SPEC.yaml`
   - `docs/source/CURRENT_STATE.json`
   - recent relevant entries in `docs/source/LOG.jsonl`
   - `docs/source/DECISIONS.json` if the task touches architecture
2. Inspect the existing code before proposing replacement architecture.
3. Never assume previous implementation succeeded simply because another model said so.
4. Verify through filesystem, source code, tests, runtime output, and/or build output where applicable.
5. **`docs/source/SPEC.yaml` is authoritative.**
6. A task prompt may extend SPEC, but may **not** silently contradict it.
7. If a requested task conflicts with SPEC: **STOP** and report `SPEC CONFLICT`.
8. Never modify SPEC merely because implementation is inconvenient.
9. Architectural changes require **explicit user approval**, then: bump spec version → update SPEC → append decision → append log → update CURRENT_STATE.
10. Every completed engineering session **MUST** append to `docs/source/LOG.jsonl` via `scripts/devlog.py`.
11. Never rewrite old LOG entries. **Append-only.**
12. Update `docs/source/CURRENT_STATE.json` after meaningful implementation changes.
13. Record major architectural decisions in `docs/source/DECISIONS.json`.
14. Failures must be logged, not hidden.
15. Mock implementations must be explicitly labeled **MOCK**.
16. Never report something as complete unless it was actually verified.
17. After docs/source changes: run `python scripts/validate_docs.py` (and UI `prebuild` regenerates the docs bundle).

---

## Document roles (do not mix)

| Source | Role |
|--------|------|
| `docs/source/SPEC.yaml` | What Sai **should** be |
| `docs/source/CURRENT_STATE.json` | What Sai **currently** is |
| `docs/source/LOG.jsonl` | What **happened** (append-only) |
| `docs/source/DECISIONS.json` | **Why** important choices were made |
| `docs/source/ROADMAP.yaml` | Capability map (ROADMAP v3, ADR-078 rules + goals / serves / why / problem, ADR-079): nodes with `state_key` into CURRENT_STATE, checked by validate_docs (not implementation proof) |
| `docs/source/OPEN_QUESTIONS.json` | Explicitly **OPEN** design questions (do not invent answers) |
| `data/dev/executions.jsonl` | Mirror of execution records |
| `docs/source/scenes/*.yaml` | Hierarchical scene graph (ADR-008). The `/map` UI that drew it was removed by LEGACY-ROUTES-001 (2026-10-30); the files stay as validated structural data until a ticket retires them |
| `ui/src/generated/docs.bundle.json` | Generated — **DO NOT EDIT MANUALLY** (now also carries `scenes`) |

---

## 執行者守則（Executor rules, 2026-10-26）

For any implementation agent (Cursor, Grok, Claude) working a ticket:

1. **The ticket is the contract.** Scope, 不做, acceptance and protected paths come from the Notion ticket and `docs/reports/v1-5-plan-2026-10-26.md`. Do not widen the scope; write what you did not do in the report.
2. **One ticket, one branch** from `main`; no worktrees needed in Cursor. Never commit to `main` directly; the Owner merges.
3. **Protected paths** (the architect's): `docs/source/ROADMAP.yaml`, `docs/handbook/00-start-here/**`, `docs/handbook/01-vision/**`, `docs/handbook/05-tester/**`, `docs/handbook/03-architecture/architecture.md`, `ui/src/features/dev-docs/**`, `scripts/validate_docs.py`. Touch them only when the ticket says so.
4. **No model calls in tests**; use the mock provider. **No writes to the real `data/`**; tests use a temporary root. Never stop or restart the Owner runtime on 8787.
5. **Closing a ticket means four checks pasted in the report**: `python scripts/validate_docs.py`, pytest, `npx vitest run --dir src` (in `ui`), `npx vite build` (in `ui`); plus one `LOG.jsonl` entry, the matching `CURRENT_STATE.json` line, and an executor report (did, did not, needs a decision). **Which pytest (Owner 2026-10-31 / TEST-SPEED-001):** the developer's own run is `pytest -q -m quick` (marked subset, ≤ 5 minutes; see `tests/conftest.py`); the full suite is `pytest -q -n 4 --dist loadgroup` (xdist; loadgroup keeps `@pytest.mark.serial` on one worker; ≤ 6 minutes target) run once by the independent verifier (or by the executor itself when a ticket has no verifier) and once more by the architect on the integrated HEAD before the push to `main`. A developer run never substitutes for the full run; the report says which run each number came from.
6. **Docs rules** are in `docs/handbook/04-developer/working-with-docs.md`; Taiwan punctuation in zh-TW prose; no ADR or SPEC codes in 00/01 pages.
7. **Tester guide steps** (Owner 2026-10-31): a ticket that changes what a person can see or do ends its report with a section `## 測試指引` listing, for the matching page under `docs/handbook/05-tester/`, the steps to add or change: click path, the UI labels exactly as shown, the expected result, and what must not be done (paid calls, real data). The architect edits the page when merging; the executor does not edit `05-tester/**`. A ticket with no visible change writes `測試指引：無`.

## Kernel / Workspace (ADR-021 / SPEC v0.3)

The boundary. Workspace ownership is decided by the server at runtime since ADR-062; Workspace registry, Knowledge Pack install and multi-tenant are not implemented:

- **Sai Kernel** — reusable cognitive contracts/schemas (user-independent).
- **Sai Workspace** — one person's evolving cognitive environment (architectural data boundary; **not** a cloud account).
- **Knowledge Pack** — portable curated domain knowledge installable into a Workspace.
- **Template** — non-personal reusable configuration (never credentials / Self Model / private memory by default).

Hard rule: **PERSONAL DATA MUST NEVER BECOME KERNEL LOGIC.**

Current repository ≈ Kernel + one **implicit** Workspace whose ownership the runtime enforces (ADR-062). Do not assume a Workspace registry, multi-tenant SaaS, or a Knowledge Pack runtime exists.

**KnowledgeBundle.scope (K-002.3 / ADR-022):** every canonical Knowledge bundle must declare `{kind, id}` with `kind ∈ {workspace, knowledge_pack, staging}`. Kernel/Template cannot own Knowledge content. Default example namespace: `workspace.local-default`. Object IDs are unique within a Scope/Bundle. Cross-scope refs remain OPEN.

Discovery in one Workspace ≠ universal Kernel knowledge.

**Knowledge Intake (K-003A):** all ingestion MUST begin in STAGING (`data/knowledge/staging/<run_id>/`). `requested_destination_scope` is workspace|knowledge_pack only; runtime creates `staging.<run_id>`. No AI extraction / no Workspace commit in K-003A. Entry: `sai.knowledge.ingestion.run_ingestion` / `scripts/ingest_knowledge.py`.

**Model providers (RUNTIME-001):** Anthropic (`ANTHROPIC_API_KEY`), OpenAI (`OPENAI_API_KEY`), Kimi, Groq (`GROQ_API_KEY`; was the "Llama 4" slot), and Qwen via `ModelRouter` adapters. Keys from env/`.env`/`.env.local` only — never YAML, LOG, UI, or Knowledge. Smoke: `python scripts/check_models.py --live`. Conversation loop is RUNTIME-002 (VERIFIED — `sai.runtime.SaiCore`, CLI + local HTTP seam on `:8787`). RUNTIME-003 (Runtime Event Stream), MVP-001–003, and FOUNDATION-CORR-001 (persistent history/memory, Personal Context, Workspace Knowledge retrieval) are also VERIFIED — see `docs/source/CURRENT_STATE.json`.

Knowledge Ingestion overall (K-003) remains PARTIAL until K-003B — do not invent an unscoped global Knowledge Universe.

---

## Tests never touch real data (TEST-ISOLATION-001)

`tests/conftest.py` sandboxes every pytest test: its own temp `SAI_ROOT`, writes into the real `data/`, `.env*` or `config/` refused, provider keys removed, non-loopback network refused. Do not work around it. A test that must call a real model provider is marked `@pytest.mark.real_provider` and only runs with `SAI_TEST_REAL_PROVIDERS=1`. Live smoke against a running runtime uses a separately launched runtime whose `SAI_ROOT` is a scratch directory, never the person's data.

Vite never starts Sai unless asked (TEST-ISOLATION-002). `npm run dev` is the owner's opt-in (`SAI_AUTOSTART=real`: this checkout on :8787). Any other vite starts nothing, and its `/__sai/ensure` and `/__sai/restart` refuse. A UI smoke that needs a runtime sets `SAI_AUTOSTART=isolated` + a scratch `SAI_ROOT` + `SAI_RUNTIME_PORT` (not 8787) + matching `VITE_SAI_API`; the spawned runtime gets `SAI_REQUIRE_ISOLATED_ROOT=1` and exits before opening anything if its root is the real data (`sai.paths.assert_isolated_root`). Set that variable on any hand-launched smoke runtime too. The guardian loop is never auto-started.

---

## Semantic navigation

- Sai's architecture is presented over the **same** canonical data at `/` (V4 shell) and the dev-only docs portal `/?view=docs` (handbook, ROADMAP map, state). The legacy `/map` (Hierarchical Semantic Zoom) and the 3D Knowledge Lens at `/knowledge` were removed by LEGACY-ROUTES-001 (2026-10-30; ADR-080 retired the lens on 2026-10-26). Do not build a parallel world — extend the V4 shell or the docs portal.
- `docs/source/scenes/*.yaml` (schema: id/name/type/scene.path/status/children/relations/flow/views) stays as structural data: `python scripts/validate_docs.py` still validates scene ids/paths/relations and `scripts/build_docs_bundle.py` still bundles them. No UI reads them now; retire them with their validator in one ticket, not piecemeal.

---

## Completion sequence (mandatory)

```
IMPLEMENT → VERIFY → UPDATE CURRENT_STATE → APPEND LOG → VALIDATE DOCS → REPORT
```

Never:

```
IMPLEMENT → CLAIM SUCCESS
```

At the end of every meaningful implementation task:

1. Run relevant verification.
2. Update `docs/source/CURRENT_STATE.json` if system state changed.
3. Append an execution record using `scripts/devlog.py`.
4. Run `python scripts/validate_docs.py`.
5. Write the `## 測試指引` section of the report (executor rule 7): the tester-guide steps this change adds or alters, or `測試指引：無`.
6. Only then report task completion to the user.

### Logging helper

```bat
python scripts/devlog.py add --task "TASK-ID" --agent "Cursor" --objective "..." --result SUCCESS
```

Or:

```bat
python scripts/devlog.py add --from-json path\to\report.json
```

`spec_version` defaults to `system.version` in `docs/source/SPEC.yaml`. An unreadable SPEC, or an explicit version that differs from SPEC, stops the write. Add `--allow-spec-version-override` only for a deliberate historical record.

---

## Evidence standard

- Prefer **exists-unverified** over false SUCCESS claims.
- Prefer **MOCK** labels over implying live backend connectivity.
- Prefer filesystem / build / test evidence over chat history.
- CURRENT_STATE is **IMPLEMENTATION STATE**, not live runtime telemetry, until wired.

A new model with no prior chat must be able to understand Sai by reading:

1. `AGENTS.md`
2. `docs/source/SPEC.yaml`
3. `docs/source/CURRENT_STATE.json`
4. recent `docs/source/LOG.jsonl`
5. `docs/source/DECISIONS.json` when necessary

Humans explore the same system visually at `/?view=docs` (dev build).
