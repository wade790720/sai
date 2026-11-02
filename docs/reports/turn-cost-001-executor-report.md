# TURN-COST-001 執行者報告

分支：`claude/turn-cost-001`，從 `claude/ci-full-001` 開出，跟 DATA-SAFETY-001 互相獨立。請先合併 CI-FULL-001（PR #53）。由 Owner 合併，不直接進 `main`。

## 做了什麼

1. **每次模型呼叫都記一筆**：`sai/models/call_log.py`，寫到 `data/usage/calls.jsonl`。格式是 `model_call/1`，依照 DATA-SAFETY 定的規則帶版本欄位。
   - 記錄內容：run_id、階段、服務、模型、成功或失敗、錯誤碼、延遲、輸入／輸出／快取 token、是否 mock。
   - **不記錄任何 prompt 或回答內容**，有測試確認。
2. **所有呼叫都會記到**：`ModelRouter` 每一次嘗試都記一筆，包括成功、失敗和模型鏈換下一個模型。服務商沒回報延遲時，改用實際經過的時間。記錄本身失敗時，不會影響這次呼叫。
3. **哪一輪、哪個階段**
   - 對話（`SaiCore.handle`）與對話後的認知工作（`run_post_turn_cognition`）會把 run_id 綁在這一輪的 context 上。這一輪結束後 context 就丟掉，不會殘留到下一輪。
   - 階段名稱的決定順序：
     1. 呼叫端明確給的 `task_type`，例如 `knowledge_extraction`、`personal_world_routing`、`essence`、`domain_naming`；
     2. 範圍標籤：`answer`、`query_rewrite`、`librarian`、`research_<階段>`、`self_narrative`、`post_turn`；
     3. 都沒有時用 capability。
   - 研究在限時的 thread 裡呼叫模型，會把這一輪的 context 一起帶進去，所以那些呼叫也記得到 run_id。
   - 這幾處只加了範圍標籤，**沒有改 `task_type`**，因為 `task_type` 會影響路由和逾時。
4. **`run_summary` 加上 `model_calls`**：這一輪的總呼叫數、成功／失敗數、token、延遲，以及依階段分的明細。
5. **`python scripts/turn_cost.py`**：列出每輪平均呼叫數、token、模型耗時，依階段與依服務的表格，各服務的快取 token 比例，以及失敗原因統計。可以用 `--since`、`--run`、`--file` 篩選。
6. CURRENT_STATE `systems.model-router` 補上說明；LOG 一筆；`tests/test_turn_cost_001.py` 共 7 個測試，已列入 quick。

## 要不要做 prompt 快取（原 CONTEXT-CACHE-001）

現在還無法判斷：沒有真實資料，任何結論都是猜的。日常使用幾天後執行 `python scripts/turn_cost.py`，看兩個數字：

- **answer 階段的每次輸入 token**：每輪都送出一大段一樣的開頭（個人脈絡、Self、原則），快取才划算。
- **各服務的「cached %」**：大於 0 代表那個服務已經在自動快取；一直是 0，可能是服務不支援，也可能是開頭每次都不一樣。

## 沒做什麼

- 沒有改任何呼叫行為、路由或逾時設定，只加記錄。
- 沒有做 UI。`run_summary` 是 API，畫面上看不到。
- 用量紀錄（`usage/observed.jsonl`，設定頁的用量）維持原樣，新的呼叫紀錄是另外一份。
- 沒有呼叫真模型；真實數字要等你日常使用後才有。

## 要人決定什麼

1. 合併順序：先合併 #53，再合併這張。DATA-SAFETY（#54）和這張彼此獨立，但兩邊都在 LOG 尾端加了一筆，`docs.bundle.json` 也都重新產生過。第二個合併的 PR 要先接上最新的 main，再重新產生一次 bundle，我可以處理。
2. 使用幾天後，依 `turn_cost.py` 的數字決定要不要做 prompt 快取。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q -n 4 --dist loadgroup`（執行者本機，以修好不穩定測試後的 CI-FULL 為基底）：4351 passed、4 skipped、0 failed。
- vitest、build：這張票沒有改 UI，交給 CI 確認。

測試指引：無（畫面沒有改變；`run_summary` 是 API）。
