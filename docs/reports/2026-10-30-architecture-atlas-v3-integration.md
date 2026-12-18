# Architecture Atlas V3 → Docs integration

Date: 2026-10-30 (Asia/Taipei). Branch: `docs/architecture-atlas-v3`.
Baseline: `dfb440052786d605333f5ae3e2d1ca9bb69e326a`, verified against remote main before work.
Result: implementation ready for Owner review; Owner product acceptance pending. No push or merge.

## Authorization and inspected evidence

The Owner authorized a new branch and implementation after reviewing the integration plan in this session. The earlier withdrawal of an Atlas page recorded in the 2026-10-29 review §6.8 is historical; the current 2026-10-30 instruction authorizes this Docs implementation.

Read AGENTS.md, Docs authoring rules, relevant SPEC 0.20 contracts, CURRENT_STATE, recent LOG entries, ADRs including accepted ADR-084/085, the 69-node ROADMAP, Scene records, the generated bundle, Docs renderer/routes, SaiFlow and Roadmap UI. Also read the prior ideal-atlas review and desktop V3 content/change list. The earlier `architecture-atlas.json` / `Atlas-Node-Catalog.md` were not found in the available checkout/task artifacts; no claims rely on an unavailable report.

The worktree shares Git history with the Owner repository but has its own files and dependencies. Owner main was not checked out, reset, merged or edited.

## Result and review entry

Open this branch's UI in a development build:

`/next?view=docs&doc=%2Fhandbook%2Farchitecture-atlas`

Navigation: **Docs → 如何運作 → Sai 全貌 / Architecture Atlas**.

- The page renders in native React through a narrowly recognized `sai-atlas` Handbook fence, not an embedded desktop HTML file.
- L0 trust and Workspace/Runtime boundaries; L1 nine systems; L2 WHAT/HOW/WHY and 27 invariants; L3 five journeys; L4 canonical evidence and capabilities.
- Current is the default; Ideal and Gaps are alternative projections of the same canonical capabilities. Capability deep links open Ideal so future targets remain visible.
- Personal understanding retains Evidence → Inference → Prediction → Validation. Memory keeps its distinct Outcome/CASE/PATTERN/PROCEDURE semantics. The Library retains all seven responsibilities, cross-cutting governance and retention rules.
- Six reading views: Overview, Understanding, Library, Journeys, Roadmap and Design basis. Four-model and Kernel/Workspace/Pack explanations disclose on demand.
- The Handbook text is new in Chinese and English, and the Atlas controls and explanations are bilingual. Raw canonical Chinese details remain language-tagged rather than rewritten as a new source of truth.
- Content is centered at a 1008px maximum and stacks on narrow screens. Controls are native and keyboard-operable, and styling uses the existing Sai design tokens. The redundant four-model divider removed from desktop V3 stays removed.

## Data ownership and stable mapping

`atlasData.ts` holds narrative, stable system/journey ids, capability ids, Handbook references and code/test evidence paths. It has no hand-maintained progress or acceptance fields. `atlasModel.ts` resolves progress and `state_key` from the generated bundle. ADR status comes from bundled DECISIONS; horizons and tickets come from bundled ROADMAP.

- Atlas node ids: `atlas.runtime`, `atlas.sources`, `atlas.self`, `atlas.memory`, `atlas.knowledge`, `atlas.models`, `atlas.agency`, `atlas.governance`, `atlas.surface`.
- Capability links: `#capability-<roadmap-id>` in Atlas and Roadmap. A capability may relate to several systems; the link opens its first mapped system.
- Roadmap detail now links back to the Atlas explanation. Existing default filters and manual selection behavior are retained; an explicit deep link resets filters so its target is visible.
- The new page is additive to the Handbook index. Old page ids and anchors remain. A compatibility `/docs/roadmap` route supports the same links from the old dev-only Docs shell.
- Scene files are untouched. Their historical descriptions are not relabeled current.
- Tests verify all mapped capability ids, Handbook ids, code/test references and 27 invariant entries. There is no second status database or copied Notion-state snapshot.

## Status semantics

The UI shows Roadmap shipped, engineering verification and Owner acceptance separately. `fable_verified` means recorded independent review and does not infer Owner hands-on acceptance. Missing `state_key` / acceptance is shown as unrecorded. Legacy stays out of Current; an explicit canonical PR-only status is not promoted to main. A passing UI or Python test never changes a product capability's acceptance.

ADR-084 and ADR-085 are already accepted on the baseline. The Atlas references those decisions while their implementation remains planned according to Roadmap. V3 Task/retention rules are explanatory design context, not new accepted SPEC blocks. No product version, Roadmap node or Notion status is created or changed.

The canonical `dev_docs_portal.architecture_atlas` record describes this Docs work separately, with `owner_acceptance: pending`. Existing portal/product acceptance is preserved.

