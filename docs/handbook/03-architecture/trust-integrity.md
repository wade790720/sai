# 信任與歷史完整性（Trust / Integrity）

## 兩個不同維度

| 維度 | 例子 | 意思 |
|------|------|------|
| **final_status** | ok / degraded / error | 這次任務結果好不好 |
| **history_integrity** | COMPLETE / INCOMPLETE / UNKNOWN | 這次歷史紀錄可不可以拿來當證據 |

可以同時成立：

- `final_status = ok` 且 `history_integrity = INCOMPLETE`  
- `final_status = degraded` 且 `history_integrity = COMPLETE`

## 學習閘門

```mermaid
flowchart TD
  Run[Run 結束] --> Check{history_integrity}
  Check -->|COMPLETE| Learn[允許生成 CASE 等]
  Check -->|INCOMPLETE| Skip1[Outcome 可存；學習跳過]
  Check -->|UNKNOWN| Skip2[Outcome 可存；學習跳過]
```

**問題這張圖回答：** 為什麼「回答成功了」仍可能不學習？

規則：**缺證據 ≠ 完整。** 沒有完整性證明時不要假裝 COMPLETE。

## FOUNDATION-CORR

FOUNDATION-CORR-001 / 002 修正了持久化、隔離、DECLARED/INFERRED、完整性紀錄等問題。細節見 CURRENT_STATE 與 LOG；本頁只保留閱讀模型。
