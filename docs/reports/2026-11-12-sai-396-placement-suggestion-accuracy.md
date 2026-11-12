# SAI-396 建議歸屬並全部接受之後，來源分到區域的準確率

工單：SAI-396。目的：量測縮小後的整理提案（每份來源建議一筆歸屬）接受之後，來源落在正確區域的比例。

## 一、執行前寫定（2026-11-12，量測前提交）

這一節在任何量測之前提交。之後不改。

### 門檻

- 達標門檻：**領域正確率 ≥ 86.5%**。和 SAI-394 相同。
- 來源：整理提案在 2026-10-30 第二輪正式量測的領域正確率是 91.5%，減 5 個百分點。
- 對照：舊整理提案 91.5%（`docs/reports/2026-10-30-lib-ideal-001-baseline.md`），只有區域形成 0.0%（`docs/reports/2026-11-12-sai-394-region-formation-accuracy.md`）。

### 怎麼量

- 測試檔：`tests/knowledge/test_sai394_region_formation_accuracy.py` 的 `test_accepted_placement_suggestions_accuracy`，標記 `real_provider`。
- 同一份測試集（`tests/fixtures/library_benchmark/corpus.yaml`，100 份，98 份能匯入）、同一個匯入與啟用流程（`RunByRun`，一份一份啟用）。
- 啟用之後加一步：`Bench.do_classify`。它向 `/v1/library/reorganize` 要建議，再用 `/v1/library/proposals/accept-all` 全部接受。每輪最多 40 份；某一輪沒有放進任何來源就停，最多 8 輪。全部接受是量測手段，不是產品行為。
- 預測：`GET /v1/library/sources` 每份來源的主區域名稱（`primary_region.name`）。沒有主區域就是「未歸屬」。
- 算對的規則：同一個 `domain_ok`（`scripts/library_benchmark.py`）。分母：`/v1/library/sources` 列出的全部測試來源。未歸屬算錯。
- 模型：只用 Qwen（`DASHSCOPE_API_KEY`，免費額度）。Groq 與本機模型關閉。報告記下實際回答的模型。

### 為什麼不重跑成長

- SAI-394 量到：成長之後，區域 0 個，歸屬 0 筆。成長不會改變任何來源的主區域。
- 建議這一步送給模型的只有：每份來源的標題、前 300 字、它目前的主區域，以及現有區域的清單。成長寫的概念與區域訊號都不在提示裡。
- 所以預設啟用時不帶成長授權（`SAI396_GROWTH` 未設定），成長不呼叫模型。啟用本身照樣執行，來源變成已啟用。這樣量到的就是建議這一步。
- 差別：啟用後的來源文字來自已啟用的段落，不是暫存的 `normalized.txt`。兩者都是同一份抽取結果。
- 要連成長一起量時，設 `SAI396_GROWTH=1`。

### 名稱對照規則（看結果之前決定）

1. 主要分數只用 `domain_ok`，不加人工判斷。
2. 未歸屬（模型說沒有合適的區域，或建議被拒絕）算錯，另外列出數量。
3. 次要指標：配對 F1（`pairwise`），只用來說明原因，不用來判定達標。
4. 額度用完或模型失敗，就寫明量到哪裡，標為受阻。
