# ESSENCE-SYNTHESIS-001 執行者報告

分支：`essence-synthesis-001`（自 `semantic-extraction-002` 的 `2fbd35a` 開出）。這張票單獨一個 commit，不推送。

## 做了什麼

同一個主題，或單獨一份來源，可以做一次本質萃取。回覆是一段邏輯，加上每篇一個立場。立場的來源 id 必須在這次目錄裡，否則丟掉。邏輯段是空的就整次不算結果。

- `sai/runtime/essence.py`：目錄最多 8 篇，每篇最多 1,200 字，一次 JSON，不存檔、不改寫。用既有的 FAST capability，沒有新增能力。
- `POST /v1/essence`，本體是 `{source_ids | topic, question?}`。不在這個 Workspace 的來源不會進目錄。超過 8 篇只讀前 8 篇，回應標 `truncated`。
- 圖書館：選了主題就有「萃取本質」；來源抽屜也有。結果面板在圖書館裡，一段邏輯、一列一篇立場。
- `scripts/eval_essence.py` 讀 `tests/fixtures/essence/*.json` 十組，用 mock 印出結果。不呼叫真模型。
- 測試：缺引用的立場被丟、邏輯段非空、目錄停在 8 篇、別的 Workspace 的 id 不進 prompt、eval 腳本跑完十組。

`CURRENT_STATE` 的 `knowledge-intake-pipeline` note 補了一句。沒有新增 system 鍵。

## 沒做什麼

- 沒有跨 Workspace。
- 沒有自動挑來源。沒有讀超過 8 篇。
- 沒有把結果寫進候選或知識庫。
- 沒有接真模型。那是票 9。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有停、也沒有重開 8787。

## 要人決定什麼

結果面板在圖書館裡，不在對話的回答氣泡。按鈕在主題列和來源抽屜。若要改放到對話回答下面，要人定。

沒有單獨的 system 鍵。若要，得改 ROADMAP 的 `state_key`。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q`：3203 passed，1 skipped，1283.01s。
- `npx vitest run --dir src`（ui）：35 files，197 passed。
- `npx vite build`（ui）：成功，1.36s。既有的 500 kB chunk 警告還在。
