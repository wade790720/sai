最後對照程式碼：2026-10-25，基線 8807db6

# 運作總覽

想從全貌逐層看到系統、實際旅程與證據，可以先看 [Sai 全貌 / Architecture Atlas](./architecture-atlas.md)。本頁原有分層與對話流程保留。

Sai 的能力分成七層。前六層是能力，第七層是介面。分層來源是 `docs/source/ROADMAP.yaml`（v3：七層之外還有六個目標，每個節點寫它服務哪個目標；規則見 ADR-078、ADR-079）。

| 層 | 做什麼 | 本手冊的頁面 |
|----|--------|--------------|
| 入口與感知 intake | 對話、附件、Read-Now、連接器 | — |
| 對話與推理 reasoning | 分類問題、組裝情境、選模型 | [認知迴圈](./cognitive-loop.md)、[Model Router](./model-router.md) |
| 知識與治理 knowledge | 匯入、檢索、成長、引用 | [Knowledge](./knowledge.md) |
| 自我與記憶 self | Personal Context、自我文件、每日 | [Personal Context](./personal-context.md) |
| 成長與行動 growth | Outcome、CASE/PATTERN、提案 | [Memory / Learning](./memory-learning.md)、[Self Review](./self-review.md) |
| 平台 platform | 事件、完整性、Workspace 邊界 | [資料邊界](../03-architecture/data-boundaries.md) |
| 介面 surface | V4 殼 `/next`、地圖、設定、文件入口 | [Legacy 路徑](../03-architecture/legacy.md) |

## 一次對話經過哪裡

圖：一句話走過哪幾層。實線是資料流向，虛線是旁邊記下的事。

```mermaid
flowchart LR
  subgraph surface[介面]
    UI[V4 首頁 /next]
  end
  subgraph reasoning[對話與推理]
    H[SaiCore.handle] --> Q{PERSONAL 或 WORLD}
    Q -->|PERSONAL：帶你的資料| CA[ContextAssembler]
    Q -->|WORLD：只帶語言偏好與技能| CA
    CA --> MR[ModelRouter]
  end
  subgraph data[知識與治理 · 自我與記憶]
    KN[(Knowledge)] -->|PERSONAL 才帶入| CA
    PC[(Personal Context)] -->|PERSONAL 才帶入| CA
  end
  subgraph growth[成長與行動]
    OUT[Outcome] --> CASE[CASE / PATTERN]
  end
  UI -->|POST /v1/chat| H
  MR -->|回答| UI
  UI -->|有用 / 沒用| OUT
  H -. Runtime History 事件 .-> EV[(平台：事件與完整性)]
```


1. 你在 V4 首頁（`/next`）送出一句話。
2. 本機 runtime 收到 `POST /v1/chat`，進 `SaiCore.chat`（HTTP 入口），再交給 `SaiCore.handle`（一輪的核心）。
3. `ContextAssembler` 先把問題分成 PERSONAL 或 WORLD（ADR-076）。
4. PERSONAL 問題帶入你的資料。WORLD 問題只帶語言偏好與啟用的技能。
5. `ModelRouter` 選供應商與模型（ADR-077）。
6. 每一步都發出 Runtime History 事件（ADR-024）。回答回到你。
7. 你可以標記回答有用或沒用。這會記成 Outcome。

## 地圖與狀態

每一層的節點與狀態，看開發版文件入口的 Roadmap 地圖（`docs/source/ROADMAP.yaml`）。實作真相只看 `docs/source/CURRENT_STATE.json`。地圖不是實作證明（ADR-078）。
