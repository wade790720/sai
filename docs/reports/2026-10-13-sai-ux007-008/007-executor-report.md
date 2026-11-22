> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# SAI-UX-007: Executor Report

2026-10-13 · **Review** · independent internal finish disposition **ship, 88.10/100**. Owner Product PASS / Chief Architect FINAL PASS / Done have not been declared. Sequentially completed 007's internal gate before beginning 008. This is a UI reading experience, with no new Knowledge or backend capability.

## Baseline and authority

Started from local and published `codex/sai-core-contextual-hud`, HEAD `9dd0e8ea14a981fe5299ffa3efbd3b8a2a7f39ef`. Read the complete 007/008/Epic/accepted006 Notion tickets, AGENTS, authoritative SPEC v0.3, CURRENT_STATE, DECISIONS, ROADMAP, OPEN_QUESTIONS and relevant LOG. Baseline inventory records 482 files and 360 pre-existing modified/untracked paths. Existing Owner changes to server.py, the reset test, personal-context state note, generated bundles and earlier evidence were retained. No commit/push/merge.

The two reference HTML attachments were unavailable. Only the ticket's transcribed hierarchy guidance was used; no claim of having read those HTML files. Home and accepted006 Knowledge remain the visual authority. Impeccable and Notion spec-to-implementation workflows were used; fresh finish reviewer and documenter were required by Impeccable. No new PRODUCT/DESIGN world, brand palette, raster or backend contract was introduced.

Before, nine technical tabs competed equally; Handbook kept its entire chapter list visible; technical state and narrative appeared at the same weight. Screenshots are actual Edge captures in `evidence/before/`, zh-TW/en, 1440×1000 and 390×844.

## Two implemented directions and choice

**A (Journey), the selected default `/docs`.** One clear What-is-Sai start; Understand Sai → How it works → Current progress, plus Sources & appendix. This is four reading areas, with the technical appendix secondary. Handbook exposes the chapter index, section outline and complete Markdown independently on demand.

**B (Reference), `/docs?layout=reference`.** Same brand and working links, with a persistent source-reference column on desktop and stacked appendix on mobile. It helps a returning engineer but puts technical inventory ahead of a first-time reader's question. A has less cognitive load and is reversible without source migration. Both actual layouts are captured in `007-gate/*-{landing,reference}.png`.

## Delivered experience

Docs shares Home's rail, topbar, dark ground, type, violet focus and mobile dock. The 72ch Handbook measure, 16px prose, 1.95 line-height, local table/code overflow and spaced headings support Chinese long-form reading. Chapter index and outline close after deliberate navigation; previous/next links keep the original ordering. Stable Unicode section IDs retain hash URLs.

Back/Forward and refresh restore session reading position. Explicit principle/decision/state-filter choices use bounded session-only UI storage; no content or settings are saved there. Native disclosures preserve their content, and deliberate navigation can focus the destination heading. A skip link reaches the reading region. Reduced motion removes transitions/animations and uses instant restoration; the development chart respects reduced motion too.

All original routes remain: `/docs`, `/docs/handbook`, `/docs/architecture`, `/docs/spec`, `/docs/development`, `/docs/learning`, `/docs/decisions`, `/docs/state`, `/docs/packages`; the old full overview is available through `/docs?view=system`. Complete parsed SPEC/ADR/LOG/CURRENT_STATE views remain two actions away via Sources. Complete original Handbook Markdown is available inside each chapter. Labels distinguish narrative, authoritative specification, recorded implementation snapshot and history. CURRENT_STATE is explicitly **not live telemetry**. Original Chinese prose stays Chinese in English UI, with original-language provenance; canonical narrative was not fabricated or translated.

The parsed JSON source viewer preserves values but changes YAML/JSONL formatting, comments and LOG ordering to the existing generated bundle's presentation. It does not claim byte-exact raw YAML or remote freshness. Published GitHub source is labelled separately from the newer local snapshot.

## Independent six-dimension score

Baseline scores below are the reviewer's retrospective heuristic estimate from incumbent source/captures, not replayed usability research. Provisional developer scoring in `007-scorecard.md` is superseded by this independent rubric.

