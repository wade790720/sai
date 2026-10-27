# V1-5-FIX-001 執行者報告

分支：`v1-5-fix-001`（自本地 `main` 的 `3c5c708` 開出）。這張票單獨一個 commit，不推送。`origin/main` 仍停在 `80495d3`。

## 做了什麼

四個缺口都在這一張票裡。

1. 啟動來源的抽取 prompt 依段落列出 `[segment.0001]` 這類 id，並要求每個項目填 `segment_id` 與不超過 300 字的原文引文。比較與丟棄仍是票 6 的規則。對話的 EXCHANGE prompt 沒改。B2 旗標預設仍是關。
2. 同鍵的既有候選，措辭相同也跨 run 強化：合併 `source_refs`，不另建 id。同一 run 裡的重試仍走 `_find_same_run_candidate`。別的 Workspace 仍是自己的一列。已經分成兩列的，仍要人明確合併。
3. 本質萃取的 `logic` 改成句子清單，每句帶 `source_ids`。沒有目錄 id 的句子丟掉並計數；一句都不剩，整次不算結果。每篇 1,200 字改成依問題或主題的詞挑段落，沒有命中就取開頭。`max_tokens` 改為 2,000。圖書館結果面板逐句標出處，點了用既有的來源抽屜打開。
4. `eval_essence.py` 加上 `--live`（`ModelRouter`，金鑰只從環境變數讀）與 `--dir`。repo 裡的十組題目各補成三份合成筆記。測試不呼叫真模型。

`CURRENT_STATE` 只在 `knowledge-semantic-extraction`、`knowledge-candidates`、`knowledge-intake-pipeline` 的 note 各補一句。狀態沒改。沒有新增 system 鍵。

## 沒做什麼

- 沒有模糊比對。段落挑選只用既有的 token 重疊。
- 沒有新的 UI 元件。
- 沒有 `suggest_merges`。
- 沒有改 discovery 分數，也沒有改「未分類」。
- 沒有把 B2 旗標預設打開。空的 support 仍會落地。
- 沒有自動合併已經存在的重複列。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有在測試裡呼叫真模型。沒有寫真實 `data/`。沒有停、也沒有重開 8787。
- 沒有 push。

## 要人決定什麼

沒有單獨的 system 鍵。若要，得改 ROADMAP 的 `state_key`。

真模型若仍很少填 support，票 9 先量引文率，再決定要不要把 B2 預設打開。這張票沒有打開。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q`：3213 passed，1 skipped，1086.31s。
- `npx vitest run --dir src`（ui）：35 files，197 passed。
- `npx vite build`（ui）：成功，11.14s。既有的 500 kB chunk 警告還在。
