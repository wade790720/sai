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

`e2e/screens.spec.ts` compares every screen in the dark and the light theme, with no data (`empty`) and with 3 months of data (`heavy`): the sidebar pages, the 所有畫面 overlay, the screens opened from it (新進來源, 整理提議, 待你確認, 第一次導覽, 區域頁, 概念頁), one conversation (對話內容) and the component showcase (`/?view=components`). With no data there is no 區域, 概念 or conversation, so those three are shot with `heavy` only (their routes fall back to 星圖 and 對話). A screen whose own scroll box is longer than the window is shot longer: the window grows to fit it, up to 2700 px (three windows). That covers 設定, 待你確認 and the 所有畫面 list whole; 檔案庫, 關於你 and 新進來源 stop at 2700 px, where their rows repeat. The sidebar timeline, the conversation list and the 星圖 side list stay cut at the fold.

The baselines live in `e2e/__screenshots__/linux/` and are rendered on sai-wsl as `ghrunner`, the user CI runs as. The `screens` project runs on Linux only: on Windows `npm run test:e2e` runs the flows alone. On Linux the run starts two more isolated runtimes for the screens, in production mode. Their ports follow the flow ports: the flows take `E2E_UI_PORT` to +2, the screens +10 to +12 and +20 to +22. sai-wsl leaves `E2E_UI_PORT` at 18810 (18810-32) and sai-wsl-2 sets 18860 in its `.env` (18860-82), so the two runners never share a port.

The machine state the screens need on sai-wsl, installed once as root:

- `faketime` (`sudo apt install faketime`): the runtimes' clock and the page clock start at the fixtures' as-of time, 2026-11-01 09:00 in Asia/Taipei.
- `fonts-noto-color-emoji`, for emoji. Text is drawn in the product fonts that ship in `public/fonts` (Inter, Noto Sans TC, JetBrains Mono; SIL OFL, rebuilt with `scripts/build-fonts.py`), so no network is involved. The system fonts draw only emoji and the few symbols and characters the shipped fonts lack (for example ⋮, and 読 in the fixtures, which Noto Sans TC does not have).

`playwright.config.ts` stops with the install command when `faketime` is missing or `fc-match` picks another emoji font, so a rebuilt runner fails loudly instead of failing every image. Reduced motion is on, so the star map and the orb hold still. Chromium draws grayscale text (`--disable-lcd-text`). The spinner is masked. Each shot waits until 最近造訪 shows the page it is on in history (`#v84recent` loses `data-sync-pending="true"`).

Update with the old images in place: a screen without a baseline is shot after a different wait, and its image can then differ from every later comparison (SAI-493: the star map, 所有畫面 and 最近造訪). After an intended change to a screen, update the images on sai-wsl as `ghrunner` and commit them; the PR diff shows the old and new image. The checkout needs `npm ci` in `ui` and a Python venv with `pip install -e .`. Use a free port block, so a CI job running on the same machine is not in the way:

```bash
sudo -u ghrunner -H bash -lc 'cd ~/sai/ui && PATH=$HOME/sai/.venv/bin:$PATH E2E_UI_PORT=18900 E2E_API_PORT=18901 E2E_MODEL_PORT=18902 npx playwright test --project=screens --update-snapshots'
```

A failed comparison writes the expected, actual and diff images to `test-results/` (and to the `playwright-report` artifact in CI).

## Build

```bat
npm run build
```

See `UI_IMPLEMENTATION.md` for architecture notes.
