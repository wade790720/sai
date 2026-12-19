最後對照程式碼：2026-10-25，基線 8807db6

# 資料邊界

## 每一種資料各自一個存放處

| 名稱 | 回答的問題 | 存放處（`data/` 下） | 不是什麼 |
|------|------------|--------|----------|
| SaiIdentity | Sai 是誰 | 設定檔 | 不是你的檔案 |
| ConversationSession | 這幾輪聊了什麼 | 記憶體 | 不是長期記憶（ADR-033） |
| Personal Context | 關於你的條目 | `context/items.jsonl` | 不是檔案庫 |
| Self 敘述 | Sai 對一節的說法 | `context/narratives.jsonl` | 不是條目，只讀舊資料（ADR-120） |
| Workspace Knowledge | 已啟用的資料，你放進來的到達時就啟用 | `knowledge/workspace/` | 不是執行紀錄 |
| Candidate | Sai 提議的新知識 | `cognition/` | 不是已確認的知識 |
| Excerpt 劃線 | 你標記的段落 | `highlights/excerpts.jsonl` | 不是證據（ADR-064） |
| Runtime History | 執行時的事件 | `events/runtime/` | 不是學到的經驗 |
| Outcome | 結果如何 | `outcomes/` | 不是提示全文 |
| MemoryRecord | 留下的經驗 | `memory/records/` | 不是歷史的複本 |
| Self Review／提案（舊資料） | 舊的檢視結論與調整提案 | `reviews/`、`proposals/` | SAI-459 已刪，SAI-651 刪掉讀取的程式，舊檔案留在磁碟上 |

`data/` 下的檔案只追加，狀態改變寫成新的一行。

```mermaid
flowchart TB
  ID[SaiIdentity] --- Sess[ConversationSession]
  PC[Personal Context]
  KN[Workspace Knowledge]
  RH[Runtime History]
  OC[Outcome]
  MR[MemoryRecord]
  RH --> OC
  OC --> MR
```

## 誰能改狀態

- Candidate：你可以拒絕（`POST /v1/growth/candidates/{id}/reject`）。確認與修改的路由在 SAI-459 刪掉了。
- PATTERN 與 PROCEDURE：停在 CANDIDATE。確認與拒絕的路由在 SAI-459 刪掉了，現在沒有路徑能改它們的狀態（ADR-031）。

## Workspace 邊界（ADR-021、ADR-062）

- 個人資料永遠不能變成 Kernel 邏輯。
- Workspace 由伺服器決定，沒有標記的資料屬於 `workspace.local-default`。
- 讀別的 Workspace 的 id，回應和找不到一樣。
- Workspace 註冊、Knowledge Pack 安裝、多租戶都還沒實作。

## 金鑰

- 金鑰只在本機 runtime，存在 `.env.local`。
- 瀏覽器只呼叫本機 runtime，只有 runtime 呼叫供應商（ADR-023）。
