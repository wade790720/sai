# 關鍵決策（人話版）

完整 ADR 在 `docs/source/DECISIONS.json`。以下為導讀。

| 決策 | 人話 | ADR |
|------|------|-----|
| Python-first Core | Core 以 Python 為主 | ADR-001 |
| 可替換模型 | 一律經 ModelRouter | ADR-002 |
| Universe 隔離 | 領域專長不塞爆 Core | ADR-003 |
| Sai 擁有記憶 | 換模型不丟連續性 | ADR-004 |
| UI 是心智之窗 | 不是普通後台 dashboard | ADR-005 |
| 保守自主 | 早期不亂自動執行高風險動作 | ADR-006 |
| Living Docs | `docs/source` 權威；UI 只是入口 | ADR-007 |
| Kernel / Workspace | 個人資料 ≠ Kernel | ADR-021 等 |
| Knowledge scope | Bundle 必有 scope | ADR-022 |
| Runtime 事件 | 可觀察執行流 | ADR-024 等 |

原則：**提案不是執行；Staging 不是正式知識；不完整歷史不能拿來自動學習。**
