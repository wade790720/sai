> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-12-sai-ux\`

# SAI-UX-003 Executor Report

Session 2026-10-12–13, Asia/Taipei. Executor implementation and internal verification: SUCCESS. Review only; Chief Architect independent review and Owner visual/product acceptance remain pending.

## Result and change rationale

The existing RuntimeCircuit is now a Contextual HUD with three disclosure levels: a calm factual summary by default, a readable DOM timeline on request, and the existing 3D diagnostic only after explicit action on a wide screen. Home remains the actual execution of one turn; /map remains structural architecture. No parallel Core, event model, backend transport or module registry was introduced.

The summary separates answer outcome, actual provider/model, context used and background work. Missing fields stay unknown. Explicit recorded zero counts permit narrow absence wording; zero recorded additions does not assert that every possible World update was absent. Background additions are candidates or other recorded items, never automatically verified Knowledge. Private prompts/context, response text and hidden model reasoning are not used to build the HUD.

Expanded native details rows expose recorded order, module outcome, counts, timings, model attempts and failure codes. A selected provider alone does not imply a model request began. Terminal or restored partial records do not leave a phantom active stage. The DOM remains available when optional 3D is opened, and unknown outcomes/counts remain unknown in both views. On mobile the readable nonmodal disclosure has a fixed close header and bounded scrolling body; diagnostics are not automatically imported or mounted.

Trace reads use captured-source/generation ownership. Late live ticks, restored history and refresh reads cannot overwrite a newer turn or resurrect cleared history. The existing shared background-job poller reports temporary read failure separately from the recorded job outcome. Ordinary answer status and background processing remain distinct.

## Changed files

- ui/src/features/runtime/RuntimeCircuit.tsx, RuntimeCircuit3D.tsx, runtimeCircuit.css, runtimeTrace.ts, useRuntimeCircuit.ts; new hudPresentation.ts.
- ui/src/features/home/useCognitionJobStatus.ts and the existing SaiHome mode callback: entering full reading mode closes the HUD disclosure.
- ui/src/locales/en/home.json and zh-TW/home.json: HUD text and neutral background-work text. A queued job no longer says the World is being updated, and a job failure no longer promises an automatic retry.
- ui/scripts/check-runtime-trace.mjs and new check-contextual-hud.mjs.
- docs/reports/2026-10-12-sai-ux evidence, reports and local gallery; targeted canonical state/log update and generated docs bundle at the mandatory completion gate.

No backend, provider policy, Knowledge/Source Trust, Personal World governance, SPEC, moduleRegistry, /map source, dependency or reset implementation change.

## Internal engineering verification

- Final source npm run build --ignore-scripts: PASS, TypeScript plus Vite production build. Source build completed in 14.03 seconds; existing large-chunk warning remains. Documentation is explicitly validated/bundled; Knowledge export prehooks are intentionally skipped to preserve the owner's generated Knowledge changes.
- Standalone TypeScript: PASS. Full UI oxlint: exit0, 19 existing warnings, no errors. Changed Runtime/HUD source lint is clean.
- check-contextual-hud.mjs: 162 assertions PASS using the actual projector, presentation, production hook with controlled stale-read races, and shared-poller read-failure/recovery/terminal-stop scenarios.
- check-runtime-trace.mjs: PASS, including unknown versus zero, recorded sequence and provider-selected versus started.
- Presence evidence labels: 10 cases PASS. Existing attachment, Personal Universe review UX and circuit geometry checks PASS.
- Selected isolated pytest gate: 26 PASS and one OS-restricted loopback failure; exact isolated retry PASS. Pytest's scratch-data/provider-key/network guards stayed enabled. Final tests/ui/test_ui_i18n.py rerun: 12 PASS. An initial wrong test path produced no tests and was corrected; that output is retained. Windows pyreadline cleanup warnings did not change the successful test exit.
- Final Home/HUD text, send and focus color checks: 32 PASS; lowest tested normal-text contrast 5.19:1. This is scoped token verification, not whole-application WCAG certification.
- Production Impeccable detector: exit0, no findings. git diff --check: PASS with informational Windows line-ending notices.
- Prior dirty-work preservation: six checks PASS; original backend/reset test/generated Knowledge bytes, previous log prefixes and previous state values remain intact.

## Browser evidence

All 518 grouped checks PASS; error and /map gates below also pass.

- HUD truth fixtures: 24 desktop/mobile cases, 261 checks, explicit MOCK API events/jobs; no provider calls or durable fixture writes.
- Targeted review repairs: 10 cases, 111 checks, including terminal-only outcomes, missing detailed records, background truth copy and Refresh DOM identity/focus through failed read and recovery.
- UI regression matrix: 86 checks in desktop/mobile zh-TW/en and reduced motion. IME, Enter/Shift+Enter/touch newline, attachment upload/remove, Research toggle, compact/expanded/full modes, preserved Core Canvas and saved-thread resume remain operational.
- Actual saved Groq HUD inspection: 48 checks across desktop/mobile × zh-TW/en, default/expanded timeline, model details, recorded replay, optional desktop 3D and reduced motion. No additional model calls.
- Actual new Groq send: 12 checks. Run run_4e942678bf20 / thread thr_2d0e6dcfc352 used Groq openai/gpt-oss-120b without development fallback. All 10 response-event IDs match the Runtime's persisted per-run records. UI module/outcome/count/model facts match the actual events and background-job metadata.
- Definite HTTP400 refusal and unknown/offline transport fixtures pass desktop en/mobile zh-TW. Drafts are retained, refusal and uncertain delivery are distinguished, and neither becomes Answered.
- /map desktop/mobile: 23 modules, 22 standalone chips, one nested Sources module; live overlay off and structural explanation intact. Registry and /map source were not edited.
- Keyboard native disclosures, visible focus, Escape and return to summary, refresh focus retention, DOM region/live-announcement semantics, mobile readability and reduced-motion alternatives were verified. Mobile evidence is Chromium/Edge emulation with synthesized touch; physical handset and screen-reader audio testing are not claimed.

## Review package and recordings

Local gallery: http://127.0.0.1:8793/. Functional isolated UI: http://127.0.0.1:5173/.

The gallery retains original Home baselines, selected A/B comparisons, new Idle/Working/Answered Home, HUD default/expanded/model detail/optional diagnostics, desktop/mobile and bilingual/reduced-motion captures. Every frame has ACTUAL, MOCK/FIXTURE, STATIC or UNKNOWN provenance. Missing combinations are stated explicitly rather than filled with unrelated images. Raw clips from failed harness navigation remain separate from featured verified recordings.

Evidence: evidence/003-browser-evidence-summary.json, 003-source-checks.json, 003-root-checks.json, 003-behavior-checks.json, 003-static-checks.json, 003-contrast-results.json, preservation-result.json and ux003-fixtures/, ux003-live/, ux003-mock/, ux003-error-fixture/, ux003-offline-fixture/, ux003-map-regression/.

Featured verified VP8 recordings at 1440×1000, 25fps:
- evidence/003-live-interaction.webm — 20.76s, actual synthetic Groq send.
- evidence/003-hud-review-interaction.webm — 6.96s, saved actual run disclosure/model detail/optional 3D/replay, zero new model calls.
- evidence/002-live-interaction.webm — retained prior two-turn acceptance evidence.

## Repairs and risks

Initial source review found refresh collapsing the panel, then a focused Refresh control disappearing when its conditional unavailable banner cleared. Refresh now preserves disclosure, remains mounted in the permanent action row, respects a manual close during the read and is invalidated by a newer send. Actual hook and browser DOM-identity/focus checks pass.

Terminal-only records initially showed waiting despite a proven outcome. Primary summary now prioritizes recorded success/degradation/failure; absent detailed steps get an explicit unavailable-detail message. Empty new runs retain neutral waiting. Unknown counts/outcomes, background completion versus answer failure and candidate-versus-verified wording were repaired and reverified. Failure outputs, initial OS socket restrictions and harness repair history remain available.

Existing unrelated lint warnings and large bundles remain. Optional diagnostics retain their existing richer visual style and cost, but are lazy, explicit, desktop-only and removable; the ordinary HUD stays readable. Real failover, paid background growth, verified Knowledge creation, physical-device behavior and screen-reader audio are not claimed: those lifecycle/error projections use clearly labelled fixtures. Existing Research support and its contracts were preserved; stale architectural prose must be reviewed independently rather than silently changing SPEC.

## Isolation, rollback and mandatory stop

Actual verification used only scratch Runtime :8791 with SAI_REQUIRE_ISOLATED_ROOT=1 and workspace label workspace.2026-10-12-sai-ux-isolated. Background model work, vision and external read work were disabled; locally recorded job phases/counts remain observable. User explicitly authorized Groq + Qwen after the earlier ambiguous approval was rejected before execution. Total actual generation attempts: 3 of maximum5, all Groq, at most256 output tokens each; Qwen was not needed. No personal material/media or credentials entered the reports or provider test prompts.

Owner :8787 requests0. No personal-data reset/deletion, commit, push, external integrations or later UX stages. Source rollback is limited to this sprint's UI changes/new helpers; retain original dirty files and never rewrite canonical LOG history. Append a rollback record and regenerate docs after any later approved state correction.

The completion gate updates CURRENT_STATE, appends SAI-UX-003 via scripts/devlog.py, validates canonical docs and rebuilds their bundle, followed by the final production build and Notion readback. The gate evidence file records those results. SAI-UX-001/002/003 may enter Review only. Stop here for Chief Architect independent review and Owner visual/product acceptance. WORLD-UI-002, SAI-UX-005 and SAI-UX-004 were not executed.

## Final handoff gate — 2026-10-13

CURRENT_STATE updated, SAI-UX-003 devlog appended, canonical validation PASS and docs bundle regenerated. Post-canonical TypeScript/Vite build PASS (1.84s Vite build). Final preservation checks PASS; all three full Notion reports read back with Review and original Parent Task. The standalone review gallery passed 44 desktop/mobile filter, before/after media, report-link and video checks with no page error. Four local AdGuard injection attempts were blocked by the test's loopback allowlist; no security settings were changed. Earlier Python report-server resets/stalls and lazy-image harness failures are retained. The active gallery uses the scoped Node HTTP server :8793. The in-app browser's generated data error page was blocked by URL policy and was not bypassed; verified HTTP/local artifacts and Edge proofs are provided. See evidence/003-completion-gate.json and review-gallery-browser-result.json. Total provider attempts remain3/5. STOP at003 Review.
