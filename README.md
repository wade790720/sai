# Sai v0.1

**Project location:**

`C:\Users\Wade_TPE\Documents\Sai`

## Agent / continuity entry

Before changing Sai, read:

1. `AGENTS.md`
2. `docs/source/SPEC.yaml`
3. `docs/source/CURRENT_STATE.json`
4. recent `docs/source/LOG.jsonl`

Append session history with:

`python scripts/devlog.py add ...`

Human Living Documentation portal (same React app): `/docs`

Canonical machine sources stay under `docs/source/`. Generated UI bundle: `ui/src/generated/docs.bundle.json` (do not edit).

---

## Sai 是什麼

Sai 不是一般聊天機器人。

Sai 是一個長期常駐的 **Personal Cognitive OS**，核心閉環為：

Sense → Understand → Route → Reason → Decide → Intervene → Observe Outcome → Evaluate → Learn

Sai Core 本身不精通 LOL / Coding / Marketing；它只負責感知、路由、介入判斷、記錄與學習循環。專業能力放在各自的 Universe。

---

## v0.1 目前能做什麼

1. 讀取 Windows active window / foreground process / running processes
2. 依設定檔規則路由到 `general` / `lol` / `coding` / `marketing`
3. 每個 Universe 具備一致介面（knowledge / memory / skills / tools / agents）
4. 產生 Decision / Suggestion
5. 經 Interrupt Manager 決定 L0–L3 介入等級
6. 記錄 World State、建議、（可手動）Action / Outcome
7. 下次可讀取過去 episodic memory 與學習統計

## v0.1 還沒做什麼

- 真正的模型微調 / Knowledge Graph
- Overlay / Voice 介面
- 自動推斷使用者行動與 Outcome
- 自動操作遊戲或滑鼠
- Guardian Mode 的主動守護行為（目前為 restricted 觀察/建議）
- 完整 Hermes agent 工作流整合（目前為可偵測的 runtime adapter）

---

## Human Interface (UI shell)

```bat
cd C:\Users\Wade_TPE\Documents\Sai\ui
npm install
npm run dev
```

`npm run dev` 會自動啟動 runtime（:8787）；直接執行 vite 或其他方式啟動則什麼都不啟動（TEST-ISOLATION-002）。背景感知迴圈 `python -m sai run --loop` 自 2026-09-25 起不再自動啟動（早期構想，紀錄目前沒有功能使用）。UI 資料仍為 Demo／模擬，尚未串接 Python backend。詳見 `ui\UI_IMPLEMENTATION.md`。

## 如何啟動

建議入口（UI + Sai core loop）：

```bat
cd C:\Users\Wade_TPE\Documents\Sai\ui
npm run dev
```

僅 CLI：

```bat
cd C:\Users\Wade_TPE\Documents\Sai
python -m sai run --once
python -m sai run --loop
```

## 如何停止

- UI：在跑 `npm run dev` 的終端按 `Ctrl+C`（會一併停止它自動啟動的 runtime）
- `--once`：執行一輪後自動結束
- 單獨 `--loop`：在終端按 `Ctrl+C`

## 常用指令

```bat
python -m sai status
python -m sai doctor
python -m sai world
python -m sai memory
python -m sai universes
python -m sai test-perception
python -m sai record-outcome <episode_id> positive
```

## 如何測試

```bat
cd C:\Users\Wade_TPE\Documents\Sai
pip install -r requirements.txt
pip install -e .
pytest -q
```

## 資料與 Log 位置

全部在專案內：

- 資料：`C:\Users\Wade_TPE\Documents\Sai\data`
- Memory DB：`data\memory\sai_memory.db`
- Logs：`data\logs\system.log` / `events.jsonl` / `decisions.jsonl` / `errors.log`

## 如何新增 Universe

1. 在 `sai/universes/<name>/` 建立套件，實作 `Universe` 介面（見 `sai/universes/base.py`）
2. 準備 `knowledge/` `memory/` `skills/` `tools/` `agents/`
3. 在 `sai/universes/__init__.py` 的 `discover_universes()` 註冊
4. 在 `config/sai.yaml` 的 `routing.rules` 加匹配規則

## 安裝

```bat
cd C:\Users\Wade_TPE\Documents\Sai
python -m pip install -r requirements.txt
python -m pip install -e .
```

可選：複製 `.env.example` 為 `.env` 並設定本機模型 endpoint。沒有 API Key 也能用 mock provider 啟動。
