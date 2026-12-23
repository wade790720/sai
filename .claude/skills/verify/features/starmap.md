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

## Star map labels

`drive.mjs starmap-labels` checks that the user can read every 區域 name and that the side panel stays put (SAI-653). Use scenario `3m` (8 區域, 2 unknowns, enough to crowd the map) and `1m` (3 區域, 1 unknown). Its last step asks six made-up questions, which leaves at least six unknowns, and measures the map at 1024 by 768. The faults seen on that crowded map today are in `scripts/known-faults.mjs`, one entry each, with the most percent of a name that may be hidden.

- **Measure.** In zh-TW and then in English, for each size (1440×900, 1024×900, then 1024×700) it opens `星圖`, measures, switches to `地形`, measures, and switches back. Then it opens `星圖` at 1440×900, narrows the window to 1024×768 without a reload, and measures the refitted map. A measurement lists every visible `<text>` in the drawing whose box overlaps another one, every 區域 name under the glow of an unknown or on the Sai orb (radius 80 in map units), every 區域 name hidden or cut by the map edge, every 你 layer caption cut by the map edge, how many unknowns are drawn and how many have a visible ring inside the map, and the side panel's `scrollWidth`, `clientWidth`, `scrollLeft` and any child wider than its content box.
- **Long name.** It renames one linked 區域 to a 37-character name with `PATCH /v1/world/domains/<id>` (`display_name`), measures both drawings again at 1024, and puts the old name back.
- **Proof.** `meta.json` holds every measurement. The journey fails if any list is not empty, the panel can scroll sideways, or any drawn unknown is hidden or outside the map.

## Region labels

`drive.mjs region-labels` checks the region view (`#/atlas/<區域 id>`, opened with `?go=district:<id>`) the way `starmap-labels` checks the star map (SAI-662). Run it on `3m` (8 區域, the most labels), `1m` and `empty`. The names that lie under the composer on `3m` today are in `scripts/known-faults.mjs`, one entry each, with the most percent of a name that may be hidden.

- **Measure.** In zh-TW and then in English, at 1440×900 and 1024×768, it opens every live 區域 from `api('/v1/world/graph')`, waits until the camera stops and the map's fades end, and lists every visible `<text>` in the map whose box overlaps another one, lies on the side panel (`#mapside`), a zoom button or the composer box, or is cut by the map edge. For each concept and refined document of the 區域 it records whether its name is shown, cut with … (`cutNames`, shown text ← full name) or hidden, and its `<title>`.
- **Drag.** In zh-TW at 1440×900 it drags the map in every 區域 until a shown concept name would lie on the composer, and no name may lie there after the drag. On `1m` this is the only step that fails when the names stop keeping off the composer.
- **Empty.** With no 區域 there is no region view: the journey checks that the star map shows none.
- **Proof.** One screenshot per 區域 and size; `meta.json` holds every measurement. The journey fails if any list is not empty, a concept has no `<title>`, a 區域 at 1440 shows fewer than 80% of its own names, or all 區域 together at 1024 show fewer than 60% in one language. A name cut with … counts as shown. Hiding a label always avoids an overlap, so without these floors a change that hid every name would pass.
