最後對照程式碼：2026-11-02（DATA-SAFETY-001）

# 資料安全：備份、還原與存檔格式

`data/` 是你的 Workspace：對話、個人脈絡、成長、檔案庫都在這裡。開始用正式資料日常使用之後，這些資料就無法重來，所以要能備份、能還原，而且日後改存檔格式時不能讓舊資料消失。

同一份 `data/` 一次只能有一個 Sai 在執行。再開第二個時，不管用哪個連接埠，它都不會啟動，並說明第一個在哪個連接埠（ADR-161）。上一個當掉之後，可以直接再啟動。用不同資料的測試環境不受影響。

## 備份

```bat
python scripts\backup_data.py create
```

- 會產生一個 zip：`sai-data-年月日-時分秒.zip`，裡面有一份清單，記錄每個檔的大小與 sha256。
- 存放位置：環境變數 `SAI_BACKUP_DIR`，沒有設定時是 `%USERPROFILE%\SaiBackups`。這個位置在 repo 之外，所以刪掉或重新 clone 專案時，備份不會跟著不見。
- 預設保留最新 14 份（`--keep 14`），較舊的會自動刪除。
- 不用停 runtime 也能備份：
  - JSONL 是只會往後追加的檔案，備份時會略過最後一行還沒寫完的部分。
  - JSON 和 YAML 會反覆讀取，直到兩次讀到的內容一致而且能解析，仍然不行時，清單會標成 `unsettled`，畫面也會顯示警告。
  - SQLite 檔用 SQLite 本身的線上備份，不直接複製檔案。
  - 清單會記下備份當時 runtime 是否在執行。
- 不備份的內容：`cache/`、`temp/`，以及 `.tmp`、`.lock`、SQLite 的 `-journal`／`-wal`／`-shm` 暫存檔。

### 每天自動備份（Windows 工作排程器，由 Owner 開啟）

先用 `where python` 找到 python.exe 的完整路徑，再在命令提示字元執行（路徑換成你的）：

```bat
schtasks /Create /SC DAILY /ST 03:17 /TN "Sai data backup" /TR "\"C:\Path\To\python.exe\" \"C:\Users\Wade_TPE\Documents\Sai\scripts\backup_data.py\" create --keep 14"
```

排程在電腦開著的時候才會執行。要確認有沒有在跑，可以用 `python scripts\backup_data.py list` 查看最新一份的時間。

## 檢查與還原

```bat
python scripts\backup_data.py list
python scripts\backup_data.py verify %USERPROFILE%\SaiBackups\sai-data-20261102-031700.zip
python scripts\backup_data.py restore %USERPROFILE%\SaiBackups\sai-data-20261102-031700.zip --to C:\Temp\sai-restore-test
python scripts\backup_data.py restore %USERPROFILE%\SaiBackups\sai-data-20261102-031700.zip --replace-live
python scripts\backup_data.py check
```

- 還原前一定會先驗證，驗證不過就不還原。
- `--to`：還原到一個新的空資料夾，不會動到現在的資料，建議先用這個方式確認備份內容。
- `--replace-live`：用備份取代現在的 `data/`。runtime 還在執行時會拒絕，請先停掉 runtime。原本的資料夾會改名成 `data.before-restore-時間`，不會被刪除。
- `check`：只讀取、不修改任何檔案，會列出 JSONL 裡不是合法 JSON 的行，以及沒寫完的最後一行。升級之後覺得資料怪怪的，可以先跑這個。

## 資料盤點（2026-11-02）

