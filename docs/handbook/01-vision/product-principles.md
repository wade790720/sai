# 產品原則（精簡）

來源：`docs/source/SPEC.yaml` principles + ADR。完整原文以 SPEC 為準。

> 這些原則背後的「為什麼」，以及功能決策過濾器與反目標，見
> [核心憲章 Core Charter](./core-charter.md)。

| 原則 | 白話 |
|------|------|
| Model Independence | 不綁單一廠商模型 |
| Universe Isolation | 領域專長在 Universe；Core 負責路由與編排 |
| Structured World State | 感知先正規化成結構化狀態（設計方向） |
| Sai-owned Memory | 記憶不依附單一對話模型 |
| Evidence-based Learning | 用紀錄與結果學習，不是偷偷改權重當 v0 主路徑 |
| Personal Data ≠ Kernel | 個人資料不可變成通用 Kernel 邏輯 |
| Controlled Intervention | 介入前經 Interrupt / 保守自主 |
| Progressive Autonomy | 先保守，高風險動作受限 |
| Constructive Dissent | 可反對，但要有理由 |
| Human UI i18n / Machine Canonical | UI 可多語；機器真相單一 canonical |
| Deferred Infrastructure | 未證明需要前，不先上重型 DB/向量庫 |

閱讀狀態時請同時看：**這條原則是「規範」還是「已完全實作」。**
