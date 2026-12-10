# Star map concept

A concept page in 星圖 lists the 區域 the concept belongs to and lets the user add it to another one. The change is stored and shows again after a reload.

## Sub-features

- `concept-open`: open a concept page by `?go=concept:<id>` or from the map.
- `concept-add-region`: `加入其他區域`, pick a 區域, see `已加入「<區域>」。`.

## How to get to it (user POV)

- Sidebar `星圖`, a 區域, then a concept in the side list.
- Quick search for the concept's name.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline, scenario `1m` or `3m`. The empty scenario has no concepts; the journey fails there with that reason.

- **Pick.** From `api('/v1/world/graph')` and `api('/v1/universe')`: a concept (`kind` `CONCEPT`, not rejected) placed in exactly one live 區域, the one with the fewest placements, and another live 區域.
- **Open.** `page.goto('http://127.0.0.1:<ui>/?go=concept:<id>')`; `#tdoc h1` has the concept's title; `getByTestId('v84-concept-regions')` does not name the other 區域.
- **Add.** `getByRole('combobox', { name: '加入其他區域' })`, then `getByRole('option', { name: <區域>, exact: true })`. `getByTestId('v84-concept-done')` reads `已加入「<區域>」。` and the regions list names it.
- **Stored.** `api('/v1/world/graph')` has a live placement of the concept in that 區域; after `page.reload()` and opening the page again the list still names it.
- **Proof.** `drive.mjs starmap-concept` prints `PASS starmap-concept`; `meta.json` has the concept and 區域 ids.

## Gotchas

- `?go=` must be loaded from the UI root URL. Appending it to the URL the page shows after start does not open the concept.
- Each run adds one placement, so a second run in the same launch picks another concept.
