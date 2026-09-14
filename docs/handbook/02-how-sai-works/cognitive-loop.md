# 認知迴圈

## SPEC 概念迴圈（設計）

SPEC 描述的認知迴圈：

Sense → Understand → Route → Reason → Decide → Intervene → Observe Outcome → Evaluate → Learn

這是**概念推理迴圈**，不代表每一段今天都是獨立大型模組。

## 研究向迴圈（若出現在文件中）

Discovery → Understanding → Falsification → Selection → Outcome → Learning

同樣是概念框架。

## MVP 實際主路徑（簡化）

```mermaid
sequenceDiagram
  participant U as User
  participant C as SaiCore
  participant A as ContextAssembler
  participant R as ModelRouter
  participant P as Provider
  participant H as Runtime History
  U->>C: 請求
  C->>A: 組裝 Identity/Session/PC/Knowledge/Memory
  A-->>C: 提示與 refs
  C->>R: generate
  R->>P: 呼叫模型
  P-->>R: 文字
  R-->>C: ModelResponse
  C->>H: RuntimeEvents
  C-->>U: SaiResponse
```

**問題這張圖回答：** 一次請求在程式裡大概怎麼走？

感知（Perception）/ WorldState / Universe Router 等模組**有程式或部分驗證**，但未必已全部綁進目前 AppShell → SaiCore 主路徑。狀態以 `/docs/state` 為準。
