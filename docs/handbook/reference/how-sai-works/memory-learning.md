最後對照程式碼：2026-12-21（SAI-696）

# Memory / Learning（記憶與學習）

Sai 現在只記下你對回答的評價，不會從評價自動學出經驗。原本的 CASE → PATTERN → PROCEDURE 學習鏈由 SAI-696 刪掉了（2026-12-21，Owner 決定）。

## 兩件不同的事（MVP-004）

- **Runtime History。**這一輪發生過什麼事件。
- **Outcome。**事後結果如何，例如你標記「有用」或「沒用」。

圖：評價和事件分開存，評價只指回那一輪。

```mermaid
flowchart LR
  RUN[一輪對話] --> RH[(Runtime History<br/>發生了什麼)]
  YOU[你按「有用」或「沒用」] --> OC[(Outcome<br/>你的評價)]
  OC -. 記下是哪一輪 .-> RH
```

## 記憶形成與動態更新（設計方向，還沒做）

發生過什麼、結果如何，以及值得保留什麼經驗，應分開處理。一次經驗可以留下個案，多次獨立經驗才可能支持模式，候選模式仍需要確認，不能自動變成定論。

人會改變，同一個人在工作、家庭與創作中，也可能有不同的優先順序。更新理解時，應保留先前的認識、改變的依據與時間，而不是悄悄覆寫歷史，或用過去的標籤限制現在的人。

使用者應能知道 Sai 推測了什麼，並更正、拒絕或刪除可管理的內容。個人理解用來改善協作與建議，不用於未經同意的敏感特徵推斷或操控。

## 已刪的學習鏈、每日回顧與每日想起

SAI-696 刪掉了下面這些，畫面、路由和程式都不在了：

- CASE、PATTERN、PROCEDURE，以及提示裡的 Learned Experience 區塊。
- 每日計畫、晚間回顧、每日想起。
- 劃線筆記，以及瀏覽器擴充功能。

磁碟上的舊檔案沒有刪，但沒有程式讀它們。

## 已刪的 Self Review 與提案

Sai 曾經會檢視自己最近的結果，再提出調整提案。SAI-459（2026-12-11）刪掉了這條路，現在沒有畫面或路由會產生新的檢視或提案。SAI-651（2026-12-18）再刪掉讀舊資料的 store、`GET /v1/reviews/{id}` 和 `/v1/status` 裡的數量。`data/reviews/` 和 `data/proposals/` 的舊檔案還在磁碟上，但沒有程式讀它們。

## Legacy

舊的 `LearningEngine` 與 `MemoryManager`（`sai/core/`）不在 runtime 路徑上。見 [Legacy 路徑](../architecture/legacy.md)。

## 技術細節

- `sai/runtime/outcome.py`，存放處 `data/outcomes/outcomes.jsonl`
- 路由：`POST /v1/runs/{run_id}/outcome`、`GET /v1/runs/{run_id}/outcome`
