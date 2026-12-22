# Quick search

快速搜尋 opens with Ctrl+K (or ⌘K, `/`, or the sidebar `搜尋`) and finds pages, 區域, sources, threads, concepts and claims. Picking a result opens it.

## Sub-features

- `search-open`: Ctrl+K opens the dialog with the combobox `快速搜尋`.
- `search-thread`: a stored thread's title finds it under 對話; picking it opens the thread.
- `search-proposal`: a 提案 result opens the item it names. A concept opens on its own page (title, 候選 or 你已確認, its 區域); a link between concepts opens on 星圖 with the link selected in the side panel and, while unconfirmed, the button `拒絕這條連結`. Rejected and merged proposals, and links whose two ends are not both concepts, are not listed.

## How to get to it (user POV)

- Ctrl+K anywhere, or the sidebar button `搜尋 ⌘ K`.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline, a scenario with stored threads (`1m` or `3m`).

- **Open.** Press `Control+k` until `getByRole('combobox', { name: '快速搜尋' })` is visible (the shortcut has no listener until the strings load).
- **Find.** Fill it with the title of the first thread from `api('/v1/conversations?limit=500')`; `#sai-search-results` shows an option with that title.
- **Open the result.** Click it: the dialog closes, the breadcrumb shows `對話`, and the region `對話內容` contains the title.
- **Proof.** `drive.mjs quick-search` prints `PASS quick-search`.

## search-proposals (drive.mjs)

Preconditions: `1m` or `3m` (two concepts and a link in status `CANDIDATE`). The run changes data: launch again before a second run.

- Wait for `.v84-workspace` `data-map` to be `current` or `held`. Open 今天: `待確認的知識` lists at most eight proposals, each a link. Click the row named exactly like a candidate concept: `#topicView .ttl` is the name, and `確認這個概念` is visible.
- Search that concept and move with ArrowDown to `提案 · <name>`. 概念 rows may land above it after a pause; the selection stays on the picked row. Press Enter: the meta says `候選`, and `確認這個概念` and `拒絕這個概念` are visible. Click `確認這個概念`: the page reloads on the concept, says `已確認「<name>」。` and `你已確認`, the two buttons are gone, and `/v1/universe` has it `CONFIRMED`.
- Search a second candidate concept, press Enter on its 提案 row and click `拒絕這個概念`: the page opens the 區域 it was in, the breadcrumb no longer names it, and `/v1/universe` no longer lists it.
- Search each of the two again: neither has a 提案 row.
- Search `<A>與<B>的關聯` for a link clear of the rejected concept and click `提案 · <A>與<B>的關聯`: `#mapside h2` is `A → B` and `拒絕這條連結` is visible. Click it; `/v1/universe` no longer lists the link as a candidate, and the same search shows no 提案 row for it.

## Gotchas

- The open dialog covers the theme button, so the results proof is taken in the current theme only.
- After `chat` in the same run, the first thread is the one `chat` created.