| Dimension | Weight | Baseline weighted | Final weighted | Evidence |
|---|---:|---:|---:|---|
| Information architecture / cognitive load | 25 | 13.00 | 22.50 | Four areas, one reading start, layered appendix |
| Efficiency / context continuity | 20 | 11.60 | 17.60 | Two-action chapter/source access; Back/refresh at 950px; section hash |
| Micro-interactions / states | 20 | 12.40 | 17.20 | Focus, disclosure, async Mermaid/error-source branch, instant restoration |
| Brand / refinement | 15 | 9.00 | 13.50 | Home/006 frame, type, hairlines and readable measure |
| Accessibility / resilience | 15 | 8.70 | 12.90 | Both locales/devices, keyboard table scroll, no overflow, reduced motion |
| Emotional detail | 5 | 2.50 | 4.40 | Clear next step, truthful source provenance and low interruption |
| **Total** | **100** | **57.20** | **88.10** | **Internal threshold met; not formal user research** |

Full independent reasoning: `007-finish-review.md`（已封存：reports-evidence-archive/2026-10-13-sai-ux007-008/007-finish-review.md）; source adherence and 31 fingerprints: `007-design-adherence.md`. Reviewer opened all 20 scoped gate images and baseline comparisons. No material finish fixes were required after the functional repairs below. Settings later uses the same shell; Docs' final replay still passes.

## Verification and failure history

| Check | Actual result / scope |
|---|---|
| Initial Docs browser gate | **178/178 PASS**, four actual Edge contexts, API MOCK |
| Final replay after Settings + complete recordings | **178/178 PASS**, `evidence/007-final-recordings/qa-results.json` |
| TypeScript / production build | PASS; implementation build 2.09s; final build including execution metadata 18.93s, existing large-chunk advisory |
| Scoped Docs/shared-shell Oxlint | PASS, no errors/warnings on changed scoped files |
| Existing i18n pytest | **12 PASS**; unrelated Windows pyreadline destructor message after successful exit recorded |
| Original source preservation | **467 checks PASS** across original inventory; all original authority and Owner bytes preserved |
| Docs validation / bundle | PASS after mandatory canonical execution metadata append |
| Detector | One run for 007, `[]`; no second detector |

Task matrix covers entry, chapter/section access, full source access, Markdown/table/code/Mermaid, original route retention, choice and reading continuity, zh-TW/en, keyboard focus and reduced motion. Scripted element discovery under 30 seconds is automation timing, **not human task-discovery research**.

Failures were not counted as passes. Initial fixture capture incorrectly returned an invented generic 200 to an unknown Knowledge route; changed test transport to abort unknown routes, then valid baseline captured. Initial shared root name collided with Home's conversation `.sai-surface`; replaced only the new namespace with `.sai-product-surface`. Initial QA contained an overly broad frame selector; repaired the test. A real Back-position defect followed: layout cleanup read a DOM scroll offset already clamped to zero after old content was removed. Cleanup now preserves the last actual scroll-event position; subsequent Back/Forward/refresh checks pass. The initial broad lint found a retained StatusBadge export warning plus Mermaid synchronous-reset warning; the touched Mermaid branch was repaired, the untouched legacy warning remains outside the clean scoped run. Patch/parser mistakes were repaired before passing TypeScript; no partial success was reported.

## Evidence, recording and known limits

`evidence/deliverables/` contains all four locale/device before/after pairs and four actual Home/Knowledge/Docs/Settings comparisons. Comparisons are a **single browser window containing real live iframes**, not a composited screenshot. Knowledge uses its existing explicitly MOCK visual scenario; this sprint does not change it. Initial comparisons caught loading-only frames and were rejected, then recaptured after all four real surfaces rendered.

Complete untrimmed operation MP4s: `007-complete-{desktop,mobile}-{zh-TW,en}.mp4`, 34.24–43.76 seconds. Raw WebM is retained; ffprobe confirms viewport and equal duration within 0.15s after H.264 transcode. They include actual navigation/loading, not fabricated state transitions. Some cold-route loading is visible. `video-index.json` identifies each recording, scope and dimensions. Actual control operations are also linked to assertion evidence. API fixtures are explicitly labelled MOCK; Docs source itself is the actual local bundle.

