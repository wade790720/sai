> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux-round2\`

# SAI-UX-005 Executor Report — Knowledge Relationship Explorer

2026-10-13 · Executor: Codex · Internal engineering result: SUCCESS · Acceptance: **Review**. Chief Architect independent review and Owner product direction remain pending. This report does not declare Done or FINAL PASS. Execution stops after SAI-UX-005; SAI-UX-004 was not executed.

## Delivered behavior

The existing `/knowledge` Concept workspace now provides an operational, read-only Relationship Explorer. Universe/Galaxy retain the existing 3D overview; Concept remains a 2D working surface. The original Concept reader remains available. A visible, explicitly labeled MOCK demo entry demonstrates synthetic short-video/article material → Concept → related viewpoints → Claim → Evidence → Source. It neither acquires a real video nor commits fixture records to Workspace Knowledge.

Open the prototype at `http://127.0.0.1:5173/knowledge?concept=concept.scarcity&explorer=demo`. Open the local review archive at `http://127.0.0.1:8794/` for actual before/after screenshots and interaction recordings. These are local development services, not public deployments.

Implemented controls: English/Traditional Chinese concept and alias search; Domain and Source filters; exact-node focus; bounded one/two-hop neighborhoods; Reset; graph selection and record inspection; original-reader return; optional graph with equivalent DOM list on mobile. The UI caps the graph at 12 Concepts and discloses truncation. The pure adapter caps at 18 and resolves one scoped bundle at a time. Graph arrows preserve recorded direction; position and line appearance do not measure certainty. Graph nodes/edges are selectable by keyboard, while authoring, dragging, connecting and deletion remain disabled.

Record details separate relation status, strength, confidence and recorded explanation. Unknown/unrecorded fields remain missing. Claim, Evidence and Source identities remain distinct. Complete matching attribution means that the recorded Claim/Evidence/Source references resolve consistently; it does not verify truth or endorse a Source. Source association alone is not evidence of support. Missing references, ambiguous IDs, scope violations and undecided records cannot become complete attributions or adopted graph nodes.

## Baseline and architectural boundary

GitHub branch `codex/sai-core-contextual-hud` was checked against the local HEAD `87986a08d6852bf934ab2b3b370434e51024d239`. The six pre-existing tracked modifications, reset regression test and previous evidence were inventoried and preserved. Final preservation checks cover 299 historical file/prefix/state invariants. No merge, commit or push occurred.

Before implementation, AGENTS.md, authoritative SPEC v0.3, CURRENT_STATE, relevant append-only LOG/DECISIONS and existing Knowledge/Runtime source were inspected. This is an additive presentation adapter and UI inside the existing Knowledge route, not a new Knowledge database, new semantic authority, backend contract, Source Admission/Confirming rule or Personal World governance change. The shared Runtime hook and original candidate-review handlers/payloads remain in use. No SPEC amendment or architectural ADR was required.

Files principally added/extended: `RelationshipExplorer.tsx`, `relationship-explorer.css`, `adapter/relationshipExplorer.ts`, `adapter/relationshipDemo.ts`, `ConceptWorkspace.tsx`, `KnowledgeUniverseApp.tsx`, bilingual Knowledge locale files, presentation types and `ui/scripts/check-relationship-explorer.mjs`. The installed React Flow renderer was reused; no graph library or extraction platform was installed and no dependency lockfile changed.

## Design comparison and source research

Two actual options were compared: source-first material exploration versus Concept-first bounded neighborhood with a Source entry. Concept-first was selected because it fits the existing Concept route and available bundle, preserves the 3D/2D transition, requires no new ingestion contract and is reversible. Source-first exploration remains available as a filter and source pane within that same workspace. Full comparison: `005-reference-comparison.md`（已封存：reports-evidence-archive/2026-10-13-sai-ux-round2/005-reference-comparison.md）; exact fixture proposal history: `005-fixture-plan.md`（已封存：reports-evidence-archive/2026-10-13-sai-ux-round2/005-fixture-plan.md）.

