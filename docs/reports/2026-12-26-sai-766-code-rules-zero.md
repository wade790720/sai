# SAI-766：清理舊的 mypy 與 ruff 問題

`tests/code_rules_baseline.json` 從 1961 筆降到 190 筆。留下的 190 筆，多數要改執行中的程式碼才能清掉，依 Owner 的指示不動。

Owner 在 2026-12-26 把目標從「歸零」改成：「不為了清錯誤而清 最重要還是不能讓 Sai 突然壞掉」。所以 `sai/` 只收標註、改名、None 判斷和 `assert`；其他修法都留在基線，附上原因。

## 前後筆數

| 工具 | 範圍 | 之前 | 之後 |
|---|---|---:|---:|
| mypy | `sai/` | 203 | 72 |
| mypy | `scripts/` | 73 | 8 |
| mypy | `tests/` | 886 | 0 |
| ruff | `sai/` | 341 | 96 |
| ruff | `scripts/` | 57 | 6 |
| ruff | `tests/` | 385 | 0 |
| ruff | `docs/` | 16 | 8 |
| 合計 | | 1961 | 190 |

沒有加任何 `# type: ignore`、`# noqa`、`cast()`，也沒有放寬 `pyproject.toml` 的設定。測試的斷言沒有刪除或放寬；兩處檢查改成分開的測試案例。

## 找到並修好的錯誤

1. **研究抓網頁時可能抓錯連結。** `sai/runtime/research_service.py` 的抓取在另一個執行緒執行，直接讀迴圈變數。時限到了而它還沒開始時，迴圈已經走到下一筆，被放棄的那次抓取就會打開下一個連結。`tests/test_research_abandoned_fetch.py` 在修正前失敗，修正後通過。
2. **一個測試在檢查空字串。** `tests/test_audit_corr_001.py` 的 F08 測試讀了不存在的欄位 `text`，所以兩個斷言比的是空字串。現在讀 `excerpt`。

## 差點弄壞的地方

這些都在推送前攔下，沒有進過 main。

- **ruff 標為安全的 PERF101 修法會讓提煉停不下來。** `sai/runtime/refine.py` 的 `for part in list(lost)` 被改成 `for part in lost`，而迴圈裡會往 `lost` 加東西，結果是不停重送給付費模型。把錯誤放回去時，測試跑不完；拿掉後 230 個通過。
- **清除紀錄的程式會少一道阻擋。** `scripts/purge_records.py` 的一個修法，會讓混了空值的清除計畫照樣刪除資料，原本會停下來。獨立審查用新舊兩版對跑找到。整個檔案維持原樣。
- **寫作檢查可能漏掉改過的行。** `scripts/prose_check.py` 的一處改寫會蓋掉已收集的行號，已改回原本的寫法。
- **重設世界和 token 預覽不加 None 判斷。** `world_reset.py` 三處和 `auto_growth.py` 一處原本加了判斷，已改回 main 的寫法。那些狀態現在不會出現；萬一以後出現，main 會大聲失敗，加了判斷反而會悄悄略過清除筆記、不重新啟動工作，或在同意畫面顯示 0 tokens。
- **不會出現的狀態不加悄悄略過的分支。** main 在那個狀態會丟出錯誤的，前面加一行 `assert`：`reading.py` 兩處、`context.py`、`knowledge_retriever.py`、`self_portrait/reply.py`。main 不會丟出錯誤，或 mypy 不接受 `assert` 的，改回 main 的寫法：`self_portrait/service.py` 兩處、`understand.py`、`library.py`。
- **同意紀錄和內容雜湊的檢查維持大聲失敗。** `library_jobs.py` 兩處和 `read_now.py` 一處不補 None 判斷。

## main 紅過兩次