## Validation

- `python scripts/validate_docs.py`: PASS.
- `python scripts/build_docs_bundle.py`: PASS; generated output is never manually edited.
- Related Python Docs/Roadmap tests: 27 passed.
- `vitest run --dir src`: 40 files / 236 tests passed.
- TypeScript app/node (`tsc -b`): PASS.
- `vite build`: PASS; existing large-chunk advisory remains.
- Browser: 156 checks passed; zero page errors. The checks cover zh-TW/en, widths 320/390/768/1440/2560, six views, nine systems, Current/Ideal/Gaps, keyboard selection, unique anchors, V4 and legacy Docs/Roadmap round trips, old Library and personal-understanding diagrams.
- Full Python suite: 3415 passed, 1 skipped in 1260.89s (21 minutes); PASS.

Initial restricted Python runs could not connect to test-local sockets (Windows 10013); the first isolated diagnostic was 66 passed / 1 failed for that reason. They were stopped and rerun with local socket permission while retaining `tests/conftest.py` isolation, temporary data roots, credential removal and mock providers.

Browser QA uses a labelled **MOCK startup-status response** in the browser. Only the isolated frontend origin is allowed; all actual runtime/provider requests are blocked. This verifies rendering/navigation, not real-runtime integration or model quality. No Owner runtime on 8787 was started, stopped, restarted or contacted by QA.

Evidence outside Git, relative to the task directory:

- `work/atlas-v3-browser-results.json` and `work/atlas-v3-zh-TW.png`, `work/atlas-v3-en.png`.
- `work/atlas-v3-pytest.txt`, `work/atlas-v3-vitest.txt`, `work/atlas-v3-build.txt`.
- `work/atlas-v3-browser.cjs` (QA harness; not product code).

## Seven Docs impact questions

1. Atlas nodes: the nine stable system ids, five `atlas.flow.*` journeys and their mapped canonical capabilities.
2. Handbook: new `architecture-atlas` page plus one link in the existing overview; old chapter content is retained.
3. Roadmap: no canonical node, milestone, status or acceptance changed; only capability navigation added to the UI.
4. CURRENT_STATE: updated only the Docs integration record and date; no core/product capability upgraded.
5. SPEC/ADR: unchanged; accepted ADR-084/085 are references, not new architectural decisions.
6. Languages: both new Handbook pages and Atlas explanations/controls updated together. Original canonical language remains visible when inspecting evidence.
7. Open findings: see limitations below; no new accepted resolution or OPEN_QUESTIONS contract created.

## Limitations and handoff

- Owner visual/product acceptance is pending. UI QA is isolated and uses MOCK startup state.
- Some Roadmap capabilities lack state_key or explicit Owner acceptance. The Atlas says so rather than inferring completion.
- Many semantic invariants have only partial tests or no recorded guard. The UI labels that scope. The V3 independent-corroboration concern remains unverified at the full Knowledge semantic layer; source deduplication alone is not treated as proof of a fix.
- Stored V3 ticket states are historical, including the later 005/006 Blocked observation. The integration does not copy or update them; it displays canonical Roadmap ticket references only.
- Full hypothesis/profile implementations, compatibility proofs, storage migration and derived-record retention are future work, not delivered by this branch.
- No Sai Core, real data, provider credentials/calls, Notion, SPEC, DECISIONS, ROADMAP or Scene content was changed. The LOG is appended through devlog.py. The only data/ change is the required append-only development execution mirror (data/dev/executions.jsonl) in this isolated worktree; no user/runtime data is edited.

Review the diff and UI in this branch. Do not merge or push until the Owner authorizes it.

## Follow-up: the exact V4 URL opens without a runtime (2026-10-30)

The Owner found that `/next?view=docs&doc=%2Fhandbook%2Farchitecture-atlas` displayed the runtime startup failure. The original 156 UI checks used a MOCK startup response, so they did not prove that this exact review URL worked without a backend. A legacy `/docs` link was an inadequate substitute for the requested V4 view.

The direct, development-only, non-sandbox Docs entry now mounts the existing V4 Docs shell without StartupGate, onboarding, conversation, collection or daily runtime effects. No fake running backend is supplied. The ordinary application still uses StartupGate; production/sandbox Docs restrictions and valid-video priority remain. Entering Docs from an already-running Sai keeps its existing runtime frame, so unsent conversation state survives. Dock navigation from direct Docs returns to the intended working mode through the normal startup gate.

Follow-up validation:

