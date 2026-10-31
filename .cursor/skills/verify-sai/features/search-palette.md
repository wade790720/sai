# Search palette

The Owner opens search (Ctrl+K or dock Search), types a query, and activates a hit that routes into the V4 shell (not retired `/knowledge`).

## Sub-features

- `search-open` opens the palette from keyboard or dock.
- `search-hit` activates a knowledge (or docs, in dev) hit and lands on a V4 URL.

## How to get to it (user POV)

- Press Ctrl+K (Cmd+K on macOS is out of scope for the Windows Owner machine).
- Or dock → `Search`.

## Driving it with Playwright

Preconditions:

- Doctor passed; English locale seed.
- For a knowledge hit, the isolated library must contain a source whose title matches the query; otherwise report unmet precondition.

- **Open.** `page.keyboard.press('Control+K')` or click dock `Search`. Expect a search dialog/combobox.
- **Query.** Type a known title fragment from fixtures if present.
- **Activate.** Choose a hit. Expect navigation to `/?view=knowledge` (or home/docs in dev), never a retired full-page `/knowledge` app.
- **Proof.** Screenshot of open palette and post-navigation view; `meta.json` with query string.

## Gotchas

- Empty library → no knowledge hits; that is a precondition failure for `search-hit`, not a product pass.
- Dev builds may show docs portal hits; production-like verify builds may not.
