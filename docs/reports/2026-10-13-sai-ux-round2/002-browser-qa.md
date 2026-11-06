> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux-round2\`

# WORLD-UI-002 browser verification

Engineering browser gate passed for the stated prototype scope. Keep the task in Review; this is not Chief Architect review, Owner acceptance, a physical-phone pass, or FINAL PASS.

## Before and after

The original static example contained too few nodes to reproduce the ticket's 4,000-pixel traversal. The separate dense fixture used 45 explicitly MOCK Concepts confirmed through the existing scratch Runtime API, plus synthetic Domains and governed placement examples. No real article/video or Owner records were copied.

With the actual isolated Runtime projection, mobile zh-TW and en both placed the selected Inspector at **y=4218px**, beyond an **844px** viewport, after a **3997.5px** object list. After the UI change, selecting the last dense-list object retained a visible Inspector strip at approximately **y=264.69px**. Desktop had an already bounded object list; the new Inspector precedes the list and exposes details immediately.

- Original dense measurements/screens/recordings: `evidence/002-before-dense/baseline-results.json` and adjacent PNG/WebM files.
- Final normal/reduced-motion viewport screenshots: `evidence/002-final/` (1440×1000 desktop; 390×844 mobile).
- Long review content and short landscape 844×390: `evidence/002-after/`.
- Actual approximately five-second interaction clips (ffprobe: 4.96–5.00 seconds): `evidence/002-final/clips/`; source recording and ffprobe metadata: `evidence/interaction-clips.json`.

## Verified behavior

The main browser batch passed **132 UI and Runtime checks**. The final bounded confirmation passed **56 checks** after fixes. These are 188 successful assertions across the main and confirmation runs, with intentional overlap for regression verification; they are not 188 distinct product capabilities.

The scenarios cover none/selected/long detail, a dense last-node selection, preserved pointer focus, explicit Open/Close, keyboard Enter/Escape and focus return, Universe → Galaxy → Concept and back, 3D unmount at the 2D Concept workspace, exact-ID Runtime review handoff, normal/reduced motion, English/Traditional Chinese controls, no horizontal overflow, and mobile touch events. Mobile Inspector actions meet the 44px target check and disclosure text exceeds the 4.5:1 contrast check. The original canvas already schedules zero decorative animation frames when reduced motion is enabled; the changed Inspector also disables transitions.

**28 actual successful scratch Runtime mutations** were recorded through original UI handlers: four Candidate confirmations, four Candidate rejections, four Domain renames, four Domain confirmations, four placement detaches, four placement attaches, and four Domain rejections. IDs, provenance and adoption semantics remained intact. Rejection hides the projection and retains the object record; detach removes only the active placement; confirmed Domains remain Domains. The actual post-test universe still contains only the three existing SEED Galaxies.

The first 24 mutations and before/after metadata are in `evidence/002-after/qa-results.json`. The additional four Domain rejections are in `evidence/002-confirm/qa-results.json`. Actual projection evidence before the four Domain rejections is `evidence/002-after/runtime-projection.json`; the final projection with four remaining active Domains is `evidence/002-final/runtime-projection.json`. Final focus/copy/touch results are in `evidence/002-final/qa-results.json`.

## Problems found and repaired

1. Browser profiles and local listeners were restricted by the default Windows sandbox. Scoped approved launches restored only the explicitly configured 5173 frontend and guarded scratch 8792 Runtime. No test-isolation guard was bypassed.
2. Initial dense Concepts were provisional and correctly absent from the existing confirmed-only 3D projection. Explicit confirmation of synthetic fixture records reproduced the defect without changing projection semantics.
3. The first QA harness grouped 72 blocked Google Fonts/AdGuard resource requests with Owner/model requests. Its process exited 1 after all 132 actual assertions passed. Raw evidence remains unchanged; `qa-run-analysis.json` explains the repaired classification. Owner/model requests were zero.
4. Existing review and Domain control copy was partly Chinese under English mode. One presentation-only copy/touch batch translated the relevant controls and maintained all handlers, revisions, IDs and API payloads.
5. Final confirmation exposed an intermittent mobile handoff focus defect: one requestAnimationFrame could run before the matching review child committed. The source now uses the mounted matching-ID child's readiness callback. Final focus checks pass for all four contexts.
6. The harness initially queried a changing `.last()` selector before the World projection arrived and matched intentionally bilingual fixture data when auditing English controls. The corrected harness waits for the actual Domain projection, pins the selected ID, and inspects control labels separately. The raw failed diagnostic remains under `002-confirm-final/`.

## Isolation and limitations

Runtime is **127.0.0.1:8792**, workspace `workspace.sai-ux-round2-mock`, scratch root `ui/node_modules/.cache/sai-ux-round2-runtime`, guarded by `SAI_REQUIRE_ISOLATED_ROOT=1`. Only MOCK provider configuration exists; ambient credential variables were removed and no credentials or Owner data were copied. Automatic growth, World formation, read-now and web search are disabled; existing explicitly synthetic records stay governable. The Guardian was not started. **No :8787 request, reset operation, or paid model generation occurred.**

Mobile evidence uses Edge Chromium emulation with actual touchscreen tap events. A physical handset, iOS Safari, browser chrome/soft keyboard and hardware safe areas were not available. QA blocked external font CSS and injected AdGuard resources; screenshots therefore use installed fallback font resolution. Raw source text and intentionally bilingual test names retain their original wording. Existing unrelated Self/reset UI was outside this ticket and was not changed or tested destructively.
