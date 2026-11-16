# Sai UI v0.1

Human interface shell for Sai — a window into Sai's mind (Demo / mock data).

## Dev

```bat
cd C:\Users\Wade_TPE\Documents\Sai\ui
npm install
npm run start:dev
```

To check a screen at a data volume (empty, 1 month, 3 months, 3 years, 10 years), start the `sai-ui-volumes` launch (`.claude/launch.json`) and use the 資料量 switch at the bottom of the main screen. It restarts an isolated runtime on 8811 with that volume and reloads the page. The first switch to a volume writes it (`scripts/ui_fixtures.py`); 10 years takes about 20 minutes. It never touches `data/` or the runtime on 8787, and `npm run dev` does not show it.

`npm run start:dev` (alias `npm run dev`) is developer mode: the 資料量 switch, the docs portal, the editor setting, status notes and source version hashes can show. `npm run start:prd` starts the same runtime in production mode: the screens match a production build and none of that shows. There is no URL parameter or stored switch for it (`src/lib/devMode.ts`).

`npm run start:dev` also starts the runtime on :8787 if nothing is on that port; it and `start:prd` are the only launchers that opt in (`SAI_AUTOSTART=real`). Running vite any other way starts nothing (TEST-ISOLATION-002; see AGENTS.md for the isolated smoke setup). The 2 s perception loop (`python -m sai run --loop`) is no longer auto-started (owner decision, 2026-09-25).

## E2E smoke flows

```bat
npm run test:e2e
```

Playwright starts everything itself (`e2e/serve.mjs`): a scratch `SAI_ROOT` with the 1-month test data (deleted after the run; one set in `E2E_SAI_ROOT` is kept), vite on 18810 with `SAI_AUTOSTART=isolated`, the runtime on 18811 and a MOCK model on 18812 (`e2e/fakeModel.mjs`). No real model, no network, never :8787 or `data/`. The ports must be free. Windows uses the installed Edge; Linux needs `npx playwright install chromium`. CI runs it on every PR (`.github/workflows/ci.yml`, job `e2e`, on sai-wsl).

Screenshot baselines (a later PR adds them under `e2e/__screenshots__/<platform>/`): after an intended change to a screen, run `npm run test:e2e -- --update-snapshots` on Linux and commit the new images; the PR diff shows the old and new image.

## Build

```bat
npm run build
```

See `UI_IMPLEMENTATION.md` for architecture notes.