- 41 src test files / 241 tests passed, including five entry-policy tests and the existing startup tests.
- App/node TypeScript, Vite build and Docs validation/bundle: PASS. Existing large-chunk advisory remains.
- Related Python Docs/Roadmap tests: 27 passed. The 3415-pass full Python result above belongs to the original integration commit; this UI-only follow-up did not rerun the full suite.
- All 156 browser checks rerun on the exact V4 URL: PASS, zero page errors, **zero MOCK responses and zero runtime request attempts**. External/runtime requests were blocked throughout.
- Separate operational-mode transition check: unsent chat draft survives entering/leaving Docs; going from direct Docs to Chat opens Chat. This separate check uses a MOCK startup status to represent a working application and sends no request to a real runtime or provider.
- Production assets contain no standalone Docs/Atlas interactive UI marker. StartupGate itself is unchanged.

Additional evidence: `work/atlas-docs-transition-check.json` and updated `work/atlas-v3-browser-results.json` in the task directory. Owner main, runtime 8787, product contracts and Notion remain unchanged. Product acceptance is pending.

## Follow-up: flow connectors, inline link icons and ADR spacing

Owner screenshots identified three layout defects. The three process arrows are now siblings between the four stage cards, not children inside the next card. The four understanding-layer links use the same inline-flex alignment as the links below, so the icon stays beside its text. ADR-084/085 use a grid with a 12px gap.

Validation: 18 geometry checks across zh-TW/en and 320/390/1440px passed, measuring arrow clearance/centering, link-icon alignment and ADR spacing; screenshots inspected. App/node TypeScript and 241 src tests passed. Docs validation and Vite build passed. No backend or MOCK response was used for these layout checks. Evidence: `work/atlas-layout-fixes-check.json`, `work/atlas-process-fixed.png`, `work/atlas-links-fixed.png`, `work/atlas-adr-fixed.png`. This presentation-only follow-up did not rerun the full Python suite. Owner acceptance remains pending.

## Follow-up: restore V3 content and visual fidelity

The Owner compared desktop V3 with the Docs version and found that the integration had over-simplified the agreed reading experience. This correction restores the content hierarchy; a theme change alone was not enough.

- Restore the three illustrated entry cards, seven typed-object chips, paired Workspace foundation/design strips, and four full-name model cards in a dedicated two-column grid (one column on phones).
- Self/Knowledge navigate to the existing systems. World/Goal have stable explanatory links (`atlas.model.world`, `atlas.model.goal`); related partial capabilities remain distinct from a complete model. No new full World Model Roadmap capability is invented.
- Restore four process descriptions, system navigation, a result-return connector and the separate Grant/Checkpoint/Receipt cards. Keep explicit Runtime and Workspace boundaries. Process arrows remain outside cards.
- Restore current-foundation and unfinished/acceptance-gap summaries on system cards and detail pages, derived at render time from canonical Roadmap/State. A related stage badge does not declare whole-stage acceptance. ADR-084/085 status comes from DECISIONS, not V3's historical pending-ADR text.
- Restore personal-understanding feedback cards, explanation/prediction/causal-support distinctions and the Memory learning-chain explanation. Restore each Library stage's full goal and implementation/evaluation choices; original retention semantics remain.
- Use the existing Sai color tokens for V3-like panel fills, green foundations, blue future work and purple design. Keep Current as default, all existing routes, canonical evidence, bilingual content and the centered 1008px maximum.

Verification: 241 src tests, app/node TypeScript, Vite build and Docs validation/bundle pass. Related Docs/Roadmap Python: 27 passed (exit 0; the existing Windows pyreadline finalizer prints a harmless shutdown warning). Existing 156 browser checks pass, plus 50 V3-restoration checks (two languages, 320/390/768/1440/2560px, four model links, object chips, process descriptions/navigation and correct model columns); 18 layout checks pass. Zero page errors, zero MOCK responses, zero runtime request attempts. Workspace and process screenshots inspected. Evidence remains outside Git in task `work/atlas-v3-restoration-check.json`, `work/atlas-v3-restored-workspace.png`, `work/atlas-v3-restored-process.png` and `work/atlas-v3-restored-mobile-en.png`.

This Docs presentation correction does not rerun the original 3415-pass full Python suite. No architecture contract, Roadmap status, Notion status or product acceptance changes. Owner main and runtime remain untouched; no push or merge. Owner visual/product acceptance remains pending.

## Follow-up: match the original V3 process presentation

The Owner's side-by-side comparison showed that the prior restoration still retained an added Runtime wrapper, explanation panel, between-card arrows and aggregate unfinished/acceptance counts. Those additions changed both V3's composition and the meaning of its labels. They have now been removed from the overview process section.

The process is again four compact cards with 12px gaps, original green/purple/blue/purple narrative labels and matching numbered circles, compact system names (including Outcome), and the bottom return connector. System names remain navigable. Runtime/Workspace and external-authorization boundaries are explained in the existing Kernel/Workspace/Pack disclosure; the entire cross-system flow is no longer enclosed as if it were all inside Runtime.

