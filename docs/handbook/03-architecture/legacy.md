最後對照程式碼：2026-10-25，基線 8807db6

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
| `/next` | V4 首頁與殼，含設定、知識、成長 | 現行；等 Owner 驗收 |
| `/` | 舊首頁 `SaiHome` | 驗收後由 V4 取代 |
| `/map` | 架構地圖 | 現行 |
| `/knowledge` | 3D Knowledge Lens | 退役（Owner 2026-10-26，ADR-080）；程式隨 LEGACY-ROUTES-REMOVAL 移除 |
| `/core-states` | `CoreStatesPreview` 預覽頁 | 預覽 |
| `/shell` | 舊的 mock `AppShell` | Legacy |
| `/settings` | 舊設定頁 `ProviderKeysPage` | Legacy |
| `/docs` | 舊文件入口，只在開發版 | Legacy |

開發版的文件入口在 `/next?view=docs`（SPEC `dev_docs_portal`）。

## LEGACY-ROUTES-REMOVAL 會移除的東西

這張票還開著，現在不改程式（CURRENT_STATE `next_priorities`）。`/` 切換到 V4 的那天，以下一起移除：

- `/shell`
- 舊的 `/settings`
- `/knowledge` 裡的 RelationshipExplorer
- 舊的 `/docs`

連同它們的 7 個下拉選單：

1. shell 路由的選單。
2. 新增引擎的供應商選單。
3. 新增引擎的模型選單。
4. Candidate 掛載選單。
5. 到 7. RelationshipExplorer 的 4 個控制項。

## 規則

- 新功能不要延伸 LEGACY 模組。名字裡有 Learning 也不行。
- 先問兩件事：這條路有沒有經過 `SaiCore.chat` → `SaiCore.handle`？CURRENT_STATE 有沒有對應條目？
- 文件和程式不一致時，開問題給架構師。不要自己發明新的真相。