| 類別 | 內容（模組 → 檔案） | 遺失時的影響 |
|------|------------------|----------|
| 你的資料（無法重建） | 對話（`runtime/conversation.py` → threads、messages、message_annotations）、個人脈絡（`personal_context.py` → items）、你認識的你（`runtime/about_you.py` → about_you、about_you_settings）、Sai 認識的你（`runtime/self_portrait` → `context/portrait/<Workspace>.jsonl`、`<Workspace>+runs.jsonl`，舊名 `<Workspace>.runs.jsonl`）、成果（outcomes）、Self 敘述（narratives）、個人世界（domain_candidates、domain_placements、domain_signals）、變更紀錄（`changes.py` → changes）、今天的信（`runtime/letter.py` → letters）、成長候選（cognition → candidates、growth、collections）、來源別名（aliases）、檔案庫（`knowledge/library.py` → 來源在不在檔案庫、你取的顯示名稱、是否撤下）、主張寫法的判斷（`knowledge/claim_wordings.py` → `claim_wordings.jsonl`：模型或你判斷兩種寫法是不是同一個意思，以及哪些主張一起給模型看過，只存雜湊，不存文字）、設定（`settings/providers.json`，以及讀不懂時另存的 `providers.json.<時間>.unreadable`、存檔被拒時暫記撤回的 `providers.revoked.json`，以及它讀不懂時另存的 `providers.revoked.json.<時間>.unreadable`）、已刪功能留下的舊檔（劃線、記憶、每日、擷取與配對，SAI-696 起沒有程式讀它們） | 只能從備份救回 |
| 匯入的知識（可以從原始檔重新匯入，但很費工） | staging（manifest、source.json、`normalized.txt`、segments、staged_bundle.yaml、boilerplate.json）、Workspace 知識包與段落、合併紀錄（merges）、附件登記與原始檔（attachments → registry、blobs） | 重新匯入，或從備份救回 |
| 衍生結果（可以重算，但要花模型呼叫） | 跨書整理短版（essence）、長文件理解（understand）、檔案庫整理提議、工作與授權（proposals、jobs、grants）、對話後的認知工作（cognition jobs）、研究紀錄（research runs、搜尋預算）、Reflex 影子紀錄、用量紀錄（usage/observed） | 重算 |
| 紀錄 | runtime 事件、logs、重置稽核（world_reset → audit、manifest） | 不影響功能 |

**存檔格式的版本。**會存檔的格式大約有 40 種，版本號以程式裡的常數為準，這裡只列常數，不抄目前的值。衍生結果與匯入流程也帶版本號，例如：跨書整理短版（`runtime/essence.py` 的 `PIPELINE_VERSION`）、長文件理解（`runtime/understand.py` 的 `PIPELINE_VERSION`）、支持度（`runtime/support.py` 的 `SUPPORT_VERSION`）、筆記（`runtime/refine.py` 的 `PIPELINE_VERSION`）、整理提議與工作的 `pipeline_version`（`knowledge/library_reorg.py` 的 `PIPELINE_VERSION`）、匯入的 `segmentation_version`（`knowledge/ingestion/models.py` 的 `SEGMENTATION_VERSION`）。你的資料（上表第一列）帶版本號的有：今天的信（每列的 `version`，`runtime/letter.py` 的 `SCHEMA_VERSION`）、你認識的你（`schema_version`，`runtime/about_you.py` 的 `SCHEMA_VERSION`）、Sai 認識的你（`schema_version`，`runtime/self_portrait/schema.py` 的 `SCHEMA_VERSION`）、變更紀錄（每列的 `version`，`changes.py` 的 `SCHEMA_VERSION`）、檔案庫歸屬（每列的 `v`，`knowledge/library.py` 的版本常數）、主張寫法的判斷（每列的 `v`，`knowledge/claim_wordings.py` 的 `WordingRow` 與 `NamedRow`）、設定（`providers.json` 的 `chain.version`，`models/provider_settings.py` 的 `CHAIN_VERSION`，首次設定紀錄另有固定的 `version: 1`）。成長候選有 `schema_version` 欄位，但目前寫入的都是 null。其餘都**沒有**版本號。

**格式不對的資料列。**共用的讀取方式（`sai/jsonl_store.py` 的 `read_jsonl_safe`，以及各 store 的解析）會**跳過該列並計數**，不會讓程式崩潰。JSONL 檔只會往後追加、從不改寫，所以舊資料一直留在磁碟上，不會被刪掉，但如果改了格式卻沒有遷移，舊資料會**默默從畫面上消失**。設定頁會列出 `sai/runtime/data_compat.py` 所列存放處中有跳過的存放處，以及各自被跳過的列數（`GET /v1/settings/data-skips`）。設定檔整份讀不懂時，存檔前會先另存成 `<檔名>.<時間>.unreadable`，設定頁也會顯示這份副本的位置。

**匯入可以重建。**每份匯入都保存 `normalized.txt`（完整的正規化文字）與段落檔，加上 content hash，以後檢索索引或段落規則改了，就可以從 staging 重建，不必重新匯入原始檔。

## 規則：新增或修改存檔格式

1. 新的存檔格式要帶版本欄位，例如 `"schema": "<名稱>/1"`。
2. 修改既有格式時，要附一個測試，證明今天寫出的資料列在新程式下仍讀得到，不能讓舊資料列落入「跳過」。
3. 只會往後追加的檔案永遠不改寫舊的列，要改格式就用新版本的列，或用遷移腳本寫出新檔。遷移前先執行 `backup_data.py create`。
4. 第 1 條適用於新格式。既有的「你的資料」補上版本號與相容性測試，屬於另一張 ticket。
