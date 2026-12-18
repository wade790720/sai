# Screens

Every screen the user can reach, seen once with real data or a real empty state. It follows the Owner's rule to check each screen with empty, sparse and heavy data.

## Sub-features

- `screens-sidebar`: 今天, 對話, 檔案庫, 週回顧 (not in `empty`), 關於你, 星圖, 設定.
- `screens-index`: 所有畫面, then 新進來源 and 整理提議 through the index.
- `screens-map`: a 區域 and a concept from the index (not in `empty`).
- `no-clutter` (its own journey): at 1440 and 1024 wide, 檔案庫, a 區域頁, a 來源, 新進來源, 星圖, a 星圖 區域 and a concept show no help notes, first-visit card, keyboard hint row, automation control, growth chart, concept mini map, 已啟用 badge on active rows or the dev-only map box, and the main column is at least 560px wide at 1024.
- `type-scale` (its own journey): on 今天, 檔案庫, a 區域頁, a 來源, its 提煉稿, 星圖, 關於你, 設定 and an open 對話, group the visible text by size, weight and color, list every heading, and fail on any text under 12px. SVG text counts at its size on screen, on 星圖 by default, one level in, back out and in a 1024 by 700 window, and on 地形 at its default, farthest and closest zoom; the star map and 地形 are measured again in English.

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

## Gotchas

- It checks that each screen opens and renders, not pixels. The pixel baselines stay in `ui/e2e/screens.spec.ts` on Linux CI.
- In `empty`, a run without names puts `screens` first; run after other journeys, it would see their writes (an imported source, a thread).
