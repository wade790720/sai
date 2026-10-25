# Sai Agent Protocol

**Project root:** `C:\Users\Wade_TPE\Documents\Sai`

This is the first document any future agent, coding model, or human engineer must read before changing Sai.

Sai documentation is a **Living Documentation System**:
- **Canonical (machine):** `docs/source/*`
- **Human portal:** existing React UI at `/docs` (bundle from `scripts/build_docs_bundle.py`)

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
| `docs/source/ROADMAP.yaml` | Layered architecture map (ROADMAP v2): nodes with `state_key` into CURRENT_STATE, checked by validate_docs (not implementation proof) |
| `docs/source/OPEN_QUESTIONS.json` | Explicitly **OPEN** design questions (do not invent answers) |
| `docs/content/*.md` | Long-form explanation only (not critical state) |
| `docs/legacy/` | Migrated old Markdown — not canonical |
| `data/dev/executions.jsonl` | Mirror of execution records |
| `docs/source/scenes/*.yaml` | Hierarchical scene graph for the `/map` semantic-zoom UI (additive to SPEC.yaml — see ADR-008) |
| `ui/src/generated/docs.bundle.json` | Generated — **DO NOT EDIT MANUALLY** (now also carries `scenes`) |

---

## Kernel / Workspace (ADR-021 / SPEC v0.3)

Conceptual architecture only until implemented:

- **Sai Kernel** — reusable cognitive contracts/schemas (user-independent).
- **Sai Workspace** — one person's evolving cognitive environment (architectural data boundary; **not** a cloud account).
- **Knowledge Pack** — portable curated domain knowledge installable into a Workspace.
- **Template** — non-personal reusable configuration (never credentials / Self Model / private memory by default).

Hard rule: **PERSONAL DATA MUST NEVER BECOME KERNEL LOGIC.**

Current repository ≈ Kernel + one **implicit** Workspace. Do not assume Workspace runtime, multi-tenant SaaS, or Knowledge Pack runtime exists.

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

## Semantic navigation (`/map`)

- Sai's architecture is presented at three routes over the **same** canonical data: `/` (live shell), `/docs` (Living Documentation), `/map` (Hierarchical Semantic Zoom). Do not build a fourth parallel world — extend one of these.
- Knowledge Lens (3D) is a separate human view at `/knowledge`. Since ADR-058 (SPEC v0.4) it ships no curated prototype content: it shows only the Owner's runtime Knowledge, with an honest empty state until there is some. The K-002 prototype (Marketing/Psychology/Anthropology, `knowledge-layout-v01.json`, the generated `knowledge.bundle.json`) is a test fixture only. It must not replace the 2D Architecture Lens.
- Structural truth for `/map` lives in `docs/source/scenes/*.yaml` (schema: id/name/type/scene.path/status/children/relations/flow/views), one file per navigable system. Add a system by adding a scene file, not by hardcoding it into a React component.
- `/map` renders **one scene at a time** (MAP/FLOW/STATUS/HISTORY lenses). Never expand a child's children into the parent's canvas — entering a system is a navigation, not an accordion.
- After editing `docs/source/scenes/*.yaml`, run `python scripts/validate_docs.py` (validates scene ids/paths/relations too) then `python scripts/build_docs_bundle.py`.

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
5. Only then report task completion to the user.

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

Humans explore the same system visually at `/docs`.
