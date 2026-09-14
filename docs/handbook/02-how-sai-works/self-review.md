# Self Review 與安全自我改進

## 白話

Sai 可以看自己「做得怎麼樣」（用可觀察的 run / outcome 欄位），然後提出**調整提案**。  
它**不能**在 MVP 裡自動改自己的原始碼或設定。

## 三個層級（意圖）

| Level | 意思 | MVP |
|-------|------|-----|
| 1 Runtime adaptation | 例如 fallback 到 mock | 有限存在 |
| 2 持久設定變更 | 提案 + 人批准 | **提案有；套用無** |
| 3 原始碼變更 | 未來：分支 / 測試 / diff / 批准 | **FUTURE** |

```mermaid
flowchart LR
  Obs[觀察 Runs / Outcomes] --> Rev[Self Review]
  Rev --> Prop[Adjustment Proposal PROPOSED]
  Prop --> Hum{人類}
  Hum -->|APPROVED| Wait[等待未來 Executor]
  Hum -->|REJECTED| Stop[結束]
  Wait -.->|NOT IMPLEMENTED| Exe[自動套用]
```

**問題這張圖回答：** 「Sai 會自我改進」現在實際停在哪一步？

## 技術細節

- `sai.runtime.self_review`、`sai.runtime.proposal`
- `status=APPLIED` 在 schema 可能存在，但**沒有寫入路徑**（CURRENT_STATE）
- 不信任的 run 不當成負面證據亂學
