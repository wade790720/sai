最後對照程式碼：2026-10-25，基線 8807db6

# 產品原則

來源是 `docs/source/SPEC.yaml` 的 `principles`。完整原文以 SPEC 為準。原則背後的「為什麼」，見 [核心憲章 Core Charter](../../../handbook/core-charter.md)。

每條原則都是規範。「現況」欄說明它今天在程式裡怎麼成立。

| 原則 | 白話 | 現況 |
|------|------|------|
| Model Independence | 不綁單一廠商 | `ModelRouter` 與模型鏈（ADR-002、ADR-077） |
| Universe Isolation | 領域專長放在 Universe | 不在 runtime 路徑上；v0.1 Universes 只剩舊 CLI 使用（ADR-003、ADR-078）。這裡的 Universe 是舊的領域模組，不是星圖 |
| Structured World State | 感知先變成結構化狀態 | WorldState schema 存在，但不在對話路徑上 |
| Sai-owned Memory | 記憶不依附模型 | MemoryRecord 等檔案由 Sai 保存（ADR-004） |
| Evidence-Based Learning | 用紀錄與結果學習，不訓練權重 | CASE / PATTERN 與信任閘門（ADR-031） |
| Personal Data ≠ Kernel | 個人資料不能變成 Kernel 邏輯 | Workspace 由伺服器決定（ADR-021、ADR-062） |
| Controlled Intervention | 介入前要經過控制 | Interrupt Manager 不在 runtime 路徑上；提案不會自動執行（ADR-032） |
| Progressive Autonomy | 先保守，限制寫入與執行 | 沒有工具執行迴圈（ROADMAP 節點 `tool-loop` 是 future） |
| Constructive Dissent | 可以反對，但要有理由 | 規範；沒有專門的程式機制 |
| Human UI i18n / Machine Canonical | 介面多語，機器只用一種語言 | 介面有 zh-TW 與 en（ADR-009） |
| Deferred Infrastructure | 需要之前不上重型資料庫 | 仍是 YAML / JSON / JSONL；SQLite 切換是 future（ADR-059） |
| Evidence ≠ Belief | 證據和解讀分開 | Excerpt 與模型推論不是 Evidence（ADR-064、SPEC `knowledge_growth`） |
| Explanation ≠ Prediction | 解釋力和預測力分開 | 規範；預測帳本是 future |
| Triggered Discovery | 跨領域比較要有觸發 | 規範；ROADMAP 節點是 planned |
| Progressive Disclosure | 頂層只顯示概念 | 規範，給 Knowledge Lens 的呈現方式 |

閱讀時請分清楚：這條原則是規範，還是已經實作。
