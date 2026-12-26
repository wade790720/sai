# Agent reference

Detail moved out of `AGENTS.md` by DOCS-CONTEXT-BUDGET-001 so every session does not load it. The text is unchanged from `AGENTS.md` before that ticket; `AGENTS.md` keeps the short form of each rule. Read the section a task needs.

Since that ticket `SPEC.yaml`, `CURRENT_STATE.json` and `DECISIONS.json` are indexes: the content is in `docs/source/spec/`, `docs/source/state/` and `docs/source/decisions/`. Read one part with `python scripts/ctx.py`. Where the text below says "read SPEC.yaml" or "see CURRENT_STATE.json", read the section or part the task names.

## Document roles (do not mix)

| Source | Role |
|--------|------|
| `docs/source/SPEC.yaml` | What Sai **should** be |
| `docs/source/CURRENT_STATE.json` | What Sai **currently** is |
| `docs/source/LOG.jsonl` | What **happened** (append-only) |
| `docs/source/DECISIONS.json` | **Why** important choices were made |
| `docs/source/ROADMAP.yaml` | Capability map (ROADMAP v3, ADR-078 rules + goals / serves / why / problem, ADR-079): nodes with `state_key` into CURRENT_STATE, checked by validate_docs (not implementation proof) |
| `docs/source/OPEN_QUESTIONS.json` | Explicitly **OPEN** design questions (do not invent answers) |
| `data/dev/executions.jsonl` | Local mirror of execution records (gitignored; `devlog.py` still appends here). Correction checks use `tests/fixtures/log_corrections_executions.jsonl` when the mirror is absent |
| `docs/source/archive/scenes/` | The retired scene graph (retired with ADR-008 by DOCS-ARCHIVE-001). It stays because the Architecture Atlas page cites `sai.yaml` from it. A retired SPEC section, STATE entry or ADR has no folder: `python scripts/ctx.py retire ...` deletes its file and leaves one line in its index (ADR-100); the content is in git history |
| `ui/src/generated/docs.bundle.json` | Generated, not tracked by git; `npm test`, `npm run dev` and `npm run build` regenerate it. **DO NOT EDIT MANUALLY** (`scenes` is always empty since the scene graph was retired) |

## Kernel / Workspace (ADR-021 / SPEC v0.3)

Workspace ownership is decided by the server at runtime since ADR-062; Workspace registry, Knowledge Pack install and multi-tenant are not implemented:

- **Sai Kernel** is the reusable cognitive contracts and schemas (user-independent).
- **Sai Workspace** is one person's evolving cognitive environment (architectural data boundary; **not** a cloud account).
- **Knowledge Pack** is portable curated domain knowledge that installs into a Workspace.
- **Template** is non-personal reusable configuration (never credentials, Self Model or private memory by default).

Hard rule: **PERSONAL DATA MUST NEVER BECOME KERNEL LOGIC.**

The current repository is the Kernel plus one **implicit** Workspace whose ownership the runtime enforces (ADR-062). Do not assume a Workspace registry, multi-tenant SaaS, or a Knowledge Pack runtime exists.

**KnowledgeBundle.scope (K-002.3 / ADR-022).** Every canonical Knowledge bundle must declare `{kind, id}` with `kind ∈ {workspace, knowledge_pack, staging}`. Kernel/Template cannot own Knowledge content. Default example namespace: `workspace.local-default`. Object IDs are unique within a Scope/Bundle. Cross-scope refs remain OPEN.

A discovery in one Workspace is not universal Kernel knowledge.

**Knowledge Intake (K-003A).** All ingestion MUST begin in STAGING (`data/knowledge/staging/<run_id>/`). `requested_destination_scope` is workspace|knowledge_pack only; runtime creates `staging.<run_id>`. K-003A has no AI extraction and no Workspace commit. Entry: `sai.knowledge.ingestion.run_ingestion` / `scripts/ingest_knowledge.py`.