Primary references reviewed: [Graphify v8](https://github.com/Graphify-Labs/graphify/tree/v8), [Graphiti](https://github.com/getzep/graphiti), [Cognee](https://github.com/topoteretes/cognee), [LightRAG](https://github.com/HKUDS/LightRAG), [Cytoscape.js](https://js.cytoscape.org/), [Sigma.js](https://www.sigmajs.org/) and [React Flow](https://reactflow.dev/). Graphify informed bounded focus/path explanations and explicit edge origin; temporal/provenance systems informed reference inspection only. No Graphify, Graphiti, Cognee, LightRAG, OpenJarvis or MiroFish integration was performed. Repository branches remain mutable references, not proof of an installed/version-pinned integration. Licensing, renderer costs and rejected persistence/extraction scope are recorded in the comparison.

The incumbent graphite/sans/mono interface was retained. Internal visual review found two Inspector craft issues, removed the selected-record eyebrow and replaced Unicode action glyphs with Lucide. Both fixes were recaptured and reviewed. `005-finish-review.md`（已封存：reports-evidence-archive/2026-10-13-sai-ux-round2/005-finish-review.md） retains the original findings and a fix-only ship verdict for those two issues; it is not Chief Architect/Owner acceptance. `005-design-adherence.md` discloses local cool-slate palette literals, distinct responsive breakpoints, absent root PRODUCT/DESIGN documents and inherited token drift rather than inventing normalized design authority. One detector run found no scored patterns; no second detector was run.

## Actual data and source comparison

The presentation-only fixture uses scope `workspace.mock-ui005` and bundle `bundle.mock.ui005`: four Concepts (one explicitly CANDIDATE), three Sources, three Claims, five Evidence records, and three Relations (one proposal to the candidate, excluded from the adopted graph). Four Evidence records resolve matching attribution; the fifth references a missing Source and cannot qualify. The sources are a synthetic 45-second video transcript, synthetic article and an unavailable-video record with no transcript. All are labeled MOCK with authority UNKNOWN and no external URI. The fixture contains no real creator, video content or acquired media.

| Inspection path | Exact records | Result |
|---|---|---|
| Shared viewpoint | `claim.mock.common` → `evidence.mock.common_video` / `evidence.mock.common_article` → `source.mock.video` / `source.mock.article` | Two matching recorded attributions; no verification claim |
| Opposed viewpoint | `claim.mock.disputed` → `evidence.mock.disputed_video` SUPPORTS / `evidence.mock.disputed_article` CHALLENGES | Both stances and original synthetic material visible |
| Missing Source | `claim.mock.missing_source` → `evidence.mock.missing_source` → `source.mock.missing` | Exact missing ID warning; no complete attribution |
| Unavailable video | `source.mock.unavailable_video` | No transcript, no extracted Concepts, no fabricated content |
| Candidate proposal | `relation.mock.candidate` → `concept.mock.candidate` | Visible as an issue/proposal; excluded from normal graph/search/attribution |
| Recorded relation | `relation.mock.first` | HYPOTHESIZED; MOCK strength 0.72; confidence unrecorded; fields kept separate |
| Second hop | `relation.mock.second` | UNKNOWN; no explanation/strength/confidence invented |

The current curated example also contains two inconsistent Claim/Evidence backlinks: `claim.scarcity_purchase_intention` includes `evidence.personal_flash_sale_mixed`, whose own Claim is `claim.manipulation_reduces_trust`; that second Claim includes `evidence.review_challenges_broad_scarcity`, whose own Claim is scarcity. The explorer reports `EVIDENCE_CLAIM_MISMATCH` and excludes each mismatched attribution. Existing canonical/seed records were not rewritten. The actual read-only source projection, full bilingual synthetic documents and exact reference rows are in `evidence/005-final/source-comparison.json`; this evidence snapshot is not an authority store.

## Verification and failure/repair history

| Gate | Verified result and evidence |
|---|---|
| TypeScript and production build | PASS; latest `npm --ignore-scripts run build`, `evidence/005-build-visual-final.txt`; 25.86s. Scripts skipped to preserve generated Knowledge bytes. |
| Oxlint | PASS, zero errors; existing warnings disclosed in `005-lint.txt`; final Inspector/Explorer/Concept scoped lint has zero warnings/errors. KnowledgeUniverseApp retains its disclosed pre-existing React Compiler warnings. |
| Pure adapter | 147 assertions PASS, `005-node-regression.json`; unresolved/ambiguous/cross-scope endpoints, undecided Claim/Concept, source mismatch, Unicode aliases, caps and filters covered. |
| Independent source recheck | 20 assertions / eight frozen MOCK cases PASS; original P1 endpoint/ID assumption and P2 OBSERVED-state findings resolved; `005-independent-source-review.md`. |
| Existing UI regressions | knowledge-merge, circuit-geometry, review-ux and world-explain checks all PASS in `005-node-regression.json`. |
| Python Knowledge/i18n | 38 PASS in `005-knowledge-i18n-tests.txt`; legacy exporter regression now writes only pytest temp output. Backend/governance/trust regression gate from WORLD-UI-002: 127 PASS; backend unchanged afterward. |
| Browser main batch | 196 assertions: 192 PASS and four deep-source Escape visibility failures retained in `005-final/qa-results.json`. Those four failures were fixed and individually reverified; this batch is not described as 196/196 PASS. |
| Browser targeted fix | 20/20 PASS in `005-exit-final/qa-results.json`, across desktop/mobile × en/zh-TW. Combined verified assertions: 212; checks overlap and do not represent 212 distinct capabilities. |
| Inspector final style/focus regression | 56/56 PASS in `002-visual-final/qa-results.json`, actual refreshed English/Chinese desktop/mobile captures, normal/reduced motion. |
| Data and request boundary | 005 browser logs: zero Runtime writes, zero Owner :8787 requests, zero model/provider requests, zero page exceptions. 002 earlier stage intentionally made 28 recorded scratch-only governance mutations. |
| Living docs/preservation | Stage gate, CURRENT_STATE update, append-only devlog, validate_docs and generated docs bundle sequence recorded; original generated Knowledge bytes and historical modifications preserved. |

Actual browser: Microsoft Edge Chromium desktop 1440×1000 and mobile 390×844 with real touch events in emulation; both languages, keyboard selection/focus return, reduced-motion and local route regressions (`/`, `/knowledge`, `/map`, `/docs`). No physical handset/Safari browser chrome or soft-keyboard certification. Fixture readiness measurements were about 1.78–2.06s; they are observations on this local fixture, not an SLA or large-graph benchmark. The bounded adapter tests cover dense inputs/truncation; no claim of arbitrary-size graph performance is made.

Failures were retained and repaired: initial adapter checks missed canonical IDs without hard prefixes and undecided OBSERVED/CANDIDATE records, corrected with a global unique-object index and explicit eligibility gates; graph DOM mounted with collapsed visual height, corrected to real 370px desktop/300px mobile viewports; controlled graph keyboard selection did not update state, corrected with selection-only change handlers; dataset/focus remount readiness corrected; deep Source Escape focused an offscreen reader entry, corrected by scroll-into-view before focus and reverified in all four contexts. Earlier harness candidate counts included issue inspection rather than adopted graph and were corrected without changing product semantics. Historical `005-after` failures and `005-final` four exit failures remain available beside the successful `005-exit-final` proof.

A legacy regression subprocess wrote the generated Knowledge export into the real checkout. Original bytes were restored; both incident exports were retained in ignored backup; the test was changed to temp output with an unchanged-original assertion. Production exporter and Knowledge data were not changed. Blocked Google Fonts/AdGuard requests are external-resource observations, not Owner/provider calls; captures can use fallback fonts.

## Actual media and operational handoff

Before: `005-before/{desktop-en,desktop-zh-TW,mobile-en,mobile-zh-TW}-concept.png` and source/evidence captures. After: `005-final/` graph/list, Source video/article, shared/opposed Claim, exact Evidence, relation fields, candidate/missing/unavailable Source, seed mismatch, alias empty result, two hops, reduced-motion and original-route regressions. Later exit repairs: `005-exit-final/`. Final Inspector appearance: `002-visual-final/`.

Raw actual interaction WebM recordings are retained. Four language/device variants have decoded H264 clips under `005-final/clips/`; clips are approximately five seconds, not full-session recordings. The local gallery links original-size screenshots, recordings, QA reports and source comparison. Notion receives native screenshots, two actual interaction clips and the source comparison file, in addition to this full report. Files are synthetic or curated UI evidence; no credentials or personal media were uploaded.

Dev services: UI :5173 points to guarded isolated MOCK Runtime :8792 with a scratch SAI_ROOT, provider keys stripped, automation/search disabled and isolation root guard enabled. Owner :8787 was not requested or changed. Review archive uses :8794 because pre-existing :8793 was occupied; that service was left alone. The archive and demo remain available locally for review.

## Known limits and stopping condition

The generated Knowledge bundle is a curated prototype example, not the Owner's activated knowledge store. There is no complete Runtime canonical Concept/Claim/Relation bundle API suitable for this explorer, K-003B extraction is not implemented, and a VIDEO record does not establish acquired transcript/content. Real source ingestion, extraction, provenance/authority review and any future graph runtime seam need separate approved work. No content confidence, knowledge growth, hidden model reasoning or module execution was fabricated.

The immutable data/contract boundaries hold; the UI prototype is operational. WORLD-UI-002 and SAI-UX-005 remain **Review**, with full engineering evidence for independent review. Stop here, await Chief Architect and Owner. No SAI-UX-004, merge, commit, push, reset, real-data mutation, real model call or new external graph integration follows this delivery.
