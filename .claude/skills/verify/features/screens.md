# Screens

Every screen the user can reach, seen once with real data or a real empty state. This is the Owner's rule that each screen is checked with empty, sparse and heavy data.

## Sub-features

- `screens-sidebar`: 今天, 對話, 檔案庫, 週回顧 (not in `empty`), 關於你, 星圖, 設定.
- `screens-index`: 所有畫面, then 新進來源 and 整理提議 through the index.
- `screens-map`: a 區域 and a concept from the index (not in `empty`).

## How to get to it (user POV)

- The sidebar buttons, and `所有畫面` (G) for the index.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline. Run it on three launches: `VERIFY_SCENARIO=empty`, `1m`, `3m`.

- **Sidebar.** Click each sidebar button until the breadcrumb reads `Sai / <name>`; on 關於你 wait for `變更紀錄`. Proof in both themes.
- **Index.** `#v84indexOpen`, then `[data-v84nav^="doc:intake"]` (breadcrumb `Sai / 檔案庫 / 新進來源`) and `[data-v84nav^="doc:reorg"]` (heading `Sai 的整理提議`, no `正在確認要送出什麼`).
- **Map.** `[data-v84nav^="district:"]` (three breadcrumb buttons), then the first `#mapside [data-t^="rc_cand_"]` until `#topicView h1` shows.
- **Proof.** `drive.mjs screens` prints `PASS screens`; `meta.json` lists the screens seen and the scenario.

## Gotchas

- It checks that each screen opens and renders, not pixels. The pixel baselines stay in `ui/e2e/screens.spec.ts` on Linux CI.
- In `empty`, a run without names puts `screens` first; run after other journeys, it would see their writes (an imported source, a thread).
