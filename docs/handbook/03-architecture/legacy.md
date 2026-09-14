# Legacy 路徑（勿接錯線）

**狀態標籤：LEGACY / NOT WIRED TO CURRENT SAICORE PATH**

## 常見易混點

| 舊東西 | 位置（概念） | 現行替代 |
|--------|--------------|----------|
| `LearningEngine` + 舊 `MemoryManager` | `sai.core.*` + SQLite / 舊 episodes | `sai.runtime.outcome` + `sai.runtime.learning` + MemoryRecord JSONL |
| 僅 MOCK 的舊 UI 假後端 | `ui/src/lib/api.ts` 等 | AppShell → `runtimeApi` → `:8787`（指令路徑） |
| CORE-UI-001 SaiCorePage | 已 rollback | 現行 home 為 AppShell + live command |

## 規則

- **不要**在新功能預設延伸 LEGACY 模組「因為它看起來也有 Learning 字樣」。  
- 先問：這條路有沒有進 `SaiCore.handle`？有沒有 CURRENT_STATE 條目說 VERIFIED？

若發現文件與程式不一致，開問題給架構師，**不要默默發明新真相**。
