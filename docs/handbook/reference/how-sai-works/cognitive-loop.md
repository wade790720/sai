最後對照程式碼：2026-12-11，基線 a958b9d3

# 認知迴圈

## 設計迴圈與實際路徑

SPEC 的 `cognitive_loop` 列出九步：sense、understand、route、reason、decide、intervene、observe_outcome、evaluate、learn。這是設計方向。它不是九個獨立模組。

v0.1 的 Universe Router、Decision Orchestrator 與 Interrupt Manager 不在 runtime 路徑上。ROADMAP（v3）把它們列為 exempt（ADR-078）。

## 一輪對話的實際路徑

`SaiCore.handle`（`sai/runtime/core.py`；HTTP 入口 `SaiCore.chat` 會呼叫它）照這個順序做：

1. **分類。**`classify_question` 用規則表分類，不呼叫模型（ADR-076）。
2. **組裝。**`ContextAssembler.assemble` 依類型組裝提示。
3. **選模型。**`ModelRouter.generate_request` 依能力與隱私選路線（ADR-077）。
4. **再關聯。**Librarian 在回答後判斷哪些筆記與你有關（ADR-076）。
5. **結果。**你給的回饋記成 Outcome（ADR-031）。
6. **學習。**可信的 Outcome 產生 CASE。重複的 CASE 產生 PATTERN 候選。

圖：實際的六步，和 SPEC 九步的對應。decide 與 intervene 不在路徑上：Sai 不會自己改變系統，也沒有提案的路。

```mermaid
flowchart LR
  C[1 分類<br/>classify_question] --> A[2 組裝<br/>ContextAssembler]
  A --> R[3 選模型<br/>ModelRouter]
  R --> ANS[回答]
  ANS --> L[4 再關聯<br/>Librarian]
  L --> O[5 結果<br/>Outcome]
  O --> LE[6 學習<br/>CASE → PATTERN 候選]
  LE -. 下一輪的 Learned Experience .-> A
  S1[SPEC：sense · understand · route] -.- C
  S2[SPEC：reason] -.- R
  S3[SPEC：observe_outcome · evaluate · learn] -.- O
  S4[SPEC：decide · intervene<br/>不在 runtime 路徑]
```

## 它對到哪幾層

- 分類、組裝、選模型、再關聯：對話與推理層。
- 帶入的資料：知識層與自我層。
- Outcome 與 CASE/PATTERN：成長層。
- 事件與完整性：平台層。

每一層的詳細狀態看開發版文件入口的 Roadmap 地圖（`docs/source/ROADMAP.yaml`）。

## 不在迴圈裡的事

- v0.1 的 Universes（general、coding、lol、marketing）不參與回答。
- Sai 不會自己改原始碼或設定（核心原則 P11）。
- 對話預設不長出 Knowledge（ADR-064）。
