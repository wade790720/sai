# Quick search

快速搜尋 opens with Ctrl+K (or ⌘K, or the sidebar `搜尋`) and finds pages, 區域, threads, highlights, concepts and claims. Picking a result opens it.

## Sub-features

- `search-open`: Ctrl+K opens the dialog with the combobox `快速搜尋`.
- `search-thread`: a stored thread's title finds it under 對話; picking it opens the thread.

## How to get to it (user POV)

- Ctrl+K anywhere, or the sidebar button `搜尋 ⌘ K`.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline, a scenario with stored threads (`1m` or `3m`).

- **Open.** Press `Control+k` until `getByRole('combobox', { name: '快速搜尋' })` is visible (the shortcut has no listener until the strings load).
- **Find.** Fill it with the title of the first thread from `api('/v1/conversations?limit=500')`; `#sai-search-results` shows an option with that title.
- **Open the result.** Click it: the dialog closes, the breadcrumb shows `對話`, and the region `對話內容` contains the title.
- **Proof.** `drive.mjs quick-search` prints `PASS quick-search`.

## Gotchas

- The open dialog covers the theme button, so the results proof is taken in the current theme only.
- After `chat` in the same run, the first thread is the one `chat` created.
