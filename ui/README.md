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

### Screenshot baselines

`e2e/screens.spec.ts` compares every sidebar page in the dark and the light theme, with no data (`empty`) and with 3 months of data (`heavy`), plus the component showcase (`/?view=components`). The baselines live in `e2e/__screenshots__/linux/` and are rendered on sai-wsl, the machine CI uses, so the fonts are the same. The `screens` project runs on Linux only: on Windows `npm run test:e2e` runs the flows alone. On Linux the run starts two more isolated runtimes for the screens (18820-22 and 18830-32, production mode). The page clock and the runtimes' clock (libfaketime: `sudo apt install faketime`) start at the fixtures' as-of time, 2026-11-01 09:00 in Asia/Taipei. Reduced motion is on, so the star map and the orb hold still. Google Fonts requests are blocked, so the text uses the runner's own fonts. Chromium draws grayscale text (`--disable-lcd-text`). The spinner and the 最近造訪 list are masked.

After an intended change to a screen, update the images on sai-wsl and commit them; the PR diff shows the old and new image:

```bash
npx playwright test --project screens --update-snapshots
```

A failed comparison writes the expected, actual and diff images to `test-results/` (and to the `playwright-report` artifact in CI).

## Build

```bat
npm run build
```

See `UI_IMPLEMENTATION.md` for architecture notes.
