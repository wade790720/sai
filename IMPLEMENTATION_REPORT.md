# Sai v0.1 Implementation Report

**Project location:** `C:\Users\Wade_TPE\Documents\Sai`

**Status:** End-to-end runnable (Sense → Route → Decision → Interrupt → Memory)

---

## 1. 實際建立了哪些資料夾

```
C:\Users\Wade_TPE\Documents\Sai
├── config\
├── sai\
│   ├── core\          (identity, context_manager, universe_router, event_bus,
│   │                   orchestrator, interrupt_manager, memory_manager,
│   │                   learning_engine, permissions)
│   ├── perception\    (windows, screen, process, api)
│   ├── world\world_state\
│   ├── models\        (router, local, cloud)
│   ├── memory\        (working / episodic / semantic / procedural / personal concepts)
│   ├── universes\     (general, lol, coding, marketing + knowledge/memory/skills/tools/agents)
│   └── interfaces\    (cli, overlay placeholder, voice placeholder)
├── data\              (memory, logs, events, outcomes, cache)
├── scripts\
└── tests\
```

---

## 2. 實際建立了哪些主要檔案

| 類別 | 檔案 |
|------|------|
| 入口 | `sai/__main__.py`, `start_sai.bat`, `start_sai.ps1` |
| 設定 | `config/sai.yaml`, `config/models.yaml`, `config/permissions.yaml`, `.env.example` |
| Core | `sai/core/*/__init__.py`（Identity / Router / EventBus / Orchestrator / Interrupt / Memory / Learning / Permissions） |
| Perception | `sai/perception/sense.py`, `windows`, `process`, `screen`, `api`（含 LOL Live Client） |
| World | `sai/world/world_state/__init__.py`（Pydantic WorldState） |
| Universes | `sai/universes/base.py` + general / lol / coding / marketing |
| Models | `sai/models/__init__.py`（ModelRouter + mock / OpenAI-compatible / Hermes stub disabled） |
| CLI / Doctor | `sai/interfaces/cli/main.py`, `sai/doctor.py` |
| 測試 | `tests/test_*.py`（7 個測試檔） |
| 文件 | `README.md`, 本報告 `IMPLEMENTATION_REPORT.md` |
| 依賴 | `requirements.txt`, `pyproject.toml` |

---

## 3. 目前架構圖

```
Perception (Windows / Process / Screen / LOL API)
        │
        ▼
   WorldState (typed schema)
        │
        ▼
 Universe Router (config/sai.yaml rules)
        │
        ▼
 Active Universe.analyze() → produce_decision()
        │
        ▼
 Interrupt Manager (L0–L3 scoring)
        │
        ▼
 Decision Orchestrator → Event Bus + Logs + Memory + Learning Engine
        │
        ▼
 CLI (run / status / doctor / world / memory / …)
```

Sai Core 不內建領域知識；LOL / Coding / Marketing 能力在各自 Universe。

---

## 4. 完成的功能

- Windows active window / foreground process / running processes
- Screen capture abstraction（`capture_screen` / `capture_active_window`）
- WorldState schema（Pydantic）
- Deterministic Universe Router（規則在 `config/sai.yaml`）
- Universes：general / lol / coding / marketing（一致介面）
- LOL Live Client Data API（timeout + exception + mock fallback）
- Decision + Interrupt Manager（集中 scoring）
- Event Bus（輕量 pub/sub）
- Memory：Working / Episodic(SQLite+JSONL) / Semantic / Procedural / Personal
- Learning Engine：DecisionRecord + outcome CLI + 統計
- Permission / Guardian Mode（預設 restricted）
- Model Router（rule-based；無 key 時 mock；本機 OpenAI-compatible 可連）
- CLI：`run` / `status` / `doctor` / `world` / `memory` / `universes` / `test-perception` / `record-outcome`
- 啟動腳本：`start_sai.bat` / `start_sai.ps1`
- pytest 基礎測試（14 passed）
- Logging 至 `data/logs`（含 redact）

---

## 5. 尚未完成的功能

- Overlay / Voice 介面（僅預留）
- Outcome 自動推斷（目前 CLI 手動 `record-outcome`）
- 模型微調 / Knowledge Graph
- 豐富 LOL coaching / Coding 深度工具
- Guardian 主動守護行為（目前僅觀察/建議/記錄）
- Hermes 整合（**v0.1 刻意忽略 / out of scope**）

---

## 6. 用了哪些 Python package

