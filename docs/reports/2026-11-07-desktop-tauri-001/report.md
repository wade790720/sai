# DESKTOP-TAURI-001 delivery report

The Owner can open Sai as one Windows application while keeping the existing local Python runtime and browser access. The shell attaches to a valid runtime or owns only the direct child it starts.

Implementation adds a Tauri 2 shell, versioned launch.json, packaged UI, visible local errors, single-instance focus, authenticated shutdown and retained-child fallback. SAI_DESKTOP_CONFIG replaces the complete configuration. Installed defaults reference C:/Users/Wade_TPE/Documents/Sai, not the build worktree. SAI_UI_DIST selects packaged UI without changing the normal repository default.

The desktop contract is SPEC 0.38 / ADR-111 after concurrent main PR #84 consumed SPEC 0.37 / ADR-110. The public installer-v1-5 milestone remains future because bundled Python and second-person distribution are outside this Owner-only ticket. Only the permitted architecture current-status sentence changed.

## Verification provenance

- Initial implementation local run desktop-cargo-test-final.log passed 12 Rust tests. These use real MOCK Python helper children and isolated ephemeral ports, not the full Sai runtime.
- Initial quick Python run desktop-pytest-quick.log passed 681, skipped 1, deselected 3891 in 293.87 seconds before concurrent main synchronization.
- Actual installed full-Sai isolated acceptance first exposed nullable git_commit/spec_version metadata. The boundary now accepts null metadata while still requiring positive PID, matching port, started_at and workspace_id. The actual-process fixture emits null and its 12 tests passed again in desktop-cargo-test-native-fix.log.
- Independent source review found cleanup retry could consume the close signal and then wait for a second close. Cleanup now reports the consumed close so the worker finishes the accepted close.
- The pinned single-instance dependency is 2.5.5. Its actual Windows source retries the first target window and unconditionally exits a second instance on mutex contention. Manifest minimum now records 2.5.5.
- Native first-run modal exceeded the 1200x800 default window height. The modal now has viewport-bounded vertical scrolling. No onboarding semantics changed.
- Comment review found zero deletions, MUST KILL flags, HOLDs or suppressions. Cargo.lock generated headers retained.

## Safety and limits

All runtime/app verification uses explicit scratch roots, --mock and ports 19451-19454. Owner port 8787 was never probed, stopped or restarted. No real data or dotenv files were changed. No live model call or public-distribution acceptance is claimed. Forced shell termination or native crash has no child-cleanup guarantee. The installer is unsigned and requires existing local Python/dependencies plus the configured stable checkout.

The unrelated UI shipping CI isolation teardown flake remains tracked at https://github.com/wade790720/sai/issues/83.

## Final local acceptance

The delivered installer is Sai_0.1.0_x64-setup.exe, 2,732,742 bytes, SHA256 4AC6E9D8A9CC351477FB0C3A554E7278F1A076956E07559152FCD367FC087128. The installed executable SHA256 is 3A091A463825CC5F11F8878F44ED2143EE83C27AD8D32B3275FD99E92F62B1E1. Silent installation exited 0.

The final local Rust run desktop-cargo-test-reviewed.log passed 12 tests. The synchronized-main Python run desktop-pytest-quick-synced.log passed 695, skipped 1, deselected 3790 in 292.87 seconds. Vite production build and unsigned NSIS build succeeded in desktop-ui-build-reviewed.log and desktop-installer-build-reviewed.log.

Final installed-app acceptance used owned port 19451 / Python PID 27420 and attached port 19452 / Python PID 42740. Today rendered in both actual native windows. A second launch left one native window; closing the owned application removed PID 27420 and its HTTP listener. Closing the attached application left PID 42740 and its unchanged status response alive. The browser rendered the same Today and runtime PID 42740. No model call was made.

During these runs, checkout ui/dist was moved to a checked sibling path and was absent. Both native Today and browser HTTP 200 still worked using installed ui resources. The checkout directory was restored afterward. The final native first-run modal displayed a reachable Start control within the default 1200x800 window. Missing Python and an occupied non-Sai listener produced actionable native errors; closing the latter left its HTTP server responding 200. Scratch helper sessions were explicitly stopped afterward.

Screenshots are in outputs/desktop-evidence. Supporting status JSON, browser parity JSON and configs are in task work/desktop-native. These evidence artifacts and scratch scripts are not committed into the source repository. Final independent revision review and CI are pending at this report checkpoint.

## 測試指引

1. Install the unsigned Windows NSIS artifact. Keep local Python and the stable Sai repository available.
2. For safe verification, select a complete SAI_DESKTOP_CONFIG with a scratch sai_root, non-8787 port and --mock. Set SAI_REQUIRE_ISOLATED_ROOT=1 and SAI_REAL_ROOT to the real repository. Never test the default configuration against the Owner runtime.
3. Launch Sai. Finish optional first-run setup and confirm Today. Open the same configured loopback origin in a browser to use the same runtime/data.
4. Launch Sai again. Confirm one existing window and unchanged runtime PID.
5. Close the window. A runtime started by Sai must end; a separately started runtime must remain alive.
6. Use a nonexistent executable or occupied non-Sai port to verify a visible actionable error. Close only the test window and stop only independently owned scratch helpers.