Narrative intent is not a second progress database: the projection requires canonical current evidence for a green foundation, derives unfinished implementation from Roadmap/State, and updates the lens when related implementation changes. Owner acceptance remains a separate capability-level record. Missing/Legacy-only mappings never become green. The return-loop completion wording also follows canonical Roadmap progress. A regression test verifies that pending Owner acceptance alone does not turn implementation foundations into an unfinished-stage count.

Verification: 242 src tests, app/node TypeScript, Docs validation/bundle and Vite build PASS. All 156 existing browser checks PASS. Ten new process checks cover zh-TW/en at 320/390/768/1440/2560px: no added wrapper/arrows, exact narrative labels, three distinct colors, matching numbered-circle colors, 12px gaps, compact desktop card heights, Outcome role, return connector and no overflow. Zero page errors, MOCK responses or runtime request attempts. Desktop and mobile screenshots inspected. Evidence: task `work/atlas-process-v3-check.json`, `work/atlas-process-v3-aligned.png`, `work/atlas-process-v3-mobile-en.png`.

The earlier 18-check report is historical: its between-card-arrow expectation is superseded by this explicitly requested V3 presentation. Existing inline understanding links and 12px ADR separation remain. Full Python was not rerun for this Docs-only UI correction; its 3415-pass result belongs to the original integration. Product contracts and statuses, Notion and runtime did not change. Nothing was pushed or merged. Owner acceptance is pending.

## Follow-up: full V3 fidelity review across every view

The Owner requested an autonomous page-by-page comparison after repeated partial fixes. The full review now covers all 16 original views plus Journeys, with 102 bilingual breakpoint screenshots and 16 original reference captures. All 27 original Chinese invariants are preserved verbatim and their source/test paths verified. The review restored full understanding cards, seven three-strip Library stages, derived-record dual cards, timeline and cost gates, eight design choices and five open issues, system narratives/visible invariant cards, World/Goal three-layer explanations and shared navigation/layout. Docs typography specificity, tablet three-column layouts and ordered journey steps were corrected from actual screenshot findings.

Canonical status/evidence remains separate and expandable. Accepted ADR-084/085 replace obsolete pending-ADR prose; historical Notion statuses/schedules are not copied. Canonical Roadmap currently contains no URLs for LIB-IDEAL-001 through 010, so the UI explicitly reports missing mappings rather than inventing links or statuses. Existing canonical version goals, the Docs shell and routes, and the additional five L3 journeys are retained.

Latest verification: 242 src tests, app/node TypeScript, oxlint with no warnings, 27 related Python tests, Docs validation/bundle and Vite build PASS. Browser: 170 full-view scenarios, 30 final polish scenarios, 156 navigation checks and 10 process checks; zero page errors, MOCK responses or runtime request attempts. All screenshots reviewed through 17 bilingual review boards and four original-reference boards, with key full captures inspected individually. The original 3415-pass full Python result is historical and was not rerun for this Docs-only correction.

Full per-view findings, deliberate canonical differences, failures corrected during review, screenshot inventory and seven Docs impact answers: docs/reports/2026-10-30-architecture-atlas-v3-fidelity-review.md. Evidence is outside Git in task .design/architecture-atlas-v3 and work/atlas-full-review-manifest.json. Product contracts, real data, runtime, providers and Notion did not change. Nothing was pushed or merged. Owner visual/product acceptance is pending.

## Owner 後續調整：所有頁面同寬，移除全域切換

Owner 最新要求其他頁面與全貌左右對齊。因此移除先前依獨立 V3 保留的 800px 細讀寬度，六個分頁、九系統及 World／Goal 詳情都使用全貌相同的內容寬度，保留置中 1008px 外框與外側留白。返回按鈕也對齊相同左緣。此最新偏好取代前文的 800px 細讀規格。

頁首「現況／理想／差距」原本只篩選可展開的能力證據，不切換主架構圖，容易造成誤解，現已移除。相關能力完整列出，未來能力不再被預設篩選隱藏，每項進度、main 實作、工程驗證、Owner 驗收與 Legacy 標示仍引用正式資料。能力深連結及 Roadmap 往返保留。中英文手冊與空清單說明同步更新，沒有殘留切換模式的提示。

本次驗證：242 src tests、app/node TypeScript、oxlint、Docs validation/bundle、Vite build 通過，171 個邊界／完整證據情境通過（17 視角 × 2 語言 × 5 寬度，加一項未來能力完整性），既有 156 個導覽情境更新後通過，含鍵盤展開及現代／相容路由往返。零頁面錯誤、MOCK 回應或 runtime 請求。證據：task work/atlas-width-controls-check.json、work/atlas-aligned-zh-TW-overview.png、work/atlas-aligned-zh-TW-understanding.png，以及對應英文截圖。前文 118 張畫面屬前次全頁對照；本次調整另以量測及新截圖覆核。未重跑與本次 UI 調整無關的完整 Python 套件。Owner 驗收仍 pending，未 push 或 merge。
