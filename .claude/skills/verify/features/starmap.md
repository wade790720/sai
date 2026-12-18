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

## Star map labels

`drive.mjs starmap-labels` checks that the user can read every 區域 name and that the side panel stays put (SAI-653). Use scenario `3m` (8 區域, 2 unknowns, enough to crowd the map) and `1m` (3 區域, 1 unknown).

- **Measure.** In zh-TW and then in English, for each size (1440×900, 1024×900, then 1024×700) it opens `星圖`, measures, switches to `地形`, measures, and switches back. Then it opens `星圖` at 1440×900, narrows the window to 1024×768 without a reload, and measures the refitted map. A measurement lists every visible `<text>` in the drawing whose box overlaps another one, every 區域 name under the glow of an unknown or on the Sai orb (radius 80 in map units), every 區域 name hidden or cut by the map edge, every 你 layer caption cut by the map edge, how many unknowns are drawn and how many have a visible ring inside the map, and the side panel's `scrollWidth`, `clientWidth`, `scrollLeft` and any child wider than its content box.
- **Long name.** It renames one linked 區域 to a 37-character name with `PATCH /v1/world/domains/<id>` (`display_name`), measures both drawings again at 1024, and puts the old name back.
- **Proof.** `meta.json` holds every measurement. The journey fails if any list is not empty, the panel can scroll sideways, or any drawn unknown is hidden or outside the map.
