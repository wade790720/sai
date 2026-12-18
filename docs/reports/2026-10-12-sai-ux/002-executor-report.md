> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-12-sai-ux\`

# SAI-UX-002 Executor Report

Session started 2026-10-12 (Asia/Taipei). Executor internal verification; Chief Architect and Owner product acceptance pending.

## Outcome and files

Implemented the selected A composition in the existing Home. Core, invitation and input share one area of attention; local graphite/off-white tokens improve readable contrast without restyling other lenses. Mobile navigation moves to the bottom so the writing area gets the full screen width. The composer has a full-width 16px writing row and a separate tools row. Attachments, Research, delivery/idempotency, citations and thread behavior remain in the existing implementations. Compact/expanded/full retain the same mounted Core and shared conversation renderer. Home has the existing zh-TW/en language control.

Changed files: `ui/src/features/home/{SaiHome,SaiPresence,SaiCore,ConversationComposer,ConversationSurface,ConversationStream}.tsx`, `attachments/AttachmentTray.tsx`, `coreStateParams.ts`, new `homeUx.css`, new `presenceLabel.ts`, both `locales/*/home.json`, and `ui/scripts/check-presence-label.mjs`. No backend contract, provider policy, Knowledge/Source Trust, Personal World governance, module registry or dependency change.

Core remains non-anthropomorphic. Composer focus changes existing material parameters subtly. The idle rim/halo are quieter. Idle and reduced-motion render on demand; full reading mode and hidden tabs stop rendering while retaining the Canvas. Before the first execution event, the status says it is sending and waiting for records. Completed/failed/unknown labels come from the newest matching trace and delivery state; an old assistant row cannot turn a newer failed send into "Answered." Ordinary replies do not invoke the outcome-capture semantic state or claim growth.

## Internal checks

- TypeScript: standalone `node node_modules/typescript/bin/tsc -b`, exit 0 after repairs.
- Vite production build on final 002 source: exit 0. Existing large chunk warnings retained. Generated Knowledge prehooks not run because Knowledge is unchanged; canonical docs bundle is regenerated separately at the completion gate.
- Home lint: exit0; existing Fast Refresh/export and thread-refresh effect warnings, no errors.
- `check-presence-label.mjs`: 10 behavioral cases PASS, including failed response, unknown delivery, old trace, missing records and pre-event sending.
- `npm run check:attachments` and `npm run check:review-ux`: PASS.
- Targeted pytest `test_ui_i18n.py`, `test_attachment_composer_003d.py`, `test_phase2_conversation.py`: 40/40 PASS with isolation guards enabled.
- Home locale key parity: true. `git diff --check`: no whitespace defects; pre-existing Windows line-ending notices are informational.
- `evidence/ux002-mock/browser-qa-results.json`: 86/86 browser checks in zh-TW/en × desktop/mobile plus reduced motion. Screenshots/recordings are explicitly MOCK and use an actual isolated Runtime with the mock provider selected by the test harness. Checks include IME, Enter/Shift+Enter/touch newline, upload/remove, Research toggle, modes, same Canvas and restored thread.
- `evidence/ux002-live/live-browser-results.json`: 17/17 checks, two actual Groq responses (`openai/gpt-oss-120b`), matching durable Runtime Events, same Canvas, two-turn continuity after reload and the saved thread in both locales and viewport sizes. Run IDs: `run_793390392f7f`, `run_5963f9b46adb`. These are synthetic text, not personal material. Two of the Owner-authorized maximum five cloud attempts used. No Qwen call.
- Responsive supplemental inspection: 1440×1000, 390×844, 375×667 and 844×390 in both locales; eight cases pass after one batch of repairs. All visible controls measure at least 44×44, no horizontal overflow or content clipped above the scroll origin. Saved real thread reopened without another model call. The run also checked the language control and focus feedback.

## Evidence and repairs

Before: `evidence/before-desktop-zh-TW.png`, `before-mobile-zh-TW.png`, and the reduced/bilingual baseline. After: `evidence/ux002-live/`, `ux002-mock/`, and final refreshed `ux002-final/`. Idle, focus/multiline, Working, Answered, compact/expanded/full, attachments, resume, desktop/mobile and reduced-motion captures are retained, with local WebM recordings. Error/unknown delivery evidence is recorded by the targeted error gate before003 begins.

The repairs, in order:

1. Initial Core implementation used a nonexistent Three Color distance method; TypeScript and the open HMR browser exposed it. Replaced it with channel differences. A stale HMR closure flooded the development server; only this session's Vite was restarted and the in-app page reloaded. Final browser checks have no page/console errors.
2. Initial presence shortcut looked for any assistant row. Internal review caught false "Answered" after a newer failure. Replaced it with the evidence-based helper and regression cases.
3. Initial hit targets measured 36–40px or met height only. Repaired both dimensions for primary controls.
4. Supplemental short/landscape checks found centered overflow clipping above the scroll origin. Repaired safe centering, short-screen Core sizing and a reversible landscape composition; rechecked only affected geometry.
5. Initial browser load used network-idle against ongoing status polling and timed out before any model send. Harness now waits for the actual visible composer. Failure outputs remain beside successful results.
6. The runtime response type permits a null run ID; the helper's type was corrected and standalone TypeScript rerun passed.

## Isolation and limitations

UI `http://127.0.0.1:5173/` → scratch Runtime `http://127.0.0.1:8791`. Root is `ui/node_modules/.cache/2026-10-12-sai-ux-runtime`, protected by `SAI_REQUIRE_ISOLATED_ROOT=1`. Existing per-runtime workspace-label override is `workspace.2026-10-12-sai-ux-isolated`; this is filesystem isolation, not a new Workspace registry/account/runtime implementation. Growth/World/vision/read-now model work is disabled in scratch. Model keys stay in process memory; no env copy, secret log, private-data/media egress, reset, :8787 request, commit or push.

Mobile verification uses Edge/Chromium device emulation; no physical handset or screen-reader audio session is claimed. DOM semantics, accessible names, focus, keyboard and reduced-motion behavior were inspected. SAI-UX-003 owns remaining HUD truth/disclosure changes; 002 did not replace RuntimeCircuit. Existing large bundles and unrelated lint warnings remain. Source rollback is limited to this session's UI changes; the initial UI files were clean at the recorded HEAD, while earlier dirty backend/docs/generated work must be retained and LOG remains append-only.

## Review boundary

Executor engineering/UX gate allows 003 only after required error/unknown browser checks and canonical completion sequence. This report is not Chief Architect review, Owner visual acceptance, Done or FINAL PASS. Stop the autonomous sprint after 003; do not begin WORLD-UI-002, SAI-UX-005 or 004.

## Final002 gate

Required error gates passed in desktop en and mobile zh-TW: actual scratch Runtime HTTP 400 before any provider call, plus explicitly labeled MOCK network-abort/unknown-delivery fixtures. Drafts stay available and labels never say Answered. See `evidence/ux002-error-fixture/error-fixture-results.json` and `evidence/ux002-offline-fixture/`. Generic non-attachment refusal copy now describes a refused request rather than an upload failure; template punctuation was normalized. Bounded internal re-review confirmed the earlier three code findings were resolved. All required 002 gates permit 003 after canonical update/log/validation. Status: Review; Executor SUCCESS, independent acceptance pending.
