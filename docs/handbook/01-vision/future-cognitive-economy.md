# 未來：Cognitive Economy / Cognitive Modules

**狀態標籤：FUTURE — 這不是 MVP。尚未實作市集或模組安裝 runtime。**

## 想表達的概念（願景）

未來人們或許可以：

- 建立結構化的認知模組（某種「專家推理系統」）  
- 安裝、分享、掛載到自己的 Workspace  
- 形成知識包（Knowledge Pack）與模組經濟  

這對應 SPEC / ADR 中的：

- **Sai Kernel**（可重用契約）  
- **Sai Workspace**（個人認知環境）  
- **Knowledge Pack**（可攜策展知識）  
- **Template**（非個人可重用設定；預設不含憑證與私密記憶）

## 明確聲明

| 宣稱 | 真相 |
|------|------|
| 「已經有模組市集」 | **否** |
| 「已經能掛載第三方 Cognitive Module」 | **否** |
| 「Kernel / Workspace 邊界有 SPEC」 | **是（設計）** |
| 「目前 repo ≈ Kernel + 一個隱式 Workspace」 | **是（實作現況）** |

```mermaid
flowchart TB
  subgraph future [FUTURE 概念]
    Author[模組作者] --> Pack[Knowledge Pack / Cognitive Module]
    Pack --> Store[可能的分享 / 市集]
    Store --> WS[使用者 Workspace]
  end
  subgraph now [CURRENT]
    Local[本機隱式 Workspace]
    Core[Sai Kernel 契約 / 程式]
  end
  future -.->|尚未打通| now
```

**問題這張圖回答：** 為什麼文件裡會提到市集，但產品現在卻沒有商店按鈕？

回到 [願景總覽](./vision.md)。
