> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-release-001-fix-001\`

# Focused Runtime recovery addendum: PASS8/8

Following the full native 21/21 gate, the coordinator applied only setDetail(null) immediately after awaited runtimeStatus() succeeds in RuntimeControl.tsx. Source SHA256:00d0aa1a4a560482f65e9198d34d1750a9cda3f35668b0bbdb893f9c3bfa4ccc. The earlier fullgate/result/screenshots are preserved and were not overwritten.

Native Edge + actual unchanged backend isolated 8799, Vite ::1:5173, scratch root, credentials stripped, development MOCK only. No API fixtures or intercepted success. Focused gate reproduced actual Start ACK {ok:false,detail:spawned}. After the scratch server became reachable by the separate controller, it was shut down before a successful browser probe. The actual Read again probe failed: Disconnected and the existing spawned warning remained. A subsequent actual Start recovered through real browser /v1/status success, reached Connected, and cleared the stale alert and spawned text. This verifies successful probes clear the warning while failed probes preserve the unavailable warning/state. All 8 assertions passed; no native page exceptions.

01-unavailable-retains-warning.png shows the real failed probe; 02-recovered-warning-cleared.png shows a real recovery with no stale hint. result.json contains source hash, actual ACKs, checks and safe path/method/port logs. No backend/Vite/CORS/contract changes. Owned 8799 and ::1:5173 stopped; cleanupListeners:false/false; scratchRemoved:true. Owner servers, keys, personal data and original worktree untouched.
