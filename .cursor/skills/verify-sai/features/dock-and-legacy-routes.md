# Dock and legacy routes

The Owner moves between V4 surfaces from the main dock, and old URLs land on the V4 shell without showing retired pages.

## Sub-features

- `dock-navigate` switches Home, Knowledge, Chat, Settings (and other dock targets) from `Main navigation`.
- `legacy-next` sends `/next` (and nested paths) to `/` while keeping query and hash.
- `legacy-retired` sends `/map`, `/knowledge`, `/shell`, `/core-states` back to the home shell (no old map/lens UI).

## How to get to it (user POV)

- Use the bottom/side dock buttons labeled in English seed: `Home`, `Knowledge`, `Chat`, `Settings`, …
- Paste or open a legacy path in the address bar.

## Driving it with Playwright

Preconditions:

- Doctor passed; English locale seed.

- **Dock.** From `/`, click `navigation` named `Main navigation` → `Knowledge`. URL or view shows knowledge. Click `Home` to return.
- **Legacy next.** `page.goto('/next?view=knowledge&t=1#x')`. Expect final URL path `/` with `view=knowledge` (and hash retained as the app does today).
- **Retired.** `page.goto('/map')` then assert no Hierarchical Semantic Zoom map chrome; home/orb shell is present (e.g. `Ask Sai…` or Sai core control).
- **Proof.** Screenshot of Knowledge after dock click; ARIA snapshot of `Main navigation`; `meta.json` with the legacy URLs tried.

## Gotchas

- Chinese locale changes dock accessible names — keep `sai.ui.locale=en` for these recipes.
- `/knowledge` as a path is retired; Knowledge is `/?view=knowledge` via dock or query.
