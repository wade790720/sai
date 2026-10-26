# KNOWLEDGE-LIBRARY-001 執行者報告

分支：`knowledge-library-001`（自 `main` 的 `3bab4d4` 開出）。未提交。

## 做了什麼

每一份來源有一個架位，永遠是領域、主題、來源三層。新檔 `sai/knowledge/library.py`。架位檔是該 Workspace 的 `library/shelves.jsonl`，append-only，一列 `{source_id, domain, topic, by, at, reason}`。最新一列為準；只要有 `by: owner`，之後的 `by: sai` 不追加、也不成為現況。

- 集合入庫成功就上架（啟用之前）。主題是路徑去掉檔名後的整段，所以 `課/週/章/檔案` 是一個主題 `課/週/章`，不是再往下長一層。沒有資料夾的來源用種類：網址、影片、檔案。
- 領域用這份來源的 Domain placement；沒有的話，用掛在這份來源上的概念的 placement；再沒有就是「未分類」。被拒絕的領域不當標籤，也不把 `dom_` id 顯示出來。
- 啟用（單份與整個集合）在 growth 之後再上架一次，所以新的 placement 看得到。Owner 已經改過的架位，這一步不改。
- `SaiCore.library` 掛上，並接到集合服務。
- 路由：`GET /v1/library`、`GET /v1/library/sources`、`GET /v1/library/sources/{id}`、`POST /v1/library/sources/{id}/shelf`。只讀這個 Workspace。別人的 id 是 404，回應裡沒有對方的 Workspace，也讀不到對方的正文。本機路徑不從來源頁出去（`safe_url`）。
- 來源頁有前 400 字摘要、原件連結、長出的概念與其他候選、被引用次數（同一個助理訊息只算一次）、附圖。搜尋比對標題與全文，不只摘要。

`CURRENT_STATE` 的 `knowledge-intake-pipeline` note 補了上面這一句。沒有新增 system 鍵。

審查後補上：暫存全文改看 manifest 的目的地，沒有 Workspace 戳記的只留給預設 Workspace；附圖的 `src` 只留 http(s)，路徑只留集合內的相對路徑；沒有 placement 就停在「未分類」，而且領域要屬於這個 Workspace；owner 與 sai 的讀寫放在同一把鎖裡；上架失敗只記日誌，不把已經成功的入庫或啟用改成失敗。

## 沒做什麼

- 沒有圖書館畫面、拖曳、模型呼叫，也沒有改原件。
- 沒碰受保護路徑（`ROADMAP.yaml`、手冊 00／01、`architecture.md`、`ui/src/features/dev-docs/**`、`scripts/validate_docs.py`）。
- 沒有改 SPEC。`knowledge_library` 仍是 planned。
- 沒有寫真的 `data/`，沒有動 8787 上的 runtime。
- 同主題的其他來源、引用過它的回答列表，留在圖書館畫面那張票。

## 要人決定什麼

ROADMAP 的 `knowledge-library` 節點沒有 `state_key`。新增 `systems.knowledge-library` 會過不了文件檢查，而 ROADMAP 這張票不能改。這一句因此寫在既有的 `knowledge-intake-pipeline`。若要獨立狀態，要由架構側補上 `state_key`。

SPEC 的 `knowledge_library.status` 仍是 planned。這張票沒有授權改 SPEC。

## 四項檢查

| 指令 | 結果 |
|---|---|
| `python scripts/validate_docs.py` | PASS（log corrections 4 findings，皆已由有效 supersession 修正） |
| `pytest -q` | 1 failed，3184 passed，1 skipped，1037.96s。失敗是 `test_scanner_and_cleanup_are_linear[fences]`：`finalize_citations` 0.189s → 1.980s（x10.5，上限 9），同一時間在跑 vitest 與 vite build。隔離重跑 14 passed，52.33s。圖書館斷言沒有失敗。 |
| `npx vitest run`（在 `ui`） | 190 passed；另外 10 個 `e2e/*.spec.ts` 被 vitest 載入而失敗（Playwright 的 `test()`）。此票未改 UI。`npx vitest run --dir src`：34 files，190 passed |
| `npx vite build`（在 `ui`） | 成功，17.34s。既有的 chunk 大於 500 kB 警告仍在 |
