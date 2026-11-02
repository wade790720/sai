# DATA-SAFETY-001 執行者報告

分支：`claude/data-safety-001`。從 `claude/ci-full-001` 開出，因為這張票依賴 CI-FULL-001，而且這樣它的 PR 才會跑到新的 CI。請先合併 CI-FULL-001（PR #53）再合併這張。由 Owner 合併，不直接進 `main`。

## 做了什麼

1. **備份工具**：`sai/backup.py` 與 `scripts/backup_data.py`
   - `create`：產生一個 zip，內含清單（每個檔的大小與 sha256）。存到 repo 之外：`SAI_BACKUP_DIR`，沒設定時是 `~/SaiBackups`。預設保留 14 份。runtime 執行中也能備份：
     - JSONL 會略過最後一行還沒寫完的部分；
     - JSON 與 YAML 會讀到兩次一致而且能解析為止，仍然不行就標成 `unsettled` 並顯示警告；
     - SQLite 用線上備份；
     - 清單記錄備份當時 runtime 是否在執行；
     - `cache/`、`temp/` 與暫存檔不備份；
     - 備份資料夾不能放在 `data/` 裡面。
   - `list`、`verify`。
   - `restore`：一定先驗證。`--to` 還原到新的空資料夾；`--replace-live` 只在 runtime 沒有執行時才允許，原本的 `data/` 會改名保留，不會刪除。會拒絕封存檔裡跳出目標資料夾的路徑。
   - `check`：只讀取，列出 JSONL 裡不是合法 JSON 的行，以及沒寫完的最後一行。
2. **手冊頁 `docs/handbook/04-developer/data-safety.md`**（已加入手冊索引）：用法、Windows 工作排程器的指令（由 Owner 自己開啟）、資料盤點、存檔格式規則。
3. **盤點結果**
   - 寫入 `data/` 的模組約 40 個。
   - 帶版本號的格式只有 7 種，全部是衍生結果或匯入流程。**你的資料**（對話、劃線、個人脈絡、記憶、成果、個人世界、成長候選等）**都沒有版本號**。
   - 讀到格式不對的資料列時會跳過並計數。append-only 的資料不會被刪除，但沒有遷移的話，會默默從畫面上消失。目前只有知識庫的狀態會顯示被跳過的列數。
   - **匯入可以重建**：staging 保存 `normalized.txt`、段落檔與 content hash。以後索引或段落規則改了，可以從 staging 重建，不必重新匯入原始檔。
4. **AGENTS.md 新增一條硬規則**：新的存檔格式要帶版本；修改格式要附「今天的資料列仍讀得到」的測試；append-only 的舊列不改寫。
5. CURRENT_STATE 的 `working` 加一行；LOG 一筆；`tests/test_data_safety_001.py` 共 10 個測試，已列入 quick。

## 沒做什麼

- **沒有幫你開啟排程**，依 ticket 的規定由 Owner 自己開，指令在手冊頁上。
- **沒有替既有的「你的資料」補版本欄位與相容性測試**。ticket 原本寫「缺版本且風險高的先補」，但盤點後發現這涉及約 20 個 store，加上欄位就要逐一改寫入程式和讀取程式，風險和工作量都超出這張票的範圍。建議另開 **DATA-COMPAT-001**：替每個「你的資料」store 存一份目前格式的資料列當作 fixture，並寫測試確認新程式讀取時一列都不跳過。這比在 40 個格式上補版本欄位更直接，也更有效。
- 沒有把「被跳過的資料列數」顯示在每個 store 的狀態上，目前只有知識庫有。
- 沒有碰真實的 `data/`。CLI 的實際執行只讀了 repo 內的範例 `data/`，沒有任何寫入。

## 要人決定什麼

1. 開啟每日排程：指令在手冊頁上，建議設在凌晨。
2. 要不要開 DATA-COMPAT-001，排在日常使用的第一週。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q -m quick -n 4`（執行者本機）：554 passed、3 skipped。完整測試由 CI 在 PR 上執行。
- `tests/test_data_safety_001.py`：10 passed。
- vitest、build：這張票沒有改 UI，交給 CI 確認。

## 測試指引

對應頁面：`docs/handbook/05-tester/how-to-test.md`（資料安全段，由架構師補上）。

1. 用隔離的根目錄做一次備份：`set SAI_ROOT=C:\Temp\sai-scratch`，再執行 `python scripts\backup_data.py create --dest C:\Temp\sai-backups`。預期顯示「backup: …zip」以及檔案數。
2. `python scripts\backup_data.py verify <剛才的 zip>`：預期顯示「verify: OK」。
3. `python scripts\backup_data.py restore <zip> --to C:\Temp\sai-restore`：預期還原出完整的資料夾。
4. runtime 開著的時候執行 `restore <zip> --replace-live`：預期出現錯誤訊息，要你先停掉 runtime。
5. 不要做的事：測試時不要對真實的 `data/` 執行 `--replace-live`。
