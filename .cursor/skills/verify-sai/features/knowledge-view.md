# Knowledge view

The Owner opens Knowledge from the dock and switches between Map and Library tabs over the same workspace knowledge.

## Sub-features

- `knowledge-open` opens Knowledge from the dock.
- `knowledge-tabs` switches Map ↔ Library without leaving residual panels from the other tab.

## How to get to it (user POV)

- Dock → `Knowledge`.
- Or land on `/?view=knowledge`.

## Driving it with Playwright

Preconditions:

- Doctor passed; English locale seed.
- Empty isolated library is OK for navigation proof; content assertions need seeded fixtures (see Gotchas).

- **Open.** Click dock `Knowledge`. Expect Knowledge chrome (tabs or headings for Map/Library as currently labeled in the UI).
- **Tabs.** Activate Library, then Map (use role `tab` or the visible tab names from the live UI). Expect the previous tab's side panel not to remain as the sole visible panel.
- **Proof.** Screenshot each tab; ARIA snapshot of the knowledge region; `meta.json`.

## Gotchas

- An empty scratch library still must show the Knowledge shell; do not fail solely for missing concepts.
- Map↔Library data parity (same sources) needs fixture sources under the isolated root — if missing, report failure with that precondition, do not skip quietly.
- Growing Knowledge or reorg that calls a model needs `--sandbox` or live keys; this feature file only covers navigation unless extended.
