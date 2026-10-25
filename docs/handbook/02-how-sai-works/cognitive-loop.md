最後對照程式碼：2026-10-25，基線 8807db6

# 認知迴圈

## 設計迴圈與實際路徑

SPEC 的 `cognitive_loop` 列出九步：sense、understand、route、reason、decide、intervene、observe_outcome、evaluate、learn。這是設計方向。它不是九個獨立模組。

v0.1 的 Universe Router、Decision Orchestrator 與 Interrupt Manager 不在 runtime 路徑上。ROADMAP v2 把它們列為 exempt（ADR-078）。

## 一輪對話的實際路徑

`SaiCore.handle`（`sai/runtime/core.py`）照這個順序做：

```mermaid
flowchart LR
  Q[你的問題] --> C{PERSONAL 或 WORLD}
  C -->|PERSONAL| P[帶入你的資料]
  C -->|WORLD| W[只帶語言與技能]
  P --> R[ModelRouter]
  W --> R
  R --> A[回答]
  A --> L[跟你有關]
  A --> O[Outcome]
  O --> M[CASE / PATTERN]
```

1. **分類**：`classify_question` 用規則表分類，不呼叫模型（ADR-076）。
2. **組裝**：`ContextAssembler.assemble` 依類型組裝提示。
3. **選模型**：`ModelRouter.generate_request` 依能力與隱私選路線（ADR-077）。
4. **再關聯**：Librarian 在回答後判斷哪些筆記與你有關（ADR-076）。
5. **結果**：你給的回饋記成 Outcome（ADR-031）。
6. **學習**：可信的 Outcome 產生 CASE。重複的 CASE 產生 PATTERN 候選。

## 它對到哪幾層

- 分類、組裝、選模型、再關聯：對話與推理層。
- 帶入的資料：知識層與自我層。
- Outcome 與 CASE/PATTERN：成長層。
- 事件與完整性：平台層。

每一層的詳細狀態看 [能力地圖](../03-architecture/roadmap-map.md)。

## 不在迴圈裡的事

- v0.1 的 Universes（general、coding、lol、marketing）不參與回答。
- Sai 不會自己執行提案（ADR-032）。
- 對話預設不長出 Knowledge（ADR-064）。
