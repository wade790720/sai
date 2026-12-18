> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# SAI-UX-008: Executor Report

2026-10-13 · **Review** · independent full review **90/100**, subsequent bounded fix verdict **ship**. All three requested finish items were scored resolved. This is Settings UI/UX; no Owner Product PASS / Chief Architect FINAL PASS / Done. **STOP at SAI-UX-008.** No SAI-UX-004 or functional-engineering phase was started.

## Baseline, boundaries and design choice

007 independently passed 88.10 before 008 began. Same local/published branch `codex/sai-core-contextual-hud`, HEAD `9dd0e8ea14a981fe5299ffa3efbd3b8a2a7f39ef`; no commit/push/merge. The 482-file baseline and preserved dirty worktree are shared with 007. Authority is AGENTS/SPEC v0.3 and the current Notion tickets. Home and the Owner-accepted 006 Knowledge use the same dark field, typography, hairline and violet selection language.

Before, Settings had a second cyan sidebar identity, boxed General controls, small targets, unknown permission coerced to false, hardcoded Chinese engine/runtime UI and drawers without complete focus containment. Backend/key storage and Runtime process-versus-connection logic already existed and were retained.

**A, selected for `/settings`.** Three compact categories above a task heading; common General controls first; engine rows and separate Runtime truths; advanced diagnostics disclosed on demand. This matches the existing Home rail without a second permanent sidebar. **B, `/settings?layout=sidebar`.** Same brand, local category column on desktop, stacked navigation on mobile. It is a working layout comparison, not a saved preference; category links retain the original URLs and return to default A. B gives frequent settings users a persistent column but takes mobile and reading width it does not need. Both four-context layouts are captured. No new setting was added.

## Delivered behavior and truth

General keeps language, YouTube auto-transcript and Web Search permission. A not-yet-read setting shows **Unknown + Read again** instead of a switch with `aria-checked=false`. Confirmed switches keep their acknowledged state during General saves, disable repeat action and announce Saving. Only the original API response acknowledges Saved. Failure retains confirmed value, uses an alert and supplies a Runtime-check/retry step. The existing engine toggle's optimistic mutation and rollback behavior is preserved; its pending label says Saving, and failed saves restore the original state.

Privacy, third-party query retention, local budget and possible API costs appear before permission/action controls. Permission does not launch a search. Provider testing/model saving warnings precede those actions; all paid-looking test actions in this sprint use **MOCK browser responses only**.

Provider Drawer, add-engine workflow, model chooser, masked configured-key hint, password/autocomplete-off input, blank-key behavior, quota defaults and original API payloads remain. No key enters URL/local/session storage or evidence logs. Synthetic key tests record field names only. Existing ACK clears the key draft. Modal semantics, Tab containment, Escape, nested chooser Escape and return focus preserve the opener. Advanced diagnostics retain source/model IDs and known provenance instead of inventing quota or health. Missing summary health now stays UNKNOWN rather than defaulting to AVAILABLE.

Runtime separately displays process existence and browser reachability. Existing polling/start/restart/API/state machine are unchanged. A process ACK cannot set Connected; retry rereads actual status. Existing status/model pure helpers stay untouched; locale translation is applied at the UI boundary. General/backend storage and permission logic were not replaced.

Home rail/topbar/mobile dock, divided rows, typography and inherited semantic tokens unify the presentation. Minimum 44px major controls, visible focus and reduced-motion overrides are retained. A small English placeholder truncates in its input, but its complete keep-current-key meaning is visible in the consequence paragraph.

## Independent six-dimension score

Final numbers are the fresh reviewer's full-review score; the bounded fix verdict resolved its three findings without claiming a new broader review or inflating the score. Baseline below is the executor's retrospective heuristic estimate from original captures/source, not formal research or an independently replayed baseline.

