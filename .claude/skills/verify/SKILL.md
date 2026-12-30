---
name: verify
description: Launch an isolated copy of Sai (web UI on vite + Python runtime + fake model + fixture data), drive it in Edge with Playwright the way a user does, and keep screenshots and ARIA snapshots as proof. Use to prove a UI or runtime change works in the real app, not only in unit tests. Never touches the Owner's Sai on :8787 or real data/.
---

# verify

Drives Sai's web UI (`ui/`, the zh-TW interface with the left sidebar: 今天, 對話, 檔案庫, 週回顧, 關於你, 星圖, 所有畫面, 設定) against a runtime this skill starts. The desktop app (`desktop/`) wraps the same UI and runtime; it is out of scope here.

The launch reuses the e2e harness `ui/e2e/serve.mjs`, so a verify run sees what CI sees:

- `scripts/ui_fixtures.py` writes a data volume (`1m` by default: 30 sources, 40 threads, 20 concepts, 8 claims) into a scratch `SAI_ROOT`.
- `ui/e2e/fakeModel.mjs` answers every model call. Chat replies are `MOCK 回答：這是測試用的模擬模型。`. API keys are stripped from the environment and proxies point at a dead port, so nothing paid or remote is called.
- `ui/e2e/resetServer.mjs` starts the runtime, the first one too, and vite finds it running; `sai.paths.assert_isolated_root` refuses a root inside real data.

Hard rules:

- Never start, stop or drive the Owner's Sai on `127.0.0.1:8787` or the UI on `:5173`. The Owner runs it in its own terminal.
- Drive only a run you launched; the doctor checks that the runtime on the port is a child of your launcher.
- Stop processes only through `cleanup.mjs`, which stops the PID tree in `run.json` and the runtime in `root.pid` (`resetServer.mjs` writes it when it spawns one) after it checked, before every signal, that each PID still has the start time saved beside it and this run's arguments. It leaves any other process alone and says so. Never take the PID to stop from a port or an HTTP answer. Never `taskkill /IM`, `pkill` or kill by name.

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
| `VERIFY_PORT_BASE` | `18850` | UI = base, runtime = base+1, fake model = base+2, reset = base+3 |
| `VERIFY_CODEX` | off | `1` stands `scripts/fake-codex.mjs` in for the Codex CLI, so the ChatGPT subscription is on and signed in; needed by `subscription-order` |
| `VERIFY_GROW` | off | `1` turns conversation growth on in the run's `config/sai.yaml`; needed by `grow-note` |
| `VERIFY_CODEX_FAIL` | off | With `VERIFY_CODEX=1`: the fake Codex CLI lists one model with a 400,000-token window and every answer hits the usage limit; needed by `route-fallback` and `essence-fallback`, and `subscription-order` is left out |

What it does: refuses Owner ports and busy ports, puts `scripts/vision-models.yaml` (two providers that read images, local and Groq, both on the fake model) in the run's `config/`, makes `%TEMP%\sai-verify-<id>\` (`root\` = `SAI_ROOT`, `vite-cache\`, `serve.log`, `run.json`), starts `node ui/e2e/serve.mjs` detached, writes `artifacts/.current`.

Ready means usable, and launch waits for all of it: `GET /v1/status` is `ok`, `GET /v1/library` lists the scenario's sources (skipped for `empty`), and the UI port serves the page. Then it prints `READY ...` and exits 0. A start takes 30 to 45 seconds, or about 3 minutes when vite and Python caches are cold (docs bundle, fixtures, runtime boot). On failure it prints the tail of `serve.log`; run cleanup before retrying.

Do not wrap the launch in `timeout`: in Git Bash that kills the detached server when the wrapper ends. Use the tool's own timeout (300000 ms is enough).

