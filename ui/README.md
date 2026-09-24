# Sai UI v0.1

Human interface shell for Sai — a window into Sai's mind (Demo / mock data).

## Dev

```bat
cd C:\Users\Wade_TPE\Documents\Sai\ui
npm install
npm run dev
```

`npm run dev` also starts the runtime on :8787 if nothing is on that port; it is the only launcher that opts in (`SAI_AUTOSTART=real`). Running vite any other way starts nothing (TEST-ISOLATION-002; see AGENTS.md for the isolated smoke setup). The 2 s perception loop (`python -m sai run --loop`) is no longer auto-started (owner decision, 2026-09-25).

## Build

```bat
npm run build
```

See `UI_IMPLEMENTATION.md` for architecture notes.