| Dimension | Weight | Baseline estimate | Final independent | Evidence |
|---|---:|---:|---:|---|
| Information architecture / cognitive load | 25 | 14 | 23 | Three categories, common controls and on-demand diagnostics |
| Efficiency / context continuity | 20 | 12 | 18 | Original routes, Back/Forward, chooser, focus containment/return |
| Micro-interactions / state feedback | 20 | 11 | 19 | Pending/ACK/error/rollback/unknown; process versus connection |
| Brand / refinement | 15 | 7 | 12 | Home frame, violet controls, quiet rows; redundant eyebrows removed |
| Accessibility / resilience | 15 | 8 | 14 | Actual 1440/390 zh/en, named controls, keyboard, reduced motion |
| Emotional detail | 5 | 2 | 4 | Pre-action consequences, truthful state, direct recovery |
| **Total** | **100** | **54** | **90** | **Meets ≥85 internal threshold; not formal user research** |

Full review: `008-finish-review.md` (historical FIX + RECAPTURE). Final targeted verdict: `008-fix-verdict.md` (**ship, all 3 resolved**). Source adherence and 19 fingerprints: `008-design-adherence.md`. The reviewer opened each of the 48 original gate images plus the baseline, Home and Knowledge comparisons, then inspected four corrected state frames, two representative captures and targeted source. No scoped safety or functional defect was found in that review.

## Tests and real/Mock separation

| Check | Actual result / scope |
|---|---|
| Four-context Settings gate | **180/180 PASS**, 45 each; actual Edge UI, API MOCK |
| Post-review corrected gate + recordings | **180/180 PASS**, `evidence/008-fixed/qa-results.json` |
| Existing provider/settings regressions | **54 PASS**, original test-isolation guards retained |
| Existing i18n regression | **12 PASS** in 007; bilingual Settings interface also source/browser reviewed |
| TypeScript / production build | PASS; implementation build 2.09s; final build including execution metadata 18.93s; existing large-chunk advisory |
| Scoped Settings Oxlint | Exit 0, no errors; six inherited warnings recorded, not claimed warning-free |
| Guarded scratch Runtime | **21 PASS**, real Start/Restart and real HTTP preference persistence/restart survival |
| Source/Owner preservation | **467 PASS**, original authority/server/API/reachability/Home/Knowledge/pure helper bytes |
| Docs final replay | **178 PASS** after Settings shell adoption |
| Detector | One 008 run, `[]`; not rerun after reviewer corrections |
| Canonical completion | CURRENT_STATE additive tracking, append-only devlog, validate_docs PASS, Docs bundle generated |

Browser task families cover General discovery/toggles/reload, permission-only search, provider configured/missing/disabled/unknown states, model/key/advanced drawers, masked synthetic key and unchanged request fields, normal/pending/failed saves, rollback/retry, Runtime truth, category Back/Forward, unknown/unavailable recovery and reduced motion. No real key was typed, captured or sent to a provider. Discovery timing is scripted, not a human efficiency study.

Real Runtime testing used only new scratch root `ui/node_modules/.cache/premium-runtime-008`, Vite **5188**, Runtime **8798**, workspace `workspace.premium-ui-mock`, `SAI_REQUIRE_ISOLATED_ROOT=1`, environment keys removed, **MOCK-only model config**, growth/world/intake/read-now/search execution disabled. The original guarded UI Start/Restart operated that real process. Direct HTTP confirmed that transcript and search permissions were stored and survived a real restart; scratch preferences were restored afterward. This did not run transcription/search or call a model.

**Native browser limitation.** The existing backend CORS accepts 5173, not the separate 5188 test UI. So the native isolated UI shows running + unconnected/reconnecting, which is correct. Direct HTTP persistence and MOCK browser state/interaction tests are separate evidence; there was no CORS bypass, fake Connected, backend rule change or end-to-end real-provider claim. Owner **:8787** and personal data were never used by these test harnesses.

## Failures, repairs and safeguards

