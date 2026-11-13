最後對照程式碼：2026-10-31

# Legacy 路徑（勿接錯線）

**狀態標籤：LEGACY。** 這些程式還在倉庫裡，但 `SaiCore` 不呼叫它們。

## 舊的 Python 模組

| 舊模組 | 位置 | 現行替代 |
|--------|------|----------|
| `LearningEngine`、`MemoryManager` | `sai/core/` | `sai/runtime/outcome.py`、`learning.py`、`memory.py`（ADR-031） |
| `UniverseRouter`、`DecisionOrchestrator`、`InterruptManager` | `sai/core/` | `ContextAssembler` + `ModelRouter`（ADR-023） |
| v0.1 Universes（general、coding、lol、marketing） | `sai/universes/` | 無；runtime 不使用 |

這些模組只剩舊 CLI（`sai/interfaces/cli/main.py`）在用。ROADMAP（v3）把它們列在 `exempt_keys`（ADR-078）。

## 目前的 UI 路由（`ui/src/App.tsx`）

| 路由 | 是什麼 | 狀態 |
|------|--------|------|
| `/` | V4 首頁與殼，含設定、知識、成長、開發版文件 | 現行 |
| `/next`、`/next/*` | 轉回 `/`，保留查詢字串與 hash | 轉址 |

`/map`、`/knowledge`、`/core-states`、`/shell`、舊的 `/settings`、舊的 `/docs` 都已移除。開發版的文件入口在 `/?view=docs`。

## 已移除的舊介面

以下路由與只服務它們的程式已不在倉庫裡：

- `/shell`
- 舊的 `/settings`
- `/knowledge`
- 舊的 `/docs`
- `/map`
- `/core-states`

## 規則

- 新功能不要延伸 LEGACY 模組。名字裡有 Learning 也不行。
- 先問兩件事：這條路有沒有經過 `SaiCore.chat` → `SaiCore.handle`？CURRENT_STATE 有沒有對應條目？
- 文件和程式不一致時，開問題給架構師。不要自己發明新的真相。
