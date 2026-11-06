> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# SAI-UX-008 design adherence

Independent documenter inspection: 2026-10-13. **Adheres to the bounded Home/006 extension.** This documents Settings source and evidence; it grants neither Owner Product PASS nor Chief Architect FINAL PASS or Done. Keep the work in Review.

## Authority and method

Read AGENTS.md, the complete user attachment, pinned Settings surface brief and Impeccable `reference/document.md`; inspected current Settings, shared shell and incumbent styles, relevant canonical Settings/isolation contracts, baseline manifest and frozen Settings source. Compared the four modified Settings TSX files with `ui/node_modules/.cache/sai-premium-baseline/` and independently checked protected source against `baseline.json` hashes. This is an existing-world, code-led extension: absent PRODUCT.md/root DESIGN.md is intentional for this bounded workflow. This report does not create a replacement identity, global token authority or sidecar.

The source of truth remains SPEC and existing runtime contracts. Presentation changes include local navigation, translations, disclosure, modal focus, visible operation feedback and styling. Existing provider, model, quota, credential, permission and Runtime seams remain authoritative. The parent executor owns canonical state/log updates and validation; this documenter writes only this report.

## Inherited identity and surface adaptations

Settings now uses `SaiSurfaceShell`, which imports actual Home token/frame styles and renders the Home rail, topbar and language controls. Effective ground, Inter, warm text, violet cognition/focus, quiet hairlines and mobile dock therefore inherit incumbent code, including Home's overrides of older base tokens. Settings adds no font, shipping raster, decorative animation or new brand palette. Black backdrop/shadow is structural dialog depth; semantic confirmation/critical colors identify real operation states.

| Adaptation | Implemented behavior and boundary |
|---|---|
| Three familiar categories | General, Engines and Runtime retain `/settings?section=...`; top navigation is the primary direction. `?layout=sidebar` exposes the alternative composition, with mobile stacking. Category links return to the default composition; this comparison is not a persisted layout preference. |
| Common controls first | Language, YouTube auto-transcript and Web Search remain General's order. Divided rows replace the boxed card grid. Privacy/cost statements remain visible before action; service blockers move into Current availability disclosure. |
| Quiet but truthful state | Unknown preference has explicit copy and Read again instead of a false off switch. Confirmed preference changes only after existing API ACK; pending disables repeated action, success appears only after ACK, failure retains confirmed value. Provider enable keeps its pre-existing optimistic change plus rollback on failure; Saving makes that operation explicit. |
| Provider detail continuity | Existing provider/add drawers retain masked hints, password inputs and model controls. Modal naming, focus containment, initial control focus, reverse Tab and opener restoration are added by `useDialogFocus`; nested chooser Escape handles its own close before the dialog handler. Opening/closing does not add a persistence layer. |
| Progressive diagnostics | Router and Runtime details use existing disclosures; provider details retain advanced diagnostics. Actual model IDs, endpoint metadata and safe diagnostic strings remain data, not translated contracts. |
| Cross-device sizing | Scoped controls have 44px minimum height; drawer fields/picker trigger use 48px, mobile fields use 16px font. At 700px rows stack and mobile dock space comes from the shared shell. Drawer is bounded to `min(540px,100%)` and `100dvh` with internal scrolling. |
| Restrained response | Shared fast color/background transitions, pressed feedback and violet focus are inherited. Shared reduced-motion rules suppress animation, transition and smooth scrolling. Removed redundant page/drawer eyebrows do not change action or state logic. |

`settingsCopy.ts` translates incumbent Chinese presentation strings and new recovery/consequence text into English without changing backend codes or persisted payloads. Existing General locale keys are retained. A missing local translation returns the original text; this is not a promise that arbitrary provider error messages or user-entered quota labels are translated. Default tracked-quota label `免費額度` and exhausted-bar `0 remaining` remain inherited literals, including their original persistence semantics.

## Contract preservation verified in source

Independent hash comparison confirms **runtimeApi.ts, runtimeConnection.ts, statusLanguage.ts, calmUx.ts, settings.css and model-picker.css are byte-identical to baseline**. In the four TSX diffs, request/payload branches remain intact: transcript uses `runtimeSetReadNowSettings(!on)`, search uses `runtimeSetSearchPermission(!st.workspace_allowed)`, engine enable uses `runtimeProviderSettings(id,{enabled})`, key writes use the existing trimmed `asKeyPayload`/`runtimeSaveProviderKeys`, and model/quota writes use existing settings calls. Credential drafts stay local; no new localStorage/sessionStorage key persistence appears. Blank key still skips key mutation; successful key ACK clears its draft; configured hint stays masked; inputs remain password/autocomplete-off. Add-engine validation and Custom local adapter mapping remain unchanged.

