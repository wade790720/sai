# Sai

Sai 是以使用者的知識為主體的個人智慧系統。它讓你累積的知識被喚回、理解、整理成筆記、跨書整理、連結、遷移與驗證，並以它為起點探索新知。模型可以替換，知識屬於你。產品說明在 [docs/handbook/what-is-sai.md](docs/handbook/what-is-sai.md)。

## 先讀什麼

1. [`AGENTS.md`](AGENTS.md)：改任何東西之前的工作規則。
2. [`docs/README.md`](docs/README.md)：文件地圖。手冊是解說，`docs/source/*` 是機器真相。
3. [`docs/source/BRIEF.md`](docs/source/BRIEF.md)：自動產生的現況摘要，開工只需要讀它和 `AGENTS.md`。
4. 機器真相：[`SPEC.yaml`](docs/source/SPEC.yaml)（應該是什麼）、[`CURRENT_STATE.json`](docs/source/CURRENT_STATE.json)（現在做到哪）、[`DECISIONS.json`](docs/source/DECISIONS.json)（為什麼）。這三份是索引，內容在 `docs/source/spec/`、`state/`、`decisions/`，用 `python scripts/ctx.py` 讀需要的部分。
5. [`docs/source/LOG.jsonl`](docs/source/LOG.jsonl)：發生過什麼。用 `python scripts/ctx.py log --n 5` 看最近幾筆，不要整份讀。

## 怎麼啟動

```bat
cd C:\Users\Wade_TPE\Documents\Sai\ui
npm install
npm run dev
```

`npm run dev` 會一起啟動本機 runtime（`127.0.0.1:8787`），介面在 `http://localhost:5173/`。直接執行 vite 不會啟動 runtime（TEST-ISOLATION-002）。

開發版才有的文件入口是 `/?view=docs`，正式建置沒有它。`/next` 會轉回 `/`，並保留查詢字串。

模型金鑰在介面的設定頁輸入，寫到 `.env.local`，不進 git。沒有金鑰也能用示範供應商啟動。

## 怎麼測試

需要 Python 3.11 到 3.13。

```bat
cd C:\Users\Wade_TPE\Documents\Sai
python -m pip install -r requirements.txt
python -m pip install -e .
pytest -q
```

前端：

```bat
cd C:\Users\Wade_TPE\Documents\Sai\ui
npm test
```

`npm test`、`npm run dev`、`npm run build` 會先自動產生 `ui/src/generated/docs.bundle.json`，這個檔不進 git。

改了 `docs/` 之後：`python scripts/validate_docs.py`。

## 資料在哪

全部在專案內的 `data/`，這是你的 Workspace：個人脈絡、知識、記憶、執行紀錄都是 append-only 的 JSONL 與 JSON 檔。備份就是複製這個資料夾。隔離測試與沙盒用自己的根目錄，不碰它。

## 倉庫地圖

- `sai/runtime/`：runtime 與 `SaiCore`（HTTP 入口 `SaiCore.chat`，一輪的核心 `SaiCore.handle`）。
- `sai/models/`：`ModelRouter`、供應商與模型鏈。
- `sai/knowledge/`、`sai/cognition/`：知識物件與成長。
- `ui/`：React 介面，V4 在 `/`。
- `docs/`：手冊與機器真相。
- `sai/core/`：v0.1 留下的模組。runtime 只用 `identity` 和 `event_bus`，`permissions` 目前沒有呼叫者，見 [Legacy 路徑](docs/handbook/reference/architecture/legacy.md)。

更多：[上手](docs/handbook/reference/developer/getting-started.md)、[倉庫地圖](docs/handbook/reference/developer/repository-map.md)、[架構圖](docs/handbook/reference/architecture/architecture.md)。
