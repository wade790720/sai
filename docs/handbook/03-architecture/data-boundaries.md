最後對照程式碼：2026-10-25，基線 8807db6

# 資料邊界

## 每一種資料各自一個存放處

| 名稱 | 回答的問題 | 存放處 | 不是什麼 |
|------|------------|--------|----------|
| SaiIdentity | Sai 是誰 | 設定檔 | 不是你的檔案 |
| ConversationSession | 這幾輪聊了什麼 | 記憶體 | 不是長期記憶（ADR-033） |
| Personal Context | 關於你的條目 | `data/context/items.jsonl` | 不是文件庫 |
| Self 敘述 | Sai 對一節的說法 | `data/context/narratives.jsonl` | 不是條目（ADR-075） |
| Workspace Knowledge | 你啟用的資料 | `data/knowledge/workspace/` | 不是執行紀錄 |
| Candidate | Sai 提議的新知識 | `data/cognition/` | 不是已確認的知識 |
| Excerpt 劃線 | 你標記的段落 | `data/highlights/excerpts.jsonl` | 不是證據（ADR-064） |
| Runtime History | 執行時的事件 | `data/events/runtime/` | 不是學到的經驗 |
| Outcome | 結果如何 | `data/outcomes/` | 不是提示全文 |
| MemoryRecord | 留下的經驗 | `data/memory/records/` | 不是歷史的複本 |
| Self Review | 檢視結論 | `data/reviews/` | 不是改碼 |
| Adjustment Proposal | 建議怎麼改 | `data/proposals/` | 不是執行（ADR-032） |

這些檔案都只追加。狀態改變寫成新的一行。

```mermaid
flowchart TB
  ID[SaiIdentity] --- Sess[ConversationSession]
  PC[Personal Context]
  KN[Workspace Knowledge]
  RH[Runtime History]
  OC[Outcome]
  MR[MemoryRecord]
  SR[Self Review]
  AP[Adjustment Proposal]
  RH --> OC
  OC --> MR
  RH --> SR
  OC --> SR
  SR --> AP
```

## 誰寫，誰讀

- Personal Context：你寫，或你確認 Sai 的提議。`ContextAssembler` 讀。
- Workspace Knowledge：啟用時寫。檢索讀。
- Candidate：只有 CognitivePlane 寫。確認與拒絕只有你能做。
- Runtime History：runtime 寫。學習閘門讀。
- Outcome：你的回饋寫。學習讀。
- Proposal：Self Review 寫 PROPOSED。你批准或拒絕。沒有程式讀了它就改系統。

## Workspace 邊界（ADR-021、ADR-062）

- 個人資料永遠不能變成 Kernel 邏輯。
- Workspace 由伺服器決定，不由瀏覽器決定。沒有標記的資料屬於 `workspace.local-default`。
- 讀別的 Workspace 的 id，回應和找不到一樣。
- 沙盒用自己的 `workspace.sandbox` 與自己的根目錄（ADR-069）。
- Workspace 註冊、Knowledge Pack 安裝、多租戶都還沒實作（CURRENT_STATE `not_implemented`）。

## 金鑰

- 金鑰只在本機 runtime 行程裡，存在 `.env.local`。
- 瀏覽器只呼叫本機 runtime（`ui/src/lib/runtimeApi.ts`，預設 `127.0.0.1:8787`）。
- 只有 runtime 透過 `ModelRouter` 呼叫模型供應商（ADR-023）。