- pydantic
- PyYAML
- httpx
- Pillow
- click
- rich
- python-dotenv
- pywin32（Windows）
- pytest（dev）

---

## 7. Hermes 是否正常

**Ignored / out of scope for v0.1.**

使用者確認 Hermes 相關假設有誤，不應再投入偵測或整合。  
`sai doctor` 以 warn 標示「ignored」；`sai status` 顯示 `IGNORED (v0.1 out of scope)`。  
`config/models.yaml` 中 Hermes provider 已 `enabled: false`。

---

## 8. Local model / Qwen 是否已連接

- 本機存在 OpenAI-compatible endpoint（偵測時曾為 reachable，常見於 Ollama `http://127.0.0.1:11434/v1`）。
- Model Router 會優先嘗試 local；不可用時 **mock fallback**，不阻塞啟動。
- 未強制下載大型模型。

---

## 9. LOL API 是否測過

已測。非對局中時 Live Client API timeout / 不可用 → **mock_fallback**，系統不 crash。  
對局中可走 `https://127.0.0.1:2999/liveclientdata/allgamedata`（verify_ssl=false、timeout 可設定）。

---

## 10. 有哪些 mock / fallback

| 元件 | Fallback |
|------|----------|
| LOL Live Client API | mock gamedata + structured summary |
| Model Router | MockProvider 永遠可用 |
| Local / cloud model | 連線失敗 → mock |
| Hermes | disabled / ignored |
| Screen capture active window | 失敗則 full-screen |
| Active window (非 Win) | 回傳 error 標記，不崩潰 |
| Outcome | CLI 手動輸入 |

---

## 11. 如何啟動 Sai

```bat
cd C:\Users\Wade_TPE\Documents\Sai
start_sai.bat
```

或：

```bat
python -m sai run --once
python -m sai run --loop
```

---

## 12. 如何停止 Sai

- `--once`：一輪結束自動停止
- `--loop`：終端 `Ctrl+C`

---

## 13. 如何跑 doctor

```bat
cd C:\Users\Wade_TPE\Documents\Sai
python -m sai doctor
```

---

## 14. 如何跑 test

```bat
cd C:\Users\Wade_TPE\Documents\Sai
pip install -r requirements.txt
pip install -e .
pytest -q
```

---

## 15. 下一階段最合理做什麼

1. **LOL Universe 加深**：對局中真實 API → 更有用的 rule-based coaching（仍 read-only）
2. **Interrupt UX**：L2/L3 的輕量 overlay 或系統通知（仍經 Interrupt Manager）
3. **Outcome 半自動**：簡單 CLI 提示 + 後續從使用者回饋學習規則權重
4. **Coding Universe**：從 window title / cwd / git 產出更有用的上下文建議
5. （之後再談）真正的本地 Qwen 任務分流與 Hermes — **僅在使用者明確要求時**

---

## 16. 技術債與風險

| 項目 | 說明 |
|------|------|
| Process list 體積 | 已在寫入 memory 時截斷至 40；perception 仍可取較多 |
| Routing 僅字串匹配 | 足夠 v0.1；複雜情境可能誤路由 |
| Interrupt 權重固定 | 尚未依 outcome 自動調參 |
| Screen capture 預設不進主迴圈 | 避免 I/O 與隱私成本；介面已就緒 |
| Guardian WRITE/EXECUTE | 僅 policy 層；尚無互動式 approval UI |
| 編碼 | Windows console 對部分 Unicode 可能顯示異常；訊息已改 ASCII 為主 |

---

## Design notes（未偷偷改架構）

| Original design | Issue | Workaround | Future recommendation |
|-----------------|-------|------------|------------------------|
| Hermes 為可調用 runtime | 使用者指出 Hermes 假設錯誤 | v0.1 標為 ignored；provider disabled | 僅在明確需求時再接 |
| 完整 process list 進 memory | 單筆 episode 過大 | 持久化截斷 40 | 只存與路由相關 process signals |
| Guardian 預設 | 初版 config 曾誤為 assistant | 已改回 `mode: guardian` | 維持 |

---

## Verification snapshot (implementation time)

- `pytest -q` → **14 passed**
- End-to-end：`python -m sai run --once` 可完成 Perception → coding/lol/general 路由 → Decision → Interrupt → Memory
- Doctor：optional 元件以 warn 呈現，**0 fail** 為目標

---

SAI_V0_1_IMPLEMENTATION_COMPLETE
