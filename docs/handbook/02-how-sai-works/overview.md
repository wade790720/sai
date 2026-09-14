# 運作總覽

**狀態標籤：** 概念層（LEVEL 1）+ 實作對照（LEVEL 2）

## LEVEL 1 — 新手視圖

一次「請 Sai 幫忙」大致經過：

1. **Personal Context** — 你是誰、在乎什麼（明確說過的優先）  
2. **Workspace Knowledge** — 你給過、並啟用的資料  
3. **Learned Experience** — 過去可信的 CASE / PATTERN（候選證據，不是絕對真理）  
4. **Sai Core** — 組裝提示、呼叫模型、發出事件  
5. **Model Router** — 選 Provider（例如 Qwen）  
6. **回應** — 回到你  
7. **Outcome** — 事後這次好不好  
8. **Runtime History** — 這次實際發生過的事  
9. **Self Review / Proposal** — 可選的自我檢視與改進提案  

```mermaid
flowchart LR
  PC[Personal Context] --> Core[Sai Core]
  KN[Knowledge] --> Core
  LE[Learned Experience] --> Core
  Core --> MR[ModelRouter]
  MR --> Out[回應]
  Out --> OC[Outcome]
  OC --> Mem[Memory]
  Core --> Hist[Runtime History]
  Hist --> Review[Self Review]
  Review --> Prop[Proposal]
```

**問題這張圖回答：** 幫我回答的當下，Sai 大概看了哪些東西？

## LEVEL 2 — 技術對照（精簡）

| 概念 | 目的 | 持久化（典型） | 範圍 | 狀態 |
|------|------|----------------|------|------|
| SaiIdentity | Sai 是誰 | 設定 / identity | 系統 | VERIFIED（單例） |
| ConversationSession | 短期對話 | 記憶體（有界） | 行程 | VERIFIED |
| Personal Context | 個人情境 | JSONL store | Workspace | VERIFIED |
| Workspace Knowledge | 啟用後知識 | Knowledge bundles | Workspace / staging | PARTIAL→MVP 檢索 VERIFIED |
| Runtime History | 執行事件 | `data/events/runtime/` | run | VERIFIED |
| Outcome | 結果 | `data/outcomes/` | Workspace | VERIFIED |
| MemoryRecord | 經驗 | `data/memory/records/` | Workspace | VERIFIED |
| Self Review | 檢視 | review store | Workspace | VERIFIED |
| Adjustment Proposal | 提案 | `data/proposals/` | Workspace | VERIFIED |
| Proposal Executor | 自動套用 | — | — | **NOT_IMPLEMENTED** |

程式入口多在 `sai/runtime/`（`core.py`、`personal_context.py`、`learning.py`、`self_review.py`、`proposal.py`…）。

## 深入

- [認知迴圈](./cognitive-loop.md)
- [資料邊界](../03-architecture/data-boundaries.md)
