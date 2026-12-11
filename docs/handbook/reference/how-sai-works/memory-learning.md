最後對照程式碼：2026-10-25，基線 8807db6

# Memory / Learning（記憶與學習）

## 三件不同的事（ADR-031、MVP-004）

- **Runtime History。**這一輪發生過什麼事件。
- **Outcome。**事後結果如何，例如你標記「有用」。
- **MemoryRecord。**Sai 決定留下的經驗。

## CASE → PATTERN → PROCEDURE（ADR-031）

| 層級 | 怎麼產生 | 狀態 |
|------|----------|------|
| CASE | 一個可信 run 的 Outcome，自動產生 | 永遠是 OBSERVED |
| PATTERN | 至少 2 個獨立 run 的相似 CASE，自動產生 | CANDIDATE |
| PROCEDURE | 舊資料才有，現在沒有路徑建立 | CANDIDATE |

- 「相似」是同一 Workspace、同一結果類型、同一能力。不用 embeddings。
- 「獨立」看來源 run。同一個 run 的兩筆 CASE 只算一次。
- 只有 Runtime History 是 COMPLETE 時才學習。見 [信任與完整性](../architecture/trust-integrity.md)。
- PATTERN 和 PROCEDURE 停在 CANDIDATE。確認與拒絕的路由（`PATCH /v1/memory/{id}`）在 SAI-459 刪掉了，現在沒有路徑能改它們的狀態。

圖：三條流怎麼變成經驗。只有可信的 run 才學習；自動產生的最多到 PATTERN 候選。

```mermaid
flowchart LR
  RH[(Runtime History<br/>發生了什麼)] -->|COMPLETE 才可信| G{信任閘門}
  OC[(Outcome<br/>你的評價)] --> G
  G -->|可信的 Outcome + run| CASE[CASE · OBSERVED]
  CASE -->|至少 2 個獨立 run 相似| PAT[PATTERN · CANDIDATE]
  REF[每日回顧的一句話<br/>REFLECTION Outcome，沒有 run] -. 不進學習 .-> G
  CASE --> LE[Learned Experience 區塊<br/>最多 3 CASE · 2 PATTERN · 1 PROCEDURE]
  PAT --> LE
```

## 每日回顧與 CASE（ADR-065、ADR-068）

- 回顧裡「學到的一句話」記成 REFLECTION Outcome。它沒有 run，不進學習。
- 只有你明確要求，Sai 才從當天回顧建立一筆 CASE（`POST /v1/daily/{date}/review/case`）。獨立性看日期。

## 每日想起（DAILY-RECALL-001，SPEC `daily_sync.recall`）

Sai 每天最多拿一段舊劃線問你一次：你用上了嗎？

- 只選這個 Workspace 的有效劃線。
- 這段劃線上次被想起（或建立）至少是 14 天前。
- 先選和今天計畫有關的，再選未歸檔的，最後選最舊的。
- 你回答 USED、NOT_USED 或 NOT_NEEDED。
- NOT_NEEDED 會刪除這段劃線。
- 第一個回答算數。回答記在當天回顧裡。
- 不呼叫模型。

## 學到的經驗怎麼用

PERSONAL 問題的提示有一個 Learned Experience 區塊。它最多帶 3 筆 CASE、2 筆 PATTERN、1 筆 PROCEDURE。被拒絕的紀錄不會出現。這些只是候選證據，不是事實。

## 記憶形成與動態更新

發生過什麼、結果如何，以及值得保留什麼經驗，應分開處理。一次經驗可以留下個案，多次獨立經驗才可能支持模式；候選模式仍需要確認，不能自動變成定論。

人會改變。同一個人在工作、家庭與創作中，也可能有不同的優先順序。更新理解時，應保留先前的認識、改變的依據與時間，而不是悄悄覆寫歷史，或用過去的標籤限制現在的人。

使用者應能知道 Sai 推測了什麼，並更正、拒絕或刪除可管理的內容。個人理解用來改善協作與建議，不用於未經同意的敏感特徵推斷或操控。

## 已刪的 Self Review 與提案

Sai 曾經會檢視自己最近的結果，再提出調整提案。SAI-459（2026-12-11）刪掉了這條路，現在沒有畫面或路由會產生新的檢視或提案。舊資料還在：

- `data/reviews/` 和 `data/proposals/` 照樣讀進來，數量出現在 `/v1/status`。
- `GET /v1/reviews/{id}` 還能讀一筆舊的檢視紀錄。
- `generate_self_review()`（`sai/runtime/self_review.py`）只剩 `scripts/data_compat_fixtures.py` 用它產生測試資料。

## Legacy

舊的 `LearningEngine` 與 `MemoryManager`（`sai/core/`）不在 runtime 路徑上。見 [Legacy 路徑](../architecture/legacy.md)。

## 技術細節

- `sai/runtime/outcome.py`、`learning.py`、`memory.py`、`daily.py`
- 信任閘門：`run_history_is_trustworthy(run_id)`
