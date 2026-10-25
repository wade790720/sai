# 願景總覽

> 核心初衷、邊界與開發治理：[核心憲章 Core Charter](./core-charter.md)。

**狀態標籤：** FUTURE / DESIGNED 與 CURRENT 必須分開讀

## 願景（意圖成為什麼）

Sai 要成為**可信的策略夥伴**（trusted strategic companion）：

- 看得懂你的世界裡什麼重要  
- 用你的知識參與思考  
- 敢建設性反對  
- 從結果學習  
- 模型可換、連續性仍在  

MVP 要證明一條安全的個人認知迴圈：

Know me → Use knowledge → Help me → Remember → Learn → Improve → Review → Propose → **Wait for approval**

隱喻：像一個**與你共同成長的活體生態系 / 個人世界**——這是概念隱喻，**不是**「產品必須做成生態缸 UI」的規格。

## 當前（已落地的大致形狀）

依 Living Docs 狀態（摘要，非取代 CURRENT_STATE）：

- 本地 **SaiCore** 對話 / 任務迴圈 + **ModelRouter**  
- **Personal Context**、**Knowledge**（staging → 明確啟用）、**Outcome / Memory**  
- **Runtime History** 與 **integrity**  
- **Self Review → Adjustment Proposal**（等人批准）  
- 多種 Provider 金鑰設定 UI  

## 未來（明確標 FUTURE）

- 完整 Self Model / Goal Model runtime  
- Knowledge Pack 安裝與跨人分享  
- Cognitive Module 掛載 / 可能的 Cognitive Economy  
- Proposal **Executor**（批准後才套用）  
- 多 Workspace 註冊與雲端多租戶（目前刻意不做）

```mermaid
flowchart LR
  subgraph now [CURRENT MVP]
    Core[SaiCore]
    PC[Personal Context]
    KN[Knowledge]
    Mem[Memory / Outcome]
    Prop[Proposal]
  end
  subgraph future [FUTURE]
    Pack[Knowledge Pack]
    Mod[Cognitive Modules]
    Exe[Proposal Executor]
    Mkt[Cognitive Economy]
  end
  now -.-> future
```

**問題這張圖回答：** 哪些是現在，哪些是以後？

## 下一步

- [信念](./beliefs.md) · [原則](./product-principles.md) · [Cognitive Economy](./future-cognitive-economy.md)