第二次推送 `381ebf18` 之後，[main 的 CI](https://github.com/wade790720/sai/actions/runs/51890411952) 跑了三次：

| 次數 | 結果 | 失敗的測試 |
|---|---|---|
| 1 | 1 個失敗 | `test_sai_435_retrieval_service.py`，另一個執行環境接手檢索服務 |
| 2 | 1 個失敗 | `test_sai725_sai_uses_it.py`，中途停掉後再啟動，`queue` |
| 3 | 全部通過 | |

兩個原因都是「可能」，沒有證實那兩次就是這樣發生的：

- `test_sai_435`：兩個平行的測試可能拿到同一個連接埠。手動重現得到一樣的結果。
- `test_sai725`：第一個檔案的修改時間可能比同意紀錄早一點點。手動把時間改早 20 毫秒，得到一樣的失敗。

SAI-766 有沒有讓測試變得不穩：

- 之前 108 次跑完的 CI，這兩個測試都沒有失敗過。不過 `test_sai725` 才加入兩天，那段期間只有 3 次。
- 收集到的測試從 9087 個變成 9092 個，多的 5 個都在同一個別名測試檔，不開連接埠、佇列或執行緒。
- `test_sai725` 的測試檔和它用到的 `sai/`，在那個 commit 都還沒被這張單改過。
- `test_sai_435` 被第一次推送改過兩處等待，見下一段。沒有證據說是它造成的，但已經改回去。

兩個測試都記在 SAI-765，這裡不修。

**改回去的等待時間。** 把 SAI-766 改過的測試全部比對一次，找等待、重試次數、逾時、連接埠和數字常數。只有 `test_sai_435_retrieval_service.py` 有兩處，都不是 ruff 或 mypy 要求的，是為了不超過檔案行數上限才改短：

- 等服務狀態：每 0.05 秒看一次，改回每 0.1 秒，並回傳最後看到的狀態，不再多看一次。
- 等第一次建索引：每 0.05 秒看一次，改回每 0.2 秒。

**清理類的 commit 不能直接還原。** 還原 `381ebf18` 的分支過不了 `tests/test_code_rules.py`：筆數只能變少，改到的行也要排版過，而還原會把舊問題和沒排版的行帶回來。沒有放寬這個檢查，所以真的要還原時，得另外寫一個往前修的 commit。

## 留下的 190 筆

| 規則 | 筆數 | 檔案 | 留下的原因 |
|---|---:|---|---|
| mypy arg-type | 1 | `sai/cognition/capabilities.py` 1 | pydantic 會把字串轉成列舉值；改寫會換掉傳入的值 |
| mypy arg-type | 2 | `sai/models/provider_chain.py` 2 | 「沒有引擎」的回答本來就沒有供應商和模型；正確型別在 `schema.py`，要改公開型別 |
| mypy arg-type | 1 | `sai/runtime/support.py` 1 | 前兩行已排除 None；要改運算式 |
| mypy arg-type | 1 | `scripts/validate_docs.py` 1 | 受保護的檔案（AGENTS.md 規則 3） |
| mypy arg-type | 2 | `sai/runtime/research_service.py` 2 | 同一個清單放兩種資料；要重整資料，或改 `schema.py` 的公開型別 |
| mypy arg-type | 2 | `sai/knowledge/library_jobs.py` 2 | 同意紀錄不見時要大聲失敗；補 None 判斷會讓它可能悄悄通過 |
| mypy arg-type | 9 | `sai/knowledge/claims.py` 9 | 檔案已到上限，或要改別的模組會呼叫的簽名 |
| mypy arg-type | 2 | `sai/runtime/self_portrait/service.py` 2 | 決定要寫時一定有內容；補 None 判斷會悄悄不寫，用 assert 會改變錯誤出現的地方 |
| mypy arg-type | 2 | `sai/knowledge/auto_growth.py` 2 | 沒有供應商時本來就沒有項目；補 None 判斷會讓同意畫面可能顯示 0 tokens |
| mypy arg-type | 1 | `sai/runtime/growth_service.py` 1 | 要改 `projection.py` 的公開簽名 |
| mypy arg-type | 1 | `sai/runtime/understand.py` 1 | 走到的狀態一定有名稱；補 None 判斷會悄悄略過 |
| mypy arg-type | 1 | `sai/runtime/world_reset.py` 1 | 重設時筆記內容不見要大聲失敗；補 None 判斷會悄悄略過清除 |
| mypy assignment | 2 | `sai/runtime/research.py` 2 | 檔案已到 1000 行上限，要多一行標註 |
| mypy assignment | 3 | `sai/knowledge/claims.py` 3 | 檔案已到上限，每個常數要多一行 `Final` |
| mypy assignment | 1 | `sai/connectors/web/extract.py` 1 | 欄位 `count` 蓋住 tuple 的方法；要改欄位名稱 |
| mypy attr-defined | 6 | `sai/attachments/extract.py` 1、`sai/file_lock.py` 2、`sai/retrieval_server.py` 1、`sai/runtime/retrieval_install.py` 1、`sai/runtime/retrieval_service.py` 1 | Windows 才有的名稱，mypy 固定看 linux；要改平台判斷式 |
| mypy attr-defined | 2 | `sai/attachments/vision.py` 2 | 改用 `Image.Resampling.LANCZOS` 會換掉傳給 Pillow 的值 |
| mypy call-overload | 1 | `sai/runtime/research_service.py` 1 | 同一個清單放兩種資料；要重整資料 |
| mypy dict-item | 1 | `scripts/purge_records.py` 1 | 會刪真實紀錄的程式，整個檔案維持原樣 |
| mypy index | 1 | `sai/runtime/refine.py` 1 | 同一行的 `and` 已擋住；要多一次查詢 |
| mypy index | 1 | `sai/runtime/read_now.py` 1 | 沒有雜湊時要大聲失敗；補 None 判斷會變成悄悄不寫入 |
| mypy list-item | 1 | `sai/cognition/growth_engine.py` 1 | 要多一個區域變數 |
| mypy list-item | 1 | `sai/runtime/refine.py` 1 | 要改 `provider_chain.walk_json` 的公開簽名 |
| mypy misc | 1 | `sai/runtime/research_service.py` 1 | 同一個清單放兩種資料；要重整資料 |
| mypy misc | 1 | `scripts/purge_records.py` 1 | 會刪真實紀錄的程式，整個檔案維持原樣 |
| mypy misc | 1 | `sai/runtime/refine.py` 1 | 跟著同一行的 `index` 出現 |
| mypy operator | 1 | `sai/connectors/youtube/transcript.py` 1 | 要改寫串列運算式 |
| mypy override | 2 | `scripts/ui_fixtures.py` 2 | 測試用的假時鐘故意回傳一般的 `datetime` |
| mypy return-value | 1 | `scripts/purge_records.py` 1 | 會刪真實紀錄的程式，整個檔案維持原樣 |
| mypy type-var | 1 | `sai/connectors/youtube/transcript.py` 1 | 要改寫串列運算式 |
| mypy union-attr | 2 | `sai/runtime/world_reset.py` 2 | 停過的工作一定要重新啟動；補 None 判斷會悄悄略過 |
| mypy union-attr | 4 | `sai/runtime/self_portrait/service.py` 4 | 前一個函式已回 404；要重複檢查或改簽名 |
| mypy union-attr | 1 | `sai/runtime/essence.py` 1 | 前面已排除 None；補判斷會讓檔案超過 1000 行 |
| mypy union-attr | 2 | `scripts/validate_docs.py` 2 | 受保護的檔案（AGENTS.md 規則 3） |
| mypy union-attr | 1 | `sai/runtime/read_now.py` 1 | 建立時一定會填；型別在 `transcript.py` |
| mypy union-attr | 3 | `sai/connectors/youtube/adapter.py` 2、`sai/connectors/youtube/transcript.py` 1 | 建立時一定會填；補 None 判斷會把該失敗的地方存成空值 |
| mypy union-attr | 3 | `sai/knowledge/claims.py` 3 | 找到的主張一定有版本；要多查一次才能讓 mypy 看懂 |
| mypy union-attr | 1 | `sai/knowledge/library.py` 1 | 沒有對話時 `deleted` 一定是真；mypy 看不出兩者的關係，要改寫才行 |
| mypy valid-type | 5 | `sai/knowledge/claims.py` 4、`sai/runtime/research.py` 1 | 檔案已到 1000 行上限，改成 `builtins.list` 要多出幾行 |
| mypy var-annotated | 5 | `sai/knowledge/claims.py` 5 | 檔案已到 1000 行上限，每筆要多一行標註 |
| ruff B023 | 6 | `sai/connectors/web/script_data.py` 3、`sai/runtime/research.py` 3 | 函式在同一輪迴圈內用完；有一處在別的執行緒跑，逾時就離開迴圈。不是錯誤 |
| ruff B039 | 1 | `sai/models/call_log.py` 1 | 預設值是不可變的 dataclass，沒有人改它 |
| ruff C408 | 4 | `sai/attachments/reading.py` 1、`sai/runtime/read_now.py` 2、`sai/runtime/self_portrait/service.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff C419 | 1 | `sai/runtime/cognition_worker.py` 1 | 不能採用 ruff 的改法：會只停下一部分的工作 |
| ruff F401 | 8 | `sai/cognition/growth_engine.py` 1、`sai/runtime/cognition_worker.py` 1、`sai/runtime/core.py` 1、`sai/runtime/events.py` 1、`sai/runtime/research_service.py` 1、`sai/runtime/stream.py` 1、`sai/runtime/support.py` 1、`sai/runtime/world_reset.py` 1 | 沒有用到的 import；依「不為清而清」留下，之後可安全刪除 |
| ruff F841 | 2 | `sai/cognition/candidates.py` 1、`sai/interfaces/cli/main.py` 1 | 沒有用到的區域變數；刪除會動到執行的程式碼，之後可安全刪除 |
| ruff FURB188 | 3 | `sai/cognition/universe.py` 1、`sai/runtime/citations.py` 2 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff ISC004 | 13 | `sai/attachments/reading.py` 2、`sai/connectors/youtube/client.py` 1、`sai/connectors/youtube/gemini.py` 2、`sai/runtime/candidate_recall.py` 1、`sai/runtime/citations.py` 1、`sai/runtime/context.py` 1、`sai/runtime/read_now.py` 1、`scripts/library_benchmark.py` 4 | 逐筆看過，沒有漏逗號；只差括號 |
| ruff PERF101 | 1 | `sai/runtime/refine.py` 1 | 複本是必要的，見「差點弄壞的地方」 |
| ruff PERF102 | 1 | `sai/runtime/stream.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff PIE810 | 1 | `sai/cognition/projection.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff PLW1509 | 1 | `sai/attachments/extract.py` 1 | 在 POSIX 上是真的風險；修法是把限制移進子程序，要另開工單 |
| ruff PLW1510 | 5 | `sai/models/providers/codex_cli.py` 3、`sai/runtime/core.py` 1、`sai/runtime/retrieval_install.py` 1 | 預設就是 `check=False`；只差明寫 |
| ruff RUF007 | 3 | `sai/runtime/refine_structure.py` 2、`sai/runtime/world_links.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff S105 | 4 | `sai/connectors/gdrive/oauth.py` 3、`scripts/reflex_agreement.py` 1 | 網址、環境變數名稱、價格說明，不是密碼 |
| ruff S310 | 2 | `docs/reports/2026-11-08-sai-317/import_instagram.py` 2 | 過去一次執行的紀錄，網址由操作的人給 |
| ruff S324 | 2 | `sai/runtime/understand_numbers.py` 1、`sai/runtime/weekly.py` 1 | 用來產生 id 的摘要，不是安全用途 |
| ruff S603 | 12 | `docs/reports/2026-12-09-sai-540-must-kill-check/check_list.py` 3、`sai/attachments/extract.py` 1、`sai/models/providers/codex_cli.py` 5、`sai/runtime/retrieval_install.py` 2、`sai/runtime/retrieval_service.py` 1 | 參數清單由程式自己組成，不經 shell |
| ruff S607 | 5 | `docs/atlas/sync_progress.py` 1、`docs/reports/2026-12-09-sai-540-must-kill-check/check_list.py` 2、`sai/models/providers/codex_cli.py` 1、`sai/runtime/core.py` 1 | 以名稱執行 `git` 或 `powershell`；寫死路徑會改變尋找方式 |
| ruff SIM102 | 2 | `sai/models/errors.py` 1、`sai/runtime/stream.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff SIM103 | 1 | `sai/runtime/world_router.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff SIM114 | 2 | `sai/attachments/lifecycle.py` 1、`sai/connectors/web/script_data.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff SIM115 | 1 | `scripts/purge_records.py` 1 | 會刪真實紀錄的程式，整個檔案維持原樣 |
| ruff SIM115 | 1 | `sai/file_lock.py` 1 | 開著的檔案就是鎖，要交給呼叫端 |
| ruff SIM117 | 2 | `sai/connectors/gdrive/client.py` 1、`sai/jsonl_store.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff SIM905 | 6 | `sai/runtime/lexical_bridge.py` 2、`sai/runtime/understand_numbers.py` 4 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff TRY004 | 6 | `sai/changes.py` 1、`sai/jsonl_store.py` 1、`sai/models/provider_settings.py` 4 | 呼叫端接的是 `ValueError`；換成 `TypeError` 會讓 400 變 500，或漏接 |
| ruff TRY401 | 1 | `sai/core/event_bus/__init__.py` 1 | 會改變紀錄檔的文字 |
| ruff UP012 | 3 | `sai/knowledge/archive_export.py` 1、`sai/knowledge/contradictions.py` 1、`sai/knowledge/library_reorg.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff UP031 | 1 | `sai/connectors/web/script_data.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff UP034 | 1 | `sai/runtime/research.py` 1 | 修法是改寫執行的程式碼，行為相同也不換 |
| ruff UP045 | 8 | `sai/knowledge/claims.py` 8 | 檔案已到 1000 行上限，改簽名要多 1 到 8 行 |
| 合計 | 190 | | |

## 檢查

分四次推送，每次都等分支的 CI 全綠才推到 main。

| 推送 | 內容 | 完整測試 | 操作流程 |
|---|---|---|---|
| `e32bffc3` | 測試檔 | 9007 個通過 | 26 個全部通過 |
| `381ebf18` | 腳本 | 9079 個通過 | 26 個全部通過 |
| `dfb82518` | 兩處等待改回原樣 | 在 CI 跑，通過 | 沒有跑，只改一個測試檔 |
| 這一次 | `sai/` | 9079 個通過，Python 3.13.15 | 26 個全部通過，Python 3.10.9 |

`sai/` 這一次另外做了：

- 獨立審查讀完全部差異，沒有要退回的；改成 `assert` 之後，又重讀了那幾處。
- 同意紀錄不見、撤銷、過期、用完，以及沒有模型、沒有設定時，新舊程式並排跑，結果完全相同。
- 改過的模組在 Python 3.13.15 上逐一單獨載入，都沒有錯誤。

## Python 3.13 上的問題（main 原本就有）

26 個操作流程在 Python 3.10.9 上全部通過。在 Python 3.13.15 上，需要模型回答的 7 個失敗，其他 19 個通過。這張單的改動不是原因：main（`dfb82518`）和這個分支都失敗同樣 7 個，錯誤訊息也相同。

失敗的 7 個：`chat`、`chat-stream`、`chat-image`、`library-refine`、`library-proposals`、`library-layout`、`settings-keys`。

隔離的 Sai 在 3.13.15 上回答一句話時，`error_code` 是 `NOT_CONFIGURED`，錯誤原文是：

```text
no provider is both permitted by privacy_requirement='balanced' and currently available
```

- **原因還沒找到。** 測試用的假模型開著，直接連得上。
- **在 app 外面建立同一個供應商，兩個版本都回報可用。** 3.13.15 花 1.07 秒，3.10.9 花 0.27 秒。
- **已排除兩件事。** 3.13 沒有裝 `openai` 套件（Sai 沒有用到它）；代理伺服器的設定（兩個版本讀到的一樣）。
- **還有一件沒有查。** 真的供應商在 3.13 上會不會也這樣。

**Owner 的 Sai 用 Python 3.10.9。** 這是從檔案和設定看出來的，沒有碰執行中的 Sai：`ui/vite.config.ts` 用 `python` 啟動，而系統的 PATH 只有 Python 3.10，排在使用者的 PATH 前面。`README.md` 寫的是需要 3.11 到 3.13，所以換到 3.13 之前要先解決這個問題。

## 沒有檢查的

- 評估腳本沒有接真的模型重跑，只用假模型或比對程式結構。
- `auto_growth.py` 和 `library_jobs.py` 各有兩處，假設同意紀錄不見、卻沒有回報問題，新程式會安靜地往下走，main 會丟出錯誤。現在不會發生，因為紀錄不見時一定先回報問題。
- 測試資料只有 `1m` 和 `empty` 比對過逐位元相同；`3m`、`3y`、`10y` 沒有比對。

## 後續

- F08 測試還是抓不到它原本要防的錯：來源 id 現在帶有執行編號，兩個資料包不會再撞在一起。把 `get_segments` 的過濾弄壞，測試照樣通過。要自己造出相撞的 id。
- `purge_records.py`：同一個訊息 id 若同時有帶和沒帶 `workspace_id` 的紀錄，程式會在改完對話之後才當掉，註記留在原地。這是 main 上原有的問題，沒有確認真實資料會不會出現。
- `sai/attachments/extract.py` 在 POSIX 上用 `preexec_fn` 設限制，多執行緒的伺服器有卡住的風險。
- `claims.py`、`research.py`、`essence.py` 都在 1000 行上限，單純的標註也放不進去。
- 兩個搜尋逾時的測試在電腦忙的時候會失敗，修改前也一樣；已記在 SAI-765。
- `sai/runtime/staged_activation.py` 的 `_before_switch` 用檔案修改時間判斷來源是不是在同意之前就在用。時間倒過來時，新來源不會排進佇列。這是原有的程式，這裡沒有改，另外開單。

測試指引：無
