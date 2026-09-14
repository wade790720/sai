# Memory / Learning（記憶與學習）

## 白話

- **Runtime History**：這次執行「發生過什麼」  
- **Outcome**：事後「結果如何」  
- **MemoryRecord**：Sai「決定留下的經驗」  

三者不要混成同一個東西。

## CASE → PATTERN → PROCEDURE

| 層級 | 何時 | 態度 |
|------|------|------|
| **CASE** | 一次可信結果 | 單次經驗 |
| **PATTERN CANDIDATE** | 重複類似可信 CASE | 候選模式，非永恆真理 |
| **PROCEDURE CANDIDATE** | 重複成功方法或明確策展 | 可複用做法候選 |

```mermaid
flowchart TD
  Out[Outcome] --> Trust{history_integrity COMPLETE?}
  Trust -->|否| Skip[學習跳過]
  Trust -->|是| Case[CASE OBSERVED]
  Case --> N{類似 CASE ≥ 門檻?}
  N -->|否| Stay[只保留 CASE]
  N -->|是| Pat[PATTERN CANDIDATE]
  Pat --> Hum[人工 CONFIRMED / REJECTED]
  Hum --> Proc[PROCEDURE 候選／策展]
```

**問題這張圖回答：** 為什麼一次失敗不會自動變成永遠正確的規則？

## 學習時如何用？

檢索到的經驗以 **Learned Experience** 區塊進入提示，並標成候選證據；refs 進 metadata，避免把整段私密內容亂寫進事件。

## LEGACY 警告

舊的 `LearningEngine` / `MemoryManager`（SQLite 等）標為 **LEGACY**，**不是**現行 SaiCore → MVP-004 學習主路徑。見 [legacy](../03-architecture/legacy.md)。

## 技術細節

- `sai.runtime.outcome`、`sai.runtime.learning`、`sai.runtime.memory`
- 信任閘門：`run_history_is_trustworthy(run_id)`
