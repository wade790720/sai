> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-12-sai-ux\`

# SAI-UX-003 — source handoff

2026-10-13, Asia/Taipei. Internal source verification only; browser evidence and final Executor Report belong to the root executor. This is not Done or FINAL PASS.

## Implemented

- Existing `RuntimeCircuit` defaults to a collapsed factual DOM summary. Before evidence arrives it says it is waiting for execution records, without inventing an active module or model request.
- Answer outcome, actual provider/model, real fallback, included context counts, and background status remain separate. Explicit empty input arrays permit narrow absence wording; missing fields remain unknown.
- Expanded layer 1 is a DOM timeline on desktop and mobile. Each native details row shows only recorded module/status/count/timing/sequence facts; the model row exposes ordered attempts, actual model names, and failure codes.
- The existing lazy 3D diagnostic is optional, desktop-only, and mounts only after explicit action with recorded steps. The DOM timeline remains available. Unknown/pending/skipped steps are neutral; unknown counts never become zero in either view.
- Mobile disclosure is nonmodal, opaque and bounded, with an always-visible close header and scrolling body. Escape returns focus to the summary. Main controls and timeline summaries have 44px targets.
- Source generations and captured-source checks prevent pending tick/load results from overwriting a later turn or resurrecting a cleared trace. Failed reads remain transport observations, never job failures; the one existing shared job poller exposes temporary read unavailability and stops at terminal status.
- Recorded first event sequence determines module order. Completed/restored partial history without a terminal event is unknown, without active animation. A provider selected event alone remains pending until a request started event exists.
- Background additions are candidate/other recorded items, never implied VERIFIED Knowledge. Explicit zero counts describe only recorded additions, not all possible World updates.

## Verified at source handoff

| Command | Result |
|---|---|
| `node ui/scripts/check-contextual-hud.mjs` | PASS, 110 assertions: actual projector/presentation, production hook under controlled asynchronous reads, two-subscriber shared job poller failure/recovery/terminal stop |
| `node ui/scripts/check-runtime-trace.mjs` | PASS, existing truthful projection/registry/research checks plus zero-vs-unknown, terminal missing read outcome, selection-vs-start, empty trace and recorded order |
| `node ui/node_modules/typescript/bin/tsc -b` (cwd ui) | PASS |
| oxlint on runtime files, shared job poller and both checks | PASS, no output/warnings |
| direct Vite production build to temporary `sai-ux003-build` | PASS, 41.40s; existing large-chunk warning. RuntimeCircuit3D remains a lazy 9.87kB gzip chunk |
| selected pytest: Runtime job query, UI i18n and attachment composer | First restricted-shell run: 26 PASS / 1 loopback WinError10013 failure. Exact isolated Runtime test rerun outside shell network restriction: 1 PASS in 6.20s. Pytest isolation and provider stripping remained active |
| `git diff --check` on owned tracked source | PASS; informational CRLF conversion warnings only |

The initial socket restriction failure is retained here rather than hidden. No tests used the owner Runtime on :8787. No backend, trust/governance, module registry, provider policy, dependency, reset, commit/push, canonical state/log, or Notion change was made by this executor.

## Browser QA handoff

Stable selectors: `data-testid=contextual-hud`, `hud-summary`, `hud-timeline`, `hud-close`, `hud-replay`, `hud-diagnostics`, `hud-diagnostic-view`, `hud-model-attempts`. Module inspection uses `details[data-module] > summary`; model attempts become visible when its model details row is opened.

Required browser follow-up: desktop/mobile zh-TW/en, keyboard/Escape/focus return, reduced motion, success/fallback/answer failure, background queue/run/success/failure, partial/missing history, zero vs unknown, failed read/recovery, and optional 3D truth parity. MOCK fixtures must be explicitly labelled; real Runtime evidence must come from the isolated process. No browser or product acceptance is claimed in this source report.

## Source review repair — refresh and terminal-only history

Root review found two material issues after the initial handoff: refreshing an expanded restored trace collapsed its panel and unmounted the focused Refresh button; a terminal-only trace with no module steps was labelled as waiting. Fixed by preserving disclosure state during fact refresh (and respecting a close made while that read is pending), prioritizing proven terminal outcome in the primary summary, and giving existing traces without steps a factual "No detailed step records available" expanded message. A new turn with no trace still waits neutrally for evidence.

Affected actual-hook regressions cover expanded refresh completion, close-during-refresh and newer-send invalidation. Formatter regressions cover terminal-only failed/succeeded/degraded outcomes and empty detailed history in both locales. Contextual HUD checks now PASS 162 assertions (+52 including translation assertions); runtime trace checks PASS; changed source lint remains clean; TypeScript recheck PASS. Refresh is a permanent expanded-panel action (`hud-refresh`), so recovery cannot remove its focused button with the unavailable banner. Only `circuit.noDetailedRecords` locale entries were added in this repair; root's `cognition.*` copy was preserved. Browser focus and terminal-only fixtures remain for independent re-verification.
