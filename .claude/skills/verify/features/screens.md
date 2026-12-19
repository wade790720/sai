# Screens

Every screen the user can reach, seen once with real data or a real empty state. It follows the Owner's rule to check each screen with empty, sparse and heavy data.

## Sub-features

- `screens-sidebar`: 今天, 對話, 檔案庫, 週回顧 (not in `empty`), 關於你, 星圖, 設定.
- `screens-index`: 所有畫面, then 新進來源 and 整理提議 through the index.
- `screens-map`: a 區域 and a concept from the index (not in `empty`).
- `no-clutter` (its own journey): at 1440 and 1024 wide, 檔案庫, a 區域頁, a 來源, 新進來源, 星圖, a 星圖 區域 and a concept show no help notes, first-visit card, keyboard hint row, automation control, growth chart, concept mini map, 已啟用 badge on active rows or the dev-only map box, and the main column is at least 560px wide at 1024.
- `type-scale` (its own journey): on 今天, 檔案庫, a 區域頁, a 來源, its 提煉稿, 星圖, 關於你, 設定 and an open 對話, group the visible text by size, weight and color, list every heading, and fail on any text under 12px. SVG text counts at its size on screen, on 星圖 by default, one level in, back out and in a 1024 by 700 window, and on 地形 at its default, farthest and closest zoom; the star map and 地形 are measured again in English.
- `narrow-screens` (its own journey): 今天, 檔案庫, the 來源 `行銷retention 0007`, 對話, 星圖 and a concept at 1440 by 900, 1024 by 768 and 375 by 812 as a touch phone, plus 星圖 after the window narrows from 1440 to 1024. At 1024 and 375 it opens the chat list with `對話列表` and closes it by picking a thread, then drives it by keyboard: Enter on the toggle puts the focus in the list, Escape closes it and gives the focus back to the toggle, Enter on thread 20 (a 3000-character answer) focuses the composer, and scrolled to that conversation's end the toggle is still on screen. A tap outside and the list's close button close it too, and at 1024 a list left open does not come back after the window widens past 1120 and narrows again. It fails on an element past the right edge, a page that scrolls sideways, a page title on two lines at 1024 or 1440, a main column under 560px at 1024 (the conversation on 對話), a star-map side panel under 300px at 1024 (星圖 has no reading column, so the panel holds its text and the 區域 must stay inside the map), chat thread names cut under 80px, a conversation that ends above the window bottom, a control the composer or the zoom buttons cover with the page scrolled to its end, a breadcrumb under the top-right buttons, a 檔案庫 breadcrumb cut short, a region or 未歸屬 row on 檔案庫 whose count, 還沒萃取 mark, 在星圖上 link or 整理檔案庫 link takes two lines or whose name shows more than two, a 區域 or unknown outside the star map, and on the phone a visible keyboard key, a missing `?` button, a sidebar button without a name, or a help panel wider than the window.

## How to get to it (user POV)

- The sidebar buttons, and `所有畫面` (G) for the index.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline. Run it on three launches: `VERIFY_SCENARIO=empty`, `1m`, `3m`.

- **Sidebar.** Click each sidebar button until the breadcrumb reads `Sai / <name>`; on 關於你 wait for `變更紀錄`. Proof in both themes.
- **Index.** `#v84indexOpen`, then `[data-v84nav^="doc:intake"]` (breadcrumb `Sai / 檔案庫 / 新進來源`) and `[data-v84nav^="doc:reorg"]` (heading `Sai 的整理提議`, no `正在確認要送出什麼`).
- **Map.** `[data-v84nav^="district:"]` (three breadcrumb buttons), then the first `#mapside [data-t^="rc_cand_"]` until `#topicView h1` shows.
- **Proof.** `drive.mjs screens` prints `PASS screens`; `meta.json` lists the screens seen and the scenario.
- **No clutter.** `drive.mjs no-clutter` walks the pages above at both widths, counts each removed element that is visible, and fails naming every one still on screen; `meta.json` keeps the counts and the main column width per page.
- **Type scale.** `drive.mjs type-scale` refines `行銷retention 0007` to reach its 提煉稿 and opens the first thread in 對話; `meta.json` keeps the style groups, the most common body size, the headings and every element under 12px per page, and for SVG text its size on screen and the zoom. Needs seeded data, so it is skipped in `empty`.
- **Narrow screens.** `drive.mjs narrow-screens` opens a second browser context for the phone (`isMobile`, `hasTouch`), opens the help with `顏色規則、設定、鍵盤（?）` there and closes it with a tap outside its box; `meta.json` keeps every measurement per page and width. Needs seeded data, so it is skipped in `empty`.

## Gotchas

- It checks that each screen opens and renders, not pixels. The pixel baselines stay in `ui/e2e/screens.spec.ts` on Linux CI.
- In `empty`, a run without names puts `screens` first; run after other journeys, it would see their writes (an imported source, a thread).
