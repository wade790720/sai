> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\sai-ux007-008-20261013\`

disposition: ship

Review scope: SAI-UX-007 Docs only, independent full finish review of supplied source and saved browser evidence on 2026-10-13. No browser run, detector rerun, implementation, canonical-data change, or Owner acceptance performed by this reviewer. PRODUCT.md/global DESIGN.md are absent in the supplied direction; this is an explicitly bounded extension of the approved Home/006 world, not a new world. There is no approved raster comp. The two reference HTML files were unavailable; only their recorded structural guidance applies.

## direction-match

The default journey makes the first task explicit: understand Sai, then enter the original What-is-Sai Handbook page. Three reading links plus one source disclosure replace nine equal technical tabs. The source menu, chapter index, in-chapter outline and Markdown source are independently disclosed. The retained full overview is secondary. This follows the requested reading hierarchy without changing the canonical document bodies.

I opened all 20 required current captures in `evidence/007-gate/`: every combination of `{desktop-zh-TW,mobile-zh-TW,desktop-en,mobile-en}` and `{landing,reference,handbook,table,source}`. Desktop captures are 1440×1000 and mobile captures 390×844. All show the named state, real content and the expected frame; table captures deliberately show a scrolled reading position, not a document-top claim. Mobile source/table content is clipped inside a scrollable container, not lost at the page edge. The focus outline in the table captures is a useful actual interaction state. All captures carry the explicit MOCK fixture marker. None requires recapture.

Baseline comparison: opened all four baseline Docs captures in `evidence/before/`, plus desktop/mobile zh-TW Home and Knowledge and desktop-en/mobile-zh-TW Settings. Home/006 are the visual authority; Settings is comparison context only and is not approved by this report.

| Salient element | Judgment | Evidence |
|---|---|---|
| GROUND | match | Current captures retain Home/006's cool dark field; saved effective-token check records `#0b0d12`. |
| TYPE | match | Same Inter stack and warm text; title scale is restrained, with no new display face. Source code is monospace for filenames/data only. |
| MATERIAL | match | Same quiet hairlines, violet selection/focus and compact active controls. No new decorative illustration, texture or glass surface. |
| Frame and navigation | match | Shared Home rail/topbar; mobile uses the existing bottom-rail grammar rather than a long docs sidebar. |
| First reading action | match | One primary Handbook entry, supported by a short explanation and explicit narrative provenance. |
| Progressive disclosure | match | Four top-level areas; source appendix collapsed in journey; chapter and section menus collapsed in Handbook. |
| Reading measure and rhythm | match | Handbook uses 72ch, 16px body and 1.95 line-height; larger space precedes section headings. Actual Chinese text wraps comfortably on mobile. |
| Reference alternative | acceptable adaptation | Persistent appendix occupies a desktop right column and stacks on mobile. It is a real second layout, but gives sources more prominence than the new reader needs; journey is the better default. |
| Authority and complete records | match | Narrative, specification, implementation snapshot, decisions and history remain distinct. Raw view explicitly says parsed snapshot with altered serialization, not original YAML/JSONL formatting or live telemetry. |

The following are heuristic internal scores, not research findings. Baseline operation/state scores are estimates from the captured incumbent and retained source, not a replayed baseline test suite. After scores use current source, all 20 captures and the saved scripted gate. They do not adopt the developer's provisional scorecard.

| Dimension | Weight | Baseline /100 | After /100 | After weighted points | Specific basis and limit |
|---|---:|---:|---:|---:|---|
| Information architecture and cognitive load | 25 | 52 | 90 | 22.50 | Nine peer tabs and status inventory become one clear start, three reading paths and a source disclosure. A reader still needs to learn distinctions among technical records. |
| Efficiency and context continuity | 20 | 58 | 88 | 17.60 | Saved tasks reach chapter/source with menu plus link; Back and refresh restore the charter to 950px; stable section hashes and original detail selection survive. Source inspection confirms session-only position/choice storage. Not every document or disclosure combination was replayed. |
| Micro-interactions and state feedback | 20 | 62 | 86 | 17.20 | Native disclosure states, violet focus, short inherited feedback, heading focus after deliberate navigation; Mermaid has actual async loading and error alert with source fallback. The gate proves successful Mermaid rendering, not an injected rendering failure. |
| Visual consistency and refinement | 15 | 60 | 90 | 13.50 | Frame, tokens, warm type, fine borders and generous reading rhythm align with Home/006. Technical appendix views retain some older dense components; no wholesale replacement is needed. |
| Accessibility and device resilience | 15 | 58 | 86 | 12.90 | Both locales at 1440/390; visible keyboard focus, native controls, labelled table/code regions, mobile table keyboard scroll, no page overflow and reduced motion. No physical phone or assistive-technology session; source and primary-task checks are narrower than a WCAG audit. |
| Emotional experience and detail | 5 | 50 | 88 | 4.40 | Calm invitation, clear next step and honest source/snapshot notices support control. Longer provenance copy consumes extra vertical space in English mobile Handbook; acceptable honesty rather than a reason to remove provenance. |
| **Total** | **100** | **57.20 weighted** | **88.10 weighted** | **88.10 /100** | **Exceeds the 85/100 internal threshold. Every after dimension also exceeds 85.** |