Two runs can work side by side with different `VERIFY_RUN_ID` and `VERIFY_PORT_BASE` (keep clear of e2e's 18810 to 18832).

## Doctor

```bash
VERIFY_RUN_ID=my-check node .claude/skills/verify/scripts/doctor.mjs
```

Read-only. Run it first, and again whenever anything looks off. PASS requires: no Owner port, `SAI_ROOT` under the temp folder, launcher alive, `/v1/status` ok, the runtime PID answering the port descends from this run's launcher, the fake model is reachable as `local_openai_compatible`, no paid provider configured, UI serves the page. Exit code 0 = PASS.

## Drive

Read [features/README.md](features/README.md), then the feature file for the journey.

Every journey, on every kind of launch it needs (`1m`, `3m`, `empty`, Codex, failing Codex, growth), with launch, doctor and cleanup included, then one summary:

```bash
VERIFY_RUN_ID=my-check node .claude/skills/verify/scripts/verify-all.mjs
```

`--reverse` runs the same list backwards; any other argument prints the usage and exits 2. The summary starts with the count, for example `46 passed, 4 passed with a known fault, 0 failed`, then lists every known fault and every failure, then the table. The exit code is 1 when a journey failed or the run was stopped. A journey no launch runs counts as failed.

Known faults. `scripts/known-faults.mjs` is the one list of product faults that have a ticket and are not fixed. An entry holds the journey, the data size, the ticket and the exact text of the fault. A label that is partly hidden is reported with the percent that is hidden, and its entry has a `max`; above it the fault counts as a new one. A journey whose faults are all in the list prints `KNOWN` and does not fail the run. Any other fault fails it. An entry whose fault is gone fails it as well, so the fix deletes the entry.

When `verify-all.mjs` is stopped, by Ctrl+C, a signal, its own limit of 50 minutes, a kill of its PID or an error, the step it is in ends, a cleanup removes the servers and the scratch folder, and the summary shows the journeys that did run and marks the launch `not finished`. A killed PID prints no summary. A new run with the same `VERIFY_RUN_ID` first cleans what an earlier one left. It refuses to start while another `verify-all.mjs` still uses that id.

`.github/workflows/verify.yml` runs it every Tuesday at 04:00 Taipei time on the self-hosted Linux runner, and on demand.

On a run you launched yourself, `drive.mjs` runs what that launch can run (one browser, a fresh context per journey, in the order of the names below), and `drive.mjs chat library-import` runs only those two.

Before each journey `drive.mjs` puts `SAI_ROOT` back to the files of the launch and starts a new runtime on them (`ui/e2e/resetServer.mjs`, 4 to 5 seconds). A journey therefore never sees what another one left, and the order does not matter. A journey must bring about the state it needs itself. Journey names: `first-run`, `chat`, `chat-stream`, `chat-image`, `library-import`, `library-reimport`, `library-image`, `library-scan`, `library-refine`, `library-proposals`, `library-claims`, `library-layout`, `settings-keys`, `subscription-order`, `route-fallback`, `essence-fallback`, `grow-note`, `theme`, `navigation`, `about-you`, `style-image`, `starmap-concept`, `starmap-labels`, `region-labels`, `quick-search`, `search-proposals`, `screens`, `no-clutter`, `type-scale`, `narrow-screens`. Each prints `PASS`, `KNOWN` or `FAIL` with its time. `KNOWN` means that its only faults are in `known-faults.mjs`. The run exits 1 if any failed and writes `summary.json` after every journey. A failed journey leaves a `NN-FAILED` screenshot, and a rerun of a journey in the same run replaces its folder. The steps are ported from `ui/e2e`: `smoke.spec.ts`, the first test of `concept.spec.ts`, `orb.spec.ts` (in `chat`), `settings-engines.spec.ts` (in `settings-keys`), the quick search of `dropdowns.spec.ts`, and `screens.spec.ts` without its pixel baselines. Those specs stay in CI.

Scenarios. With `VERIFY_SCENARIO=empty`, a run without names skips the journeys that need seeded data (`chat-stream`, `essence-fallback`, `library-refine`, `library-proposals`, `library-claims`, `starmap-concept`, `starmap-labels`, `quick-search`, `search-proposals`, `no-clutter`, `type-scale`, `narrow-screens`). Check every screen in the three data amounts the Owner asked for: launch `empty` and run all, launch `1m` and run all, launch `3m` and run `drive.mjs screens starmap-concept starmap-labels region-labels quick-search`. Clean up between launches.

Measured on 2026-12-23 with `verify-all.mjs`, all six launches (50 journey runs): 25 minutes on Windows and 18 minutes on Linux, both running at the same time on one computer. `drive.mjs` prints each journey's own time.

The result proof of each journey is taken in both themes through the real `切換深色/淺色（T）` button, which then switches back.

Load. A run has normal priority. Below normal, Windows gives vite and the runtime almost no time while other work fills every processor, and a page then needs over 30 seconds or stays empty. Journeys run one at a time. Do not run two verify runs and the e2e suite at once on the Owner's machine.

To add a journey, add a function to `JOURNEYS` in `scripts/drive.mjs`. It receives `openPage()`'s result from `scripts/_page.mjs`:

- `goto()`: open `/` and wait for the breadcrumb `今天`.
- `side`: the sidebar navigation; `side.getByRole('button', { name: /^檔案庫/ })`.
- `crumbs`: `getByRole('navigation', { name: '目前位置與導覽路徑' })`.
- `proof(name, { themes })`: writes `NN-name.aria.txt` and `NN-name.png`; with `themes: true` also the other theme.
- `meta(extra)`: writes `meta.json` with the run, ports, `SAI_ROOT` and your fields.
- `api(path)`: GET against this run's runtime, for side-effect checks.
- `faults`: push one exact sentence per fault you measured (which element, which value), or `{ fault, pct }` when it is a matter of degree. Any sentence that is not in `known-faults.mjs` fails the journey.
- `expect` from `@playwright/test`, as in the e2e specs.
- `still(page, view)` from `scripts/_page.mjs`: call it before you measure. It waits until every fetch and fade has ended and the text stands still. Never wait a fixed time.

Prefer role + accessible name, then `data-testid`, never coordinates. Add the journey to the feature file and to the list above.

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

Kills the PID tree recorded in `run.json` (`serve.mjs` → fake model + vite + runtime), copies `serve.log` to the evidence folder, deletes `%TEMP%\sai-verify-<id>\`, and prints where the evidence stayed. Run it after every run, failed ones included.

## Helpers

| Script | Use |
|---|---|
| `scripts/launch.mjs` | Start an isolated run; prints `READY` and the ports |
| `scripts/doctor.mjs` | Read-only health check of a run |
| `scripts/verify-all.mjs` | Launch, doctor, every journey and cleanup, for each kind of launch; one table |
| `scripts/known-faults.mjs` | Product faults with a ticket, word for word; the only list |
| `scripts/drive.mjs` | Every journey one launch can run, or the ones named; PASS/FAIL per journey |
| `scripts/journey-starmap-labels.mjs` | The `starmap-labels` journey, kept apart so `drive.mjs` stays under the line limit |
| `scripts/journey-region-labels.mjs` | The `region-labels` journey, kept apart for the same reason |
| `scripts/journey-essence-fallback.mjs` | The `essence-fallback` journey, kept apart for the same reason |
| `scripts/journey-type-scale.mjs` | The `type-scale` journey, kept apart for the same reason |
| `scripts/journey-narrow-screens.mjs` | The `narrow-screens` journey, kept apart for the same reason |
| `scripts/journey-library-proposals.mjs` | The `library-proposals` journey, kept apart for the same reason |
| `scripts/journey-search-proposals.mjs` | The `search-proposals` journey, kept apart for the same reason |
| `scripts/_page.mjs` | `openPage()` and `proof()` used by the journeys |
| `scripts/cleanup.mjs` | Stop the run's process tree, delete its scratch folder |
| `scripts/_run.mjs` | Paths and `run.json` reading shared by the others |

Without `VERIFY_RUN_ID`, doctor, drive and cleanup use the last launch (`artifacts/.current`).

## Maintenance

Keep the feature map current with `/maintain-verification-skill` when screens or labels change. A scheduled task (`verify-map-weekly` in the Claude desktop app) runs it every Monday morning.

`MAINTAINED` holds the commit at which the map was last checked against the app. The weekly run skips when nothing under `ui/src` or `ui/e2e` changed since that commit (exit 0 = skip; `tr` drops the CRLF git may add on checkout):

```bash
git diff --quiet "$(tr -d '\r\n' < .claude/skills/verify/MAINTAINED)" HEAD -- ui/src ui/e2e
```

After a maintenance pass ends `clean` or `changed`, set `MAINTAINED` to the commit it checked and commit it with the map changes. A `blocked` pass leaves it alone.