**Model providers (RUNTIME-001).** Anthropic (`ANTHROPIC_API_KEY`), OpenAI (`OPENAI_API_KEY`), Kimi, Groq (`GROQ_API_KEY`; was the "Llama 4" slot), and Qwen via `ModelRouter` adapters. Keys come from env, `.env` or `.env.local` only, never from YAML, LOG, UI or Knowledge. Smoke: `python scripts/check_models.py --live`. Conversation loop is RUNTIME-002 (VERIFIED: `sai.runtime.SaiCore`, CLI and a local HTTP endpoint on `:8787`). RUNTIME-003 (Runtime Event Stream), MVP-001 to MVP-003, and FOUNDATION-CORR-001 (persistent history/memory, Personal Context, Workspace Knowledge retrieval) are also VERIFIED. See `docs/source/CURRENT_STATE.json`.

Knowledge Ingestion overall (K-003) remains PARTIAL until K-003B. Do not invent an unscoped global Knowledge Universe.

## Tests never touch real data (TEST-ISOLATION-001)

`tests/conftest.py` sandboxes every pytest test: its own temp `SAI_ROOT`, writes into the real `data/`, `.env*` or `config/` refused, provider keys removed, non-loopback network refused. Do not work around it. A test that must call a real model provider is marked `@pytest.mark.real_provider` and only runs with `SAI_TEST_REAL_PROVIDERS=1`. Live smoke against a running runtime uses a separately launched runtime whose `SAI_ROOT` is a scratch directory, never the person's data.

Vite never starts Sai unless asked (TEST-ISOLATION-002). `npm run dev` is the owner's opt-in (`SAI_AUTOSTART=real`: this checkout on :8787). Any other vite starts nothing. Vite serves only `/__sai/volume`, and only to its own page (SAI-619); `/__sai/ensure`, `/__sai/restart` and `/__sai/status` are gone. A UI smoke that needs a runtime sets `SAI_AUTOSTART=isolated`, a scratch `SAI_ROOT`, `SAI_RUNTIME_PORT` (not 8787) and a matching `VITE_SAI_API`; the spawned runtime gets `SAI_REQUIRE_ISOLATED_ROOT=1` and exits before opening anything if its root is the real data (`sai.paths.assert_isolated_root`). Set that variable on any hand-launched smoke runtime too. The guardian loop is never auto-started.

## A real-model run follows the Settings provider order (Owner, 2026-12-17)

When a ticket, an acceptance run or a benchmark needs a real provider, it runs on the provider order set in Settings, the same order every model call uses (ADR-132). No provider is fixed or preferred. Qwen was first only while its free test quota lasted, which ended on 2026-12-14. The eval scripts still default to the GPT subscription (`codex_subscription`) and take a flag for another provider. Say in the report which provider answered and why. Unit tests do not change: they use the mock provider.

## Semantic navigation

- Sai's architecture is presented over the **same** canonical data at `/` (V4 shell) and the dev-only docs portal `/?view=docs` (handbook, ROADMAP map, state). The legacy `/map` (Hierarchical Semantic Zoom) and the 3D Knowledge Lens at `/knowledge` were removed by LEGACY-ROUTES-001 (2026-10-30; ADR-080 retired the lens on 2026-10-26). Do not build a second set of screens. Extend the V4 shell or the docs portal.
- The scene graph (`docs/source/archive/scenes/*.yaml`) was retired with its validator by DOCS-ARCHIVE-001 (2026-11-01). No code reads it; the Architecture Atlas page cites `sai.yaml` as evidence for its Legacy note.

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

## Dead-code scan when a milestone closes (architect)

This is not part of a ticket. When a milestone closes, the architect runs `vulture sai --min-confidence 80` (Python) and Knip (in `ui`). Run Knip with the command and config in `docs/reports/2026-12-27-sai-770-knip.md`; a plain `npx knip` writes into `ui/node_modules/.cache`. Check each hit by hand before deleting: dynamic imports, routes and test fixtures give false positives. Delete in one cleanup PR, and log the scan in LOG.

## Logging helper

```bat
python scripts/devlog.py add --task "TASK-ID" --agent "Cursor" --objective "..." --result SUCCESS
```

Or:

```bat
python scripts/devlog.py add --from-json path\to\report.json
```

`spec_version` defaults to `system.version` in `docs/source/SPEC.yaml`. An unreadable SPEC, or an explicit version that differs from SPEC, stops the write. Add `--allow-spec-version-override` only for a deliberate historical record.