## ceiling

Reached for this bounded finishing pass. No comp-fidelity claim is possible or required on this code-led direction. I inspected the named evidence set and primary files, not a new visual experiment. The single supplied detector result is `[]` in `evidence/detector-007.json`; no second detector ran.

`evidence/007-gate/qa-results.json` contains 44/45/44/45 checks across desktop-zh-TW/mobile-zh-TW/desktop-en/mobile-en, totaling 178 passing checks with no scenario failure. I read the saved checks and the corresponding `qa-docs.cjs` assertions. The five task families exercise entry, chapter/section navigation, complete source access, long-content rendering and reading continuity. Scripted element discovery time is automation execution time; it is not evidence that a human found the entry in that time.

Source sampled: `SaiSurfaceShell.tsx`, `surface-shell.css`, `DocsShell.tsx`, `ReadingOverview.tsx`, `reading.css`, `readingContext.ts`, `headingIds.ts`, `useReadingChoice.ts`, `MermaidDiagram.tsx` and the retained Docs views. Native details/links support keyboard operation, raw regions are focusable, and Home's selection/scrollbar/focus rules carry into the shared shell. Reduced-motion CSS disables surface animation/transitions; the retained development chart also consumes the reduced-motion setting.

Limits: this reviewer did not rerun build/lint/i18n; their latest passing results are supplied execution evidence. No live backend, Owner data, :8787 Runtime, real provider, hardware touch test, complete screen-reader test or new usability research is represented. Source equality assertions compare rendered snapshots to the original local generated bundle; they do not prove a fresh remote GitHub copy is equal. Existing Chinese narrative is intentionally preserved in the English UI and explicitly labelled with its original language. No shipping raster was added, so raster prompt provenance is not applicable to these evidence screenshots.

## fixes

No material fixes required for this 007 finish disposition. The visible reading layouts, current source and saved task results contain no contradicted or missing direction-contract element. The limitations above constrain the verdict; they do not justify broad unrelated polishing or a second detector run.

## keep

Keep journey as the default; preserve the Home/006 frame, readable Chinese measure, on-demand indexes, complete original bodies and links, parsed-source notices, snapshot timestamps, language provenance, focus visibility and the repaired session reading-position behavior.

## disposition

**ship — SAI-UX-007 internal finish gate only, 88.10/100.** The required hard gates pass within the Docs presentation scope and supplied evidence. This permits proceeding to SAI-UX-008 under the user's sequence; it does not approve Settings, deployment, Owner Product PASS, Chief Architect FINAL PASS or Done.

| Hard gate | Result for 007 | Evidence and scope |
|---|---|---|
| Preserve Docs originals, authority and deep links | PASS | Current rendering reads existing bundle/body values; saved source comparisons retain all SPEC/state/decision/log parsed values and two original Handbook bodies. Existing eight subroutes plus default overview remain reachable; section hash survives refresh. Snapshot serialization differences are disclosed. |
| Preserve Settings storage, permissions and API-key protection | PASS, 007 boundary | Docs code does not perform those writes. Shared shell is presentation only; this is no substitute for the independent 008 storage/security gate. |
| Key operations available by keyboard and mobile | PASS, bounded | Native links/details, keyboard chapter-menu expansion, focusable raw blocks, visible primary-entry focus and mobile keyboard table scroll; four complete contexts. Not a full screen-reader or physical-phone certification. |
| Do not hide errors, unknown state or save failure | PASS, 007 boundary | Original recorded statuses remain; snapshot disclaimer is explicit. Mermaid error has `role=alert` and opens the original source; static Docs performs no settings save. Error branch source-reviewed rather than failure-injected. |
| Complete zh-TW/en interface; no major cropping | PASS | All 20 current captures; translated reading controls and provenance, explicit original-language treatment. Table/code use local overflow. Retained source prose/status identifiers are not fabricated translations. |
| No unauthorized Runtime/backend/model/governance changes | PASS, 007 boundary | Reviewed implementation is UI/navigation and ephemeral reading state; fixture evidence is explicitly MOCK. No such mutation is part of this reviewer or the Docs packet. |
| Respect prefers-reduced-motion | PASS | Saved gate tests reduced mode; shared shell forces animation/transition off and instant reading restoration avoids forced motion. Retained development charts use reduced-motion control. |

Keep the work in Review. Remaining delivery steps belong to the parent execution/documentation workflow and are not certified complete by this review.
