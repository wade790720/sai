---
name: verify
description: Launch an isolated copy of Sai (web UI on vite + Python runtime + fake model + fixture data), drive it in Edge with Playwright the way a user does, and keep screenshots and ARIA snapshots as proof. Use to prove a UI or runtime change works in the real app, not only in unit tests. Never touches the Owner's Sai on :8787 or real data/.
---

# verify

Drives Sai's web UI (`ui/`, the zh-TW interface with the left sidebar: 今天, 對話, 檔案庫, 週回顧, 關於你, 星圖, 所有畫面, 設定) against a runtime this skill starts. The desktop app (`desktop/`) and the browser extension (`extension/`) wrap the same UI and runtime; they are out of scope here.

The launch reuses the e2e harness `ui/e2e/serve.mjs`, so a verify run sees what CI sees:

- `scripts/ui_fixtures.py` writes a data volume (`1m` by default: 30 sources, 40 threads, 20 concepts, 8 claims) into a scratch `SAI_ROOT`.
- `ui/e2e/fakeModel.mjs` answers every model call. Chat replies are `MOCK 回答：這是測試用的模擬模型。`. API keys are stripped from the environment and proxies point at a dead port, so nothing paid or remote is called.
- vite starts the runtime itself (`SAI_AUTOSTART=isolated`); `sai.paths.assert_isolated_root` refuses a root inside real data.

Hard rules:

- Never start, stop or drive the Owner's Sai on `127.0.0.1:8787` or the UI on `:5173`. The Owner runs it in its own terminal.
- Drive only a run you launched; the doctor checks that the runtime on the port is a child of your launcher.
- Stop processes only through `cleanup.mjs`, which kills the PID tree in `run.json`. Never `taskkill /IM`, `pkill` or kill by name.

All commands run from the repo root, in PowerShell or Git Bash. Helpers are Node scripts (no build step).

## Launch

```bash
VERIFY_RUN_ID=my-check node .claude/skills/verify/scripts/launch.mjs
```

PowerShell: `$env:VERIFY_RUN_ID='my-check'; node .claude/skills/verify/scripts/launch.mjs`.

| Env | Default | Meaning |
|---|---|---|
| `VERIFY_RUN_ID` | timestamp + pid | Names the scratch folder and the evidence folder |
| `VERIFY_SCENARIO` | `1m` | `empty`, `1m`, `3m`, `3y`, `10y` (see `scripts/ui_fixtures.py`) |
| `VERIFY_PORT_BASE` | `18850` | UI = base, runtime = base+1, fake model = base+2 |

What it does: refuses Owner ports and busy ports, makes `%TEMP%\sai-verify-<id>\` (`root\` = `SAI_ROOT`, `vite-cache\`, `serve.log`, `run.json`), starts `node ui/e2e/serve.mjs` detached, writes `artifacts/.current`.

Ready means usable, and launch waits for all of it: `GET /v1/status` is `ok`, `GET /v1/library` lists the scenario's sources (skipped for `empty`), and the UI port serves the page. Then it prints `READY ...` and exits 0. A cold start takes about 3 minutes (docs bundle, fixtures, runtime boot). On failure it prints the tail of `serve.log`; run cleanup before retrying.

Do not wrap the launch in `timeout`: in Git Bash that kills the detached server when the wrapper ends. Use the tool's own timeout (300000 ms is enough).

Two runs can work side by side with different `VERIFY_RUN_ID` and `VERIFY_PORT_BASE` (keep clear of e2e's 18810 to 18832).

## Doctor

```bash
VERIFY_RUN_ID=my-check node .claude/skills/verify/scripts/doctor.mjs
```

Read-only. Run it first, and again whenever anything looks off. PASS requires: no Owner port, `SAI_ROOT` under the temp folder, launcher alive, `/v1/status` ok, the runtime PID answering the port descends from this run's launcher, the fake model is reachable as `local_openai_compatible`, no paid provider configured, UI serves the page. Exit code 0 = PASS.

## Drive

Read [features/README.md](features/README.md), then the feature file for the journey.

`scripts/_page.mjs` exports `openSai(featureId, { locale })`. It launches installed Edge (headless; `VERIFY_HEADED=1` to watch), stubs `GET /v1/first-run` so the tour stays away (as `ui/e2e/firstRun.ts` does), sets `sai.ui.locale` (default `zh-TW`), opens `/`, and waits for the breadcrumb `Sai / 今天`. It returns `{ page, side, crumbs, proof, meta, api, out, browser, run }`:

- `side`: the sidebar navigation; `side.getByRole('button', { name: /^檔案庫/ })`.
- `crumbs`: `getByRole('navigation', { name: '目前位置與導覽路徑' })`.
- `proof(name)`: writes `NN-name.aria.txt` and `NN-name.png` to the evidence folder.
- `meta(extra)`: writes `meta.json` with the run, ports, `SAI_ROOT` and your fields.
- `api(path)`: GET against this run's runtime, for side-effect checks.

The shipped journey:

```bash
VERIFY_RUN_ID=my-check node .claude/skills/verify/scripts/drive-chat.mjs
```

For another journey, copy `drive-chat.mjs` to the scratchpad (keep the import path absolute, or put the copy next to it as `drive-<feature>.mjs` if it is worth keeping) and replace the steps with the ones in the feature file. Selectors come from `ui/e2e/smoke.spec.ts`; prefer role + accessible name, then `data-testid`, never coordinates.

## Evidence

Everything goes to `.claude/skills/verify/artifacts/<run id>/<feature id>/` (git-ignored, kept by cleanup).

- Capture the state before the action, the action, and the result: one `proof()` per step.
- Check side effects through the runtime (`api('/v1/conversations')`, `api('/v1/library')`, a reload and second read in the UI), not only what the screen shows.
- The fake model is the only mock, and it sits at the provider boundary. Do not stub runtime endpoints other than `/v1/first-run`, and do not call internal setters or write to `SAI_ROOT` directly.
- A step you could not reach is a failure with its reason, never "verified through another path".
- Look at the last screenshot before claiming PASS.

## Cleanup

```bash
VERIFY_RUN_ID=my-check node .claude/skills/verify/scripts/cleanup.mjs
```

Kills the PID tree recorded in `run.json` (`serve.mjs` → fake model + vite → runtime), deletes `%TEMP%\sai-verify-<id>\`, and prints where the evidence stayed. Run it after every run, failed ones included.

## Helpers

| Script | Use |
|---|---|
| `scripts/launch.mjs` | Start an isolated run; prints `READY` and the ports |
| `scripts/doctor.mjs` | Read-only health check of a run |
| `scripts/drive-chat.mjs` | The chat journey with proof and a stored-thread check |
| `scripts/_page.mjs` | `openSai()` for writing other journeys |
| `scripts/cleanup.mjs` | Stop the run's process tree, delete its scratch folder |
| `scripts/_run.mjs` | Paths and `run.json` reading shared by the others |

Without `VERIFY_RUN_ID`, doctor, drive and cleanup use the last launch (`artifacts/.current`).

Keep the feature map current with `/maintain-verification-skill` when screens or labels change.