The first pytest run had 10 failures and 44 passes, from sandbox temp replace and network limits plus one legacy static URL expectation. Workspace scratch basetemp resolved replacement failures; retaining the original category link fixed its static contract. The remaining loopback restrictions required authorized unsandboxed test execution, still with repository isolation guards; all 54 passed. The first Edge launch hit the same sandbox temp access limit; authorized local MOCK-only execution succeeded. The first browser QA had an ambiguous region/button selector; after the test selector was fixed, 180 passed. A TypeScript parser error from the copy transformation was fixed before the build passed.

First bounded visual inspection found crowded usage links and leftover row-box borders; fixed those and localized cognition backgrounds, then confirmed. The fresh reviewer required only three finish items: remove redundant page/drawer heading labels, visibly frame desktop Saved, and scroll mobile Advanced to show real diagnostic values. All were fixed in one bounded batch; original review and final verdict remain separate.

Standard `npm run build` prebuild regenerated Knowledge's timestamp. Automatic approval review rejected a direct cached overwrite because of potential Owner-change loss. Read-only evidence proved the cache exactly matched the pre-sprint Owner SHA-256 and parsed current content differed **only** at this build's `generated_at`; a guarded exact-hash/equality restore succeeded. The original Knowledge bytes are verified as kept. Subsequent builds invoked TypeScript/Vite directly to avoid regenerating it. No Owner source restoration was inferred from chat alone.

Scoped lint inherits ModelPicker's mixed component/helper export warning and five effects synchronizing existing server/draft state. They are reported rather than suppressed or redesigned because state/key handling changes are outside this sprint. Existing quota literals and picker semantic styling drift remain documented. No additional capabilities or backend fixes were made for aesthetics.

## Evidence and recording

All four locale/device before/after pairs, 48 state screenshots, both layouts and four actual four-page browser comparisons are retained. Corrected frames and final QA: `evidence/008-fixed/`. UI frames are actual browser captures; four-page comparison is one browser window with live iframes, not an image montage. Knowledge comparison uses its explicitly MOCK visual scenario.

Four complete untrimmed MP4s: `008-complete-{desktop,mobile}-{zh-TW,en}.mp4`, 25.84–31.28 seconds. Raw WebM retained. ffprobe verified 1440×1000 or 390×844 and equal durations within 0.15s; each is under 20MiB. `video-index.json` maps files. Videos show actual scripted operations, with readable capture pauses only in the QA script, no artificial product delay. Test responses remain visibly MOCK. A separate native Runtime screenshot and result show the real scratch-process behavior and the CORS limitation.

Limits: mobile emulation/no physical phone or full assistive-technology audit; no formal usability study; real-provider connectivity/cost not verified; inherited helper/status prose and quota default storage remain original. The two source HTML references were unavailable and were not used as brand authority. Final scores describe the bounded internal presentation review, not production deployment approval.

## Files and rollback

Modified `ui/src/features/settings/{ProviderKeysPage.tsx,ProviderControl.tsx,RuntimeControl.tsx,ModelPicker.tsx}`; new `premium-settings.css`, `settingsCopy.ts`, `useDialogFocus.ts`; adopted the shared Home presentation shell from 007. Original `settings.css`, `model-picker.css`, `statusLanguage.ts`, `calmUx.ts`, `runtimeApi.ts`, `runtimeConnection.ts`, backend/settings stores and governance contracts are unchanged. Complete inventory/preservation proofs are in baseline.json and `evidence/preservation-result.json`.

Roll back only this sprint's UI hunks and new files against the exact pre-sprint backup after saving later changes. Do not reset/check out the dirty worktree, rewrite LOG, overwrite Owner server/reset/state changes, reset data or regenerate Knowledge unnecessarily. No automatic rollback, commit/push/merge or Owner Runtime action.

## Handoff and stop

Local Settings: `http://127.0.0.1:5173/settings`; evidence gallery: `http://127.0.0.1:8797/`. Each ticket receives its own complete report, scores, source/QA evidence, actual screenshots and four complete recordings via Notion attachments. Keep both **Review**. **Execution stops after SAI-UX-008** for Chief Architect's independent review and Owner's visual/product acceptance; no next phase is authorized by this report.