Limits: phone browser emulation, no physical handset/full screen-reader certification/new user study. Mermaid success is browser-verified; its error/source fallback was source-reviewed, not deliberately failure-injected. Technical appendices retain older dense layouts and some chart color choices; not every disclosure is persisted. These inherited limitations are documented, not silently rewritten. Remote published files may lag the local uncommitted UI; links do not imply remote/local equality after this sprint.

## Files and rollback

Shared new files: `ui/src/components/{SaiSurfaceShell.tsx,surface-shell.css}`. Docs new files: `ReadingOverview.tsx`, `reading.css`, `readingContext.ts`, `headingIds.ts`, `useReadingChoice.ts`. Modified: DocsShell, MermaidDiagram, nine original views, en/zh-TW Docs locale namespaces and two additive Common labels. Execution tracking only: additive `ui.premium_docs007` / `ui.premium_settings008` in CURRENT_STATE, append-only LOG via devlog.py, its execution mirror, regenerated Docs bundle. Full changed-file inventory is in `evidence/preservation-result.json` and baseline manifest; report/test helpers stay in this report directory; surface contracts are not browser-delivered.

Rollback requires comparing the final diff against `baseline.json` and the exact pre-sprint backup in `ui/node_modules/.cache/sai-premium-baseline`. Restore only this sprint's UI hunks/new files after preserving any newer edits; **do not use reset/checkout on the dirty worktree or rewrite appended logs**. Keep original Owner server/reset/state/Knowledge changes. Regenerate only Docs bundle after canonical validation. No automatic rollback was performed.

## Handoff

Local UI: `http://127.0.0.1:5173/docs`. Review evidence gallery: `http://127.0.0.1:8797/`. Full report, before/after captures, four-page comparisons, test evidence and complete operation recordings are appended to the corresponding Notion ticket. Maintain **Review**. 007 internal gate permitted 008; after 008 delivery, stop for independent Chief Architect review and Owner visual/product acceptance.

---

## 附錄：原 `007-scorecard.md`（2026-10-26 併入，內容原樣）

> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# SAI-UX-007 developer heuristic score

This is the Owner-defined internal rubric, not user research or external certification. Independent finish review may revise scores and block handoff regardless of total. Baseline: actual1440/390px en/zh captures in evidence/before. After:178 checks across four complete contexts in evidence/007-gate/qa-results.json; earlier incomplete/failing runs retained, not added to coverage.

| Dimension | Weight | Baseline | After | Evidence and remaining limit |
|---|---:|---:|---:|---|
| Information architecture/cognitive load |25|9|23|Four primary areas, one Handbook start, chapter/section contents and appendix default collapsed; two-click full-source entry; legacy routes retained. Original-language content is intentionally not auto-translated. |
| Efficiency/context continuity |20|10|18|Five scripted task families; entry located under30s in each context, chapter menu+link,950px Back/refresh restoration, Forward route, principle selection memory and stable heading anchors. Not an observed first-time-user study. |
| Micro-interactions/state feedback |20|9|17|Actual fold controls, visible keyboard focus, exact current chapter/active routes, honest parsed-source/snapshot labels, asynchronous Mermaid rendering only; no fake loading. |
| Brand/craft |15|6|14|Actual Home/006 ground, text, font and muted values; shared rail/topbar; calm rows and72ch prose; source retains original semantic graph presentation. |
| Accessibility/device resilience |15|7|13|1440/390, en/zh chrome, original source language labeled, keyboard table scrolling, focus and reduced motion, no page overflow/exceptions; physical handset and screen-reader speech not verified. |
| Emotional detail |5|2|4|One clear beginning, human reading guidance, source distinctions without fake certainty, no decoration or interruptions. |
| Total |100|43|89|Provisional internal self-score; Owner/Chief acceptance pending. |

Hard gates observed in this stage: canonical bodies preserved and full parsed source equality; existing routes/anchors; critical keyboard/mobile flows; no backend/runtime/governance/secrets changes; bilingual controls; reduced-motion. Source and docs preservation audit will be repeated at final handoff. Settings and live scratch Runtime gate remain separate008 work.
