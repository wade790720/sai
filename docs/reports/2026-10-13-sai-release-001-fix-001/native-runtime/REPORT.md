> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-release-001-fix-001\`

# Native Runtime gate: PASS 21/21

SAI-UX-008-VERIFY-001 / SAI-RELEASE-001-FIX-001. Native Edge (Playwright channel msedge) sent real HTTP to a guarded, isolated Python runtime on 8799. The release Vite bound only to ::1:5173. Before the Settings actions, the browser's localhost status showed the isolated runtime on 8799. Backend CORS stayed unchanged. Model routing used the development MOCK only, the scratch config had no paid providers, and the credential environment variables were removed. The run made no chat, provider check, key write or research call.

Verified: real browser CORS reads; initial state agrees with actual endpoints; acknowledged YouTube and search-permission saves; same-endpoint independent HTTP confirmation; actual Restart; bounded eventual process/browser recovery; both persisted settings after restart; real failed save after controlled runtime shutdown without optimistic value or false Saved; unknown state on reload during outage; process stopped/disconnected; Start from an observed closed runtime port; actual successful Runtime Read again; persisted values after browser reload; retry of previously failed setting after reconnect acknowledged and confirmed by actual HTTP. No page exceptions. All 21 assertions passed.

## Source-backed ACK diagnosis

Unchanged ui/vite.config.ts:173 probes the runtime port after 900 ms. In both native Start and Restart, the response was {ok:false,runtime:{ok:false,detail:"spawned"},port:8799}. That is an early readiness reading, not a permanent startup failure. Unchanged RuntimeControl.tsx:59–75 probes /v1/status and /__sai/status every 4 seconds. Browser polling with a 25-second deadline (no fixture or mocked success) then saw Process running / Connected, and the dev status reported runtimeUp:true on 8799. Persistence and the follow-up retry confirm the process recovered. The prior gate incorrectly asserted every early ACK must be true; prior failed attempts remain preserved in the earlier release report folder.

One minor UI limitation remains. The false early ACK stores detail:"spawned" (RuntimeControl.tsx:95), and later successful probes do not clear it, so a stale diagnostic hint can stay below the correct Connected status. Screenshot 03 shows this. It does not falsify the displayed process or connection state, and no source correction was required for these hard lifecycle/persistence gates. No backend, Vite, CORS or contract edits were made.

## Evidence and isolation

result.json contains all 21 checks and request logs with only path, method and port. attempt-1-eighteen-pass.json keeps the first successful lifecycle run, from before the refresh/retry checks were added. Screenshots 01–08 and the native session videos show the real UI; scratch-persisted-settings.json keeps the credential-free settings file. The only network interception was browser blocking of external origins and Owner ports, with no response fulfillment, fixtures or faked API success. The outage used the real guarded shutdown endpoint, so it tested a real unavailable service.

Cleanup stopped only the Vite process trees this run owned, shut down only 8799, and removed only the exact OS-temp scratch roots it owned, after copying the credential-free proof. The final port checks found no listener on 8799 or ::1:5173; result cleanupListeners reports false/false. The Owner's 127.0.0.1:5173 and 8787, the original worktree, keys and personal data were untouched. This verifier made no Git change, commit or publication.
