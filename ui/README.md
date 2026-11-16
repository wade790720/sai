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

## Build

```bat
npm run build
```

See `UI_IMPLEMENTATION.md` for architecture notes.