Provider check and save can still invoke existing provider behavior and incur cost; disclosure states that before the action. Route/model classification and authoritative-versus-tracked quota predicates remain existing helpers. The missing active-card status fallback changes from AVAILABLE to UNKNOWN only in presentation, eliminating an unsupported success inference.

Runtime keeps its original 4000ms process and connection probes, original `/__sai/ensure` and `/__sai/restart` requests, reconnect transition and real `runtimeStatus()` probe after process ACK. A process ACK does not fabricate CONNECTED. Read again invokes the same existing read probes. No backend, route, key store, permission contract, workspace governance or runtime autostart policy is added here.

The supplied `evidence/preservation-result.json` records **467 passing checks** over its baseline inventory, retaining original protected bytes, original locale fields, CURRENT_STATE fields and exact append-only LOG prefix. This documenter independently verified the six protected transport/helper/style hashes above and reviewed request branches, rather than claiming to rerun all 467 checks or certify Owner live telemetry.

## Remaining inherited drift and limits

Original Settings and picker CSS remains imported intact. Prominent Settings geometry/ground is overridden locally; picker popup/detail states retain some incumbent treatment, including the original cyan `rgba(87,211,196,.45)` picker hover/open border. Some premium selectors (`sai-picker__menu`, `sai-picker__group-label`, nested search input) do not name the current picker DOM (`sai-picker__pop`, `sai-picker__group`, direct search input), so their declarations should not be cited as effective overrides. Actual rendered primary surfaces inherit Home; this refinement does not erase every older picker detail or establish a new global palette. No unrelated drift repair is attempted.

English General still carries necessary long cost/privacy explanation and therefore scrolls. Synthetic model/credential error text is not evidence of every real provider's safe error localization. The English key placeholder may truncate within the input, while the complete keep-current-key instruction is repeated before actions. Browser mobile emulation and scoped focus checks do not establish a physical handset or complete assistive-technology audit. Existing provider optimistic update and key/model save ordering remain unchanged; the added feedback does not make them transactional.

## Evidence and disposition boundaries

Read final `evidence/008-fixed/qa-results.json`: **180 checks, zero failures**, 45 in each desktop/mobile × zh-TW/en context. Its kind explicitly says Actual Edge, API MOCK, mobile emulation, no provider request/Owner Runtime. These supplied scripted checks cover category/context navigation, state visibility, original mutation payloads, masking/draft behavior, modal and chooser keyboard behavior, touch sizing, overflow and reduced motion. They prove the tested UI seams; they do not prove real provider connectivity.

Final evidence directory contains 48 recaptured PNGs and four nonempty raw WebM recordings. This documenter visually inspected `desktop-en-saved.png` and `mobile-zh-TW-advanced.png`: Web Search Saved is visibly framed alongside an unrelated earlier YouTube error; expanded provider diagnostic values are visibly framed on mobile. This is an explicit two-image sample, not independent inspection of all captures or playback of all videos. Eyebrow removal is confirmed in final source. Read the completed `008-fix-verdict.md`: **SHIP to Owner review**, **3/3 finish items resolved**, retaining the original independent **90/100** score. This is the separate reviewer's bounded fix verification, not a new whole-surface audit or universal no-defect assertion.

Read `evidence/008-isolated-runtime/result.json`: **21/21 supplied checks PASS**, distinguishing guarded real process Start/Restart and real HTTP read/write/restart persistence on scratch Runtime from MOCK-only model behavior. Requests use UI port 5188 and scratch Runtime 8798; no Owner 8787 appears in its request record, and no real provider check or credential mutation is reported. Native browser CORS leaves service reachability unconnected/reconnecting despite the process ACK. Consequently the evidence establishes real HTTP preference persistence and truthful process-versus-connection presentation, **not a successful native browser-to-runtime connected setting flow**. Scratch preferences were restored after the test.

This documenter did not rerun browser gates, detector, build, lint, pytest, provider probes or real Runtime. Executor/reviewer verification remains attributed to their records. Owner visual acceptance, final architecture acceptance, complete delivery and Notion synchronization remain separate steps; this report alone certifies none of them.

## Shared 007 recheck

Recomputed all 31 hashes in `007-design-adherence.md` after Settings changes: **30 equal; only generated docs.bundle.json differs**. All shared shell/styles, Home tokens/frame, App/index and Docs components/locales retain their earlier inspected bytes. Parsed comparison against frozen baseline finds bundle changes only in `state`, `log`, `log_counts` and `generated_at`, consistent with the parent executor's canonical execution metadata additions. SPEC, decisions, Handbook and other parsed bundle fields remain equal to baseline. The updated bundle is derived output, not a new document authority.

