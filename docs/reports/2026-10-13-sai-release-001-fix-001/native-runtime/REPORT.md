> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-release-001-fix-001\`

# Native Runtime gate — PASS 21/21

SAI-UX-008-VERIFY-001 / SAI-RELEASE-001-FIX-001. Actual native Edge browser (Playwright channel msedge), real browser HTTP to guarded isolated Python Runtime8799, release Vite bound exclusively::1:5173. Native localhost browser status was checked before Settings actions and identified isolated8799. Backend CORS remained unchanged. Model routing was development MOCK only, scratch config had no paid providers, credential environment variables were removed. No chat, provider check, key write or research run was performed.

Verified: real browser CORS reads; initial state agrees with actual endpoints; acknowledged YouTube and search-permission saves; same-endpoint independent HTTP confirmation; actual Restart; bounded eventual process/browser recovery; both persisted settings after restart; real failed save after controlled runtime shutdown without optimistic value or false Saved; unknown state on reload during outage; process stopped/disconnected; Start from an observed closed runtime port; actual successful Runtime Read again; persisted values after browser reload; retry of previously failed setting after reconnect acknowledged and confirmed by actual HTTP. No page exceptions. All 21 assertions passed.

## Source-backed ACK diagnosis

Unchanged ui/vite.config.ts:173 probes the runtime port after900ms. In both native Start and Restart, actual response was {ok:false,runtime:{ok:false,detail:"spawned"},port:8799}. This is an early readiness observation, not a permanent startup failure. Unchanged RuntimeControl.tsx:59–75 probes actual /v1/status and /__sai/status on a4-second interval. Bounded observable browser polling (25-second deadline, no fixture or mocked success) then saw Process running / Connected, supported by actual dev status runtimeUp:true on8799. Persistence and follow-up retry confirm the actual process recovered. The prior gate incorrectly asserted every early ACK must be true; prior failed attempts remain preserved in the earlier release report folder.

Minor disclosed UI limitation: the false early ACK stores detail:"spawned" (RuntimeControl.tsx:95); successful later periodic probes do not clear it, so a residual diagnostic hint can remain below the correct Connected status. Screenshot03 shows this. It does not falsify the displayed process or connection state, and no source correction was required for these hard lifecycle/persistence gates. No backend, Vite, CORS or contract edits were made.

## Evidence and isolation

result.json contains all21checks and only path/method/port request logs. attempt-1-eighteen-pass.json preserves the initial successful lifecycle run before the explicit refresh/retry additions. Screenshots01–08 and native session videos preserve real UI; scratch-persisted-settings.json preserves the credential-free settings file. Only browser network blocking was installed (external origins and Owner ports); no response fulfillment, fixtures or API success interception occurred. Runtime outage used the actual guarded shutdown endpoint and is clearly a real unavailable service test.

Final cleanup terminated only owned Vite process trees, shut down only8799, and removed only exact owned OS-temp scratch roots after copying noncredential proof. Final port checks found no listener on8799 or::1:5173; result cleanupListeners reports false/false. Owner127.0.0.1:5173 and8787, original worktree, keys and personal data were untouched. No Git changes, commit or publication were performed by this verifier.
