最後對照程式碼：2026-10-25，基線 8807db6

# Self Review 與提案

## 白話

Sai 可以檢視自己最近做得怎樣，然後提出調整提案（Adjustment Proposal）。提案不是執行（ADR-032）。Sai 可以說「我覺得該改」，但不能說「我改了」。

## 怎麼開始

你在成長頁按按鈕，runtime 執行 `POST /v1/reviews`。Self Review 不會自動跑，也沒有排程（SPEC `growth_loop.self_review`）。

## 它看什麼

- 只看可信 run 的 Outcome。每一個 run 都個別檢查 Runtime History。
- 不可信的 run 直接排除，不當成負面證據。
- 所有 run 都不可信時，結果是 SKIPPED。

## 四種檢視類別

類別定義在 `sai/runtime/self_review.py`。

| 類別 | 最少證據 |
|------|----------|
| REPEATED_FAILURE 重複失敗 | 2 |
| ROUTING_ISSUE 路由問題 | 3 |
| CONTEXT_ISSUE 情境問題 | 2 |
| WORKFLOW_PATTERN 有效做法 | 2 |

沒有類別成立時，結果是 INSUFFICIENT_EVIDENCE，不產生提案。檢視紀錄仍會存下。

## 提案的生命週期

```mermaid
flowchart LR
  Obs[觀察 Runs / Outcomes] --> Rev[Self Review]
  Rev --> Prop[Adjustment Proposal PROPOSED]
  Prop --> Hum{人類}
  Hum -->|APPROVED| Wait[等待未來 Executor]
  Hum -->|REJECTED| Stop[結束]
  Wait -.->|NOT IMPLEMENTED| Exe[自動套用]
```

- 新提案一律是 PROPOSED，而且需要你批准。
- 你只能改成 APPROVED 或 REJECTED。
- APPLIED 只是 schema 裡的值。沒有任何程式寫入它。
- 批准不會改動程式碼、設定、Personal Context 或 Knowledge。沒有 executor。

## 提案的中文（PROPOSAL-ZH-TW-001）

- 新提案存下結構化欄位，例如類別、次數、能力、失敗的供應商。
- 介面用這些欄位組出中文句子。
- API 只回傳允許的欄位，其他內部欄位不外流。
- 舊提案沒有這些欄位，會顯示原本存的英文。

## 技術細節

- 檢視紀錄：`data/reviews/`。提案：`data/proposals/`。兩者都只追加。
- 唯一改狀態的函式：`approve_or_reject_proposal()`。
- 自動執行提案在路線圖上是 planned（ROADMAP 節點 `self-review-loop`）。