At the final documentation recheck, read completed `evidence/007-final-recordings/qa-results.json`: **178/178 PASS**, zero failed checks. This supersedes the failed intermediate `007-confirm` gate for final evidence; the failed intermediate record remains preserved. Re-read final 008 evidence: **180/180 PASS**. Recomputed this report's 19 source fingerprints: **19/19 equal** to the prior inspection, including the tracked generated bundle. Shared shell/styles and Docs source therefore retain the inspected bytes, and the supplied final browser regression gate supplies the separate behavioral evidence.

The parent executor reports completed CURRENT_STATE 008 metadata, append-only LOG tracking and generated Docs tracking, final 467-check preservation PASS, duration validation for all eight sprint videos, and visual validation of four actual-browser comparison files. These are attributed executor observations; this documenter's final recheck directly covers the two final gate JSON files, bounded fix verdict and 19 source hashes. Review and all previously stated real-runtime/mobile/acceptance limitations remain in force.

## Final inspected source fingerprint

SHA-256 values below freeze this inspection; source changes after this pass require applicable reinspection. These are source fingerprints, not runtime/Owner-data fingerprints.

| Source | SHA-256 |
|---|---|
| `ui/src/features/settings/ProviderKeysPage.tsx` | `099884e28af57e7a7904479d8d25245eaa888e6fede5d45b9fe73ebf33f7adf0` |
| `ui/src/features/settings/ProviderControl.tsx` | `99783460812a42bff8a7668d79d6bd448d7ca6061e2d9b83b0331e4406b67bbe` |
| `ui/src/features/settings/RuntimeControl.tsx` | `63aff5bcb5c258a7e63bbdc10a84df320862e8cffd25832f635c1f22bc31d061` |
| `ui/src/features/settings/ModelPicker.tsx` | `c20791e560992c037c918d91edade6383d5b42c6e3356b3ead9969b4ba89bf1f` |
| `ui/src/features/settings/premium-settings.css` | `aa6c34c8df6092fe33391ef7337a86bb2f62db1156695c1fbb6155123c0ffbc8` |
| `ui/src/features/settings/settingsCopy.ts` | `45fb511d7dd7bbd53c1f8ea9b9cbbc2d9686f00d340ea0e26a3465a8a454cd9c` |
| `ui/src/features/settings/useDialogFocus.ts` | `a95facb8182e2515e59d74c5e90ebf4278e740c7707d83497b5f9320f429b31d` |
| `ui/src/features/settings/settings.css` | `b4f5789377b68873304241a757ab3df78f54141a0ed26cb55a7a51516fb14530` |
| `ui/src/features/settings/model-picker.css` | `9c10b3c1130aa028e060cbbf760804973d4b37c1733f220c9b6df49d28e07a9a` |
| `ui/src/features/settings/statusLanguage.ts` | `045da3416c455e5fd217bea8395471658161cb8db26faf1466e97fdd5eb41138` |
| `ui/src/features/settings/calmUx.ts` | `2bbedbbdc7266120f5681264f214a4d3de16f4b36a6415d2fd6f1220e5d67a90` |
| `ui/src/lib/runtimeApi.ts` | `9972e96743329cdd88065fa9f06ba99b7568d17662cbc70a594d14591fdb948c` |
| `ui/src/lib/runtimeConnection.ts` | `cb8837816f620a6286a26330cbf93840729b0e0650f16e233b5a3e259bf11ff1` |
| `ui/src/components/SaiSurfaceShell.tsx` | `a6f040242135ef0fb64f7ea250a079ad09a465c73dffd6668f5d647c28a3cbdd` |
| `ui/src/components/surface-shell.css` | `55f1d74ff62547cebeff00b92fc439a83a619de8a35cb69bfe95864222552b40` |
| `ui/src/design/tokens.css` | `f4713fd3a58d821b6248c6240e6dc1a0d9f3d0c949692a58211f1eedb0e61a46` |
| `ui/src/features/home/home.css` | `2865ddf76520304ff7fe29fde476c2c4eda0ad2635ac7ca2399504b6bb6fd2b3` |
| `ui/src/features/home/homeUx.css` | `5853ca27808411362dcf18fe155be3e1385ef9ccde97cb6d71c427abeceeb9e7` |
| `ui/src/generated/docs.bundle.json` | `6d6b798a704f7daec2dc751b5405edfb5293ab39985a0f6b9bb5a012c8891941` |
