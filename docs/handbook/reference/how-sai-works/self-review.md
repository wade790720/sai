# Self Review 與提案

## 白話

Sai 曾經可以檢視自己最近做得怎樣，再提出調整提案（Adjustment Proposal）。提案不是執行（ADR-032）。

SAI-459（2026-12-11，Owner 決定）刪掉了這條路：成長頁的按鈕、`POST /v1/reviews`、提案的清單和批准路由都沒有了。現在沒有任何畫面或路由會產生新的檢視或提案。

## 還留著什麼

- 檢視紀錄（`data/reviews/`）和提案（`data/proposals/`）照樣讀進來，數量出現在 `/v1/status`。
- `GET /v1/reviews/{id}` 還能讀一筆檢視紀錄。
- `sai/runtime/self_review.py` 的 `generate_self_review()` 留著，只有 `scripts/data_compat_fixtures.py` 用它產生測試資料。

## 檢視怎麼判斷（程式仍在）

- 只看可信 run 的 Outcome。每一個 run 都個別檢查 Runtime History。
- 不可信的 run 直接排除，不當成負面證據。
- 所有 run 都不可信時，結果是 SKIPPED。

| 類別 | 最少證據 |
|------|----------|
| REPEATED_FAILURE 重複失敗 | 2 |
| ROUTING_ISSUE 路由問題 | 3 |
| CONTEXT_ISSUE 情境問題 | 2 |
| WORKFLOW_PATTERN 有效做法 | 2 |

沒有類別成立時，結果是 INSUFFICIENT_EVIDENCE，不產生提案。

## 技術細節

- 檢視紀錄與提案都只追加。
- 沒有程式會把提案改成 APPROVED、REJECTED 或 APPLIED。
- 自動執行提案在路線圖上是 planned（ROADMAP 節點 `self-review-loop`）。
