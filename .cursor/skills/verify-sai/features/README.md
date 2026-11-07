# Sai verification map

Maintained source for verifying user-facing Sai behavior. Read this index, then the matching feature file.

## Baseline preconditions

- Launch with `.cursor/skills/verify-sai/scripts/launch.sh` (isolated `SAI_ROOT`, runtime ≠ `8787`, UI on `VERIFY_UI_PORT`).
- Run `.cursor/skills/verify-sai/scripts/doctor.sh` and require pass.
- Seed browser: `localStorage.sai.ui.locale=en`, stub `GET **/v1/first-run` to `needed:false`, set `sai.daily.eveningOffered` to today's `sv` date string so the evening review offer stays away, clear `sai.lastThreadId` for a clean ask.
- Never drive the Owner instance on `:8787` or any runtime whose `SAI_ROOT` is this checkout's real data.
- English ARIA names below match `sai.ui.locale=en` (same as `ui/e2e`).

## Driving conventions

- Start from baseline unless a feature lists other preconditions.
- Prefer role + accessible name over CSS or coordinates.
- Treat commands as literal.
- Browser actions: Playwright against `http://127.0.0.1:$VERIFY_UI_PORT`.
- After mutations, restore disposable state or rely on temp `SAI_ROOT` deletion at cleanup — keep proof artifacts.

## Proof and skip reporting

- Capture action + resulting state (ARIA + screenshot).
- Mutation proof includes a second view of the stored/visible value.
- Record feature ID and entry point in `meta.json`.
- An unreachable entry point is a failure with the unmet precondition — do not claim another path verified it.

## Features

- [Ask on home](./ask-on-home.md) — home textbox → answer panel → full chat rename/delete path.
- [Dock and legacy routes](./dock-and-legacy-routes.md) — main navigation + `/next` and retired routes.
- [Knowledge view](./knowledge-view.md) — Knowledge dock → Map / Library tabs.
- [Search palette](./search-palette.md) — Ctrl+K / Search dock.
- [Settings surface](./settings-surface.md) — Settings dock sections without paid provider calls.
