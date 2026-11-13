最後對照程式碼：2026-10-25，基線 8807db6

# 信任與歷史完整性

## 兩個不同的維度（ADR-030）

| 維度 | 值 | 意思 |
|------|----|------|
| final_status | ok / degraded / error | 這一輪的任務結果 |
| history_integrity | COMPLETE / INCOMPLETE / UNKNOWN | 這一輪的紀錄能不能當證據 |

兩者互相獨立。這些組合都可能成立：

- `final_status = ok`，而 `history_integrity = INCOMPLETE`。
- `final_status = degraded`，而 `history_integrity = COMPLETE`。

## 怎麼證明完整

- 每一輪結束時，runtime 寫一筆 RunIntegrityRecord 到 `data/events/runtime-integrity/`。
- 這筆紀錄只有結構計數，例如預期的事件數與最大序號。它沒有提示、回答或個人內容。
- 讀取時，Sai 比對兩件事：實際存下的序號有沒有缺口，以及這筆紀錄本身是否已寫入磁碟。
- 沒有紀錄、也看不出缺口的舊 run，結果是 UNKNOWN，不是 COMPLETE。

規則：缺少證據不等於完整。

## 學習閘門

```mermaid
flowchart TD
  Run[Run 結束] --> Check{history_integrity}
  Check -->|COMPLETE| Learn[允許生成 CASE 等]
  Check -->|INCOMPLETE| Skip1[Outcome 可存；學習跳過]
  Check -->|UNKNOWN| Skip2[Outcome 可存；學習跳過]
```

- `run_history_is_trustworthy(run_id)` 是唯一的閘門（ADR-031）。
- Self Review 對每一個 run 個別使用這個閘門（ADR-032）。
- 不可信的 run 不會被當成負面證據。

## 寫入失敗要看得見（ADR-029）

- 持久寫入失敗時，store 丟出 `PersistenceError`，不吞掉錯誤。
- runtime 回應 500，不回應 200。

## Workspace 與 run 的擁有權（ADR-062）

- 一個 run 只有在它的事件還在、而且擁有者相符時，才看得到、寫得進。
- 事件全部遺失的 run，對所有 Workspace 都像不存在。
