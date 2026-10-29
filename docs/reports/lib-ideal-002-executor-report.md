# LIB-IDEAL-002 執行者報告：來源修訂沿革與 PDF 頁碼溯源

分支：`worktree-agent-ac6ea8f12336f0dfd`（rebase 到 `origin/main` 的 `cce4d63`）。已提交，未推送。

## 來源身分的設計決定

同一個 Workspace 裡，collection 檔案跨匯入的身分是「上傳路徑」：collection item 的 `original_path`，也就是去掉共同上層資料夾之前的路徑。選它的原因是既有模型已經存這個值，不需要新的儲存。

- 比對用 `lower()`，顯示時保留上傳時的寫法。Windows 逐字元不分大小寫，所以 `Report.pdf` 和 `report.pdf` 是同一個檔案。`Strasse.pdf` 和 `Straße.pdf` 在 Windows 是兩個檔案，`casefold()` 會把它們併在一起，所以不用它。
- 同一個路徑再匯入時，假設這條鏈最新一版的 bytes 是 L：
  - bytes 等於 L：完全重複，照舊記 `same_bytes_as`。
  - bytes 等於這條鏈較舊的一版：視為恢復（協調者 2026-10-29 決定）。它成為下一版，記 `restored_from`（那個舊版本的 source id），並顯示為最新版。
  - bytes 在 Workspace 別處匯入過：同 bytes 副本。
  - 其他新 bytes：下一版。
- 每一版都記 `revision_of`、`revision`（第一版是 1）、`lineage`（第一版的 source id），並沿用這條鏈的 `independence_key`。同一份文件的任何一版都不算第二份獨立佐證。
- 同一個 collection 裡有兩個身分相同的檔案（例如 zip 裡的 `Report.pdf` 與 `report.pdf`）時，依路徑順序處理，每個拿下一個號碼，所以鏈的號碼不會重複。選這個做法而不是報錯，是因為兩個檔案都是 Owner 給的內容，不該丟掉其中一個。
- 換路徑、改檔名、URL 匯入或其他 Workspace，都算另一份來源。用相似文字或標題判斷修訂不在範圍內。

## 做了什麼

1. **修訂鏈**（`sai/knowledge/ingestion/collection.py`）：`_prior_copies` 多回傳 `identity_key(上傳路徑)` → 該路徑最新一版，以及這條鏈每一版的 sha。`_stage` 依上面的規則判斷重複、恢復、副本或修訂，同一個 collection 裡也會更新這個表。
2. **只追加，不覆寫**：每一版都是自己的 staging run 和 source id。舊版本的文字、segments 和 staged bundle 都不動。引用指向 source id 與 segment id，所以會落在它當時引用的版本。
3. **來源頁**（`sai/knowledge/library.py`）：`page()` 回傳 `revisions`（由舊到新）、`restored_from` 和 `same_content`（以這份為第一份的同 bytes 副本）。新增 `segments()` 和 `locate(source_id, quote)`。
4. **一份文件只算一份**：`_lineage_index()` 為每個 id 算出「文件根」：它自己的 lineage，或它同 bytes 的第一份的 lineage。任何一版和任何一版的副本，都共用同一個根。
   - 目錄只列一條鏈的最新版。同 bytes 副本在每個架位只列一筆：第一份在這個架位時用第一份，否則用最早上架的那份。
   - 搜尋也找得到隱藏的副本，但只比對它自己的標題或路徑，不比對內文。
   - 主題和領域的數量都算文件根（API 和 UI 都沒有另外的圖書館總數），所以副本放在同一個領域的另一個主題，也只算一份。
   - 「同主題的其他來源」和主題萃取都依照目錄。
   - `POST /v1/essence` 帶 `source_ids` 時，每個文件根只留一個 id：要求中最新的一版（副本算它所複製的那一版），同名次時留最先要求的那個。
   - 這個索引依 shelves 檔的狀態快取，新匯入或移架會重建。
5. **PDF 頁碼**：`SourceSegment.page` 是 PDF 才有的實體頁，從 1 起算。`intake._join_pages` 先跳過空白頁，再把讀取器的各頁接起來。空白、只有圖或掃描的中間頁不會收到任何段落，其他頁的頁碼保持正確。文字和 segments 與 cce4d63 完全相同（測試員有測試確認）。
6. **引文定位**（`sai/runtime/essence.py`）：`locate_quotes` 為每個通過的引文檢查加上 `segment_id` 和 `page`，存下的 row 也保留它們。跨兩頁（或兩段）的引文不會有定位，這點已接受，檢查本身照常通過。
7. **無文字層的掃描檔**：照舊是 `pdf_no_text_layer`，不進 staging，collection 卡片逐檔顯示「掃描檔，需要 OCR」。
8. **UI**（`LibraryView.tsx`、`model.ts`、zh-TW 與 en 的 `saiShell.json`）：
   - 來源頁列出各版本，可以點開。
   - 恢復的版本會說明它恢復了第幾版。
   - 第一份會列出「同內容的其他檔案」（en：Same content as），每個都可以點開。
   - 引文顯示「第 N 頁 · 第 M 段」。
9. **E2E**：`ui/e2e/tester-lib-ideal-002.spec.ts` 自己產生 PDF。它檢查兩版加一個副本只列一筆、預設開最新版、可以切到第 1 版、有「Same content as」，也檢查 zh-TW 與 en 的定位文字。
10. **文件**：在 SPEC 新增 `source_revisions` 段，版本號沒有升。CURRENT_STATE 的 note、zh-TW 與 en 手冊的能力表，以及 LOG 都已更新。

## 兩輪獨立測試的修正

- 第一輪：空白中間頁讓整份 PDF 失去頁碼；版本被算成多份來源；大小寫算進身分；來源頁的版本清單每次都掃全部。
- 第二輪：
  - 隱藏的副本找不到，現在可以搜尋，也會列在第一份的頁面上。
  - `one_per_document` 會留下同一份文件的兩個副本，現在依文件根分組。
  - 副本放在同一個領域的另一個主題時，領域會算成兩份，現在算文件根。
  - `Strasse` 和 `Straße` 被併成一條鏈，現在改用 `lower()`。
  - 舊版本的 bytes 再匯入，現在視為恢復。
  - 同一個 collection 裡的大小寫變體拿到重複號碼，現在依路徑順序給下一個號碼。
- 測試員兩個記錄舊行為的測試，已依新規則修改，並加註原因：
  - `test_duplicate_of_older_version_is_not_a_revision` 改成 `test_older_version_bytes_are_a_restore`。
  - `test_b_copy_of_old_version_with_latest_is_one_input` 改成檢查恢復，並另外檢查舊版本副本。

## 測試

全部用 mock。`tests/knowledge/test_source_revisions.py` 和測試員的 `test_lib_ideal_002_tester_edges.py`、`test_lib_ideal_002_retest.py` 都已提交（三個檔案一共 35 個測試）。

- `python -m pytest -q`：`3395 passed, 1 skipped in 979.67s (0:16:19)`
- `npx vitest run --dir src`：`Test Files  39 passed (39)`、`Tests  229 passed (229)`
- `tsc -p tsconfig.app.json --noEmit` 和 `tsc -p tsconfig.node.json --noEmit`（buildinfo 放在 scratch）：都是 exit 0
- `vite build`（wrapper config，outDir 和 cacheDir 放在 scratch）：`✓ built in 980ms`
- Playwright 在新的隔離 sandbox runtime（:8796）和 vite（:5181）上，依序執行：
  - `m8-collection.spec.ts`：`1 passed (7.3s)`
  - `m9-library.spec.ts` 加 `tester-lib-ideal-002.spec.ts`：`1 failed`、`5 passed (37.9s)`
  - 失敗的是既有問題：先跑 m8 再跑 m9 時，m9 的第一個測試因為有兩份「01 lesson」來源，觸發 strict mode。在 cce4d63 上同樣失敗，與本票無關，依協調者指示不修改。上一輪在新 runtime 上只跑 m9 加 002 時是 6 passed，這一輪沒有再單獨跑。
- Playwright 是在移除 `tree()` 裡多出的 `documents` 欄位之前跑的。移除它是為了讓既有的 `test_library.py` 通過，UI 從來沒有讀這個欄位。
- `python scripts/validate_docs.py`：`validate_docs: PASS`

## 沒做什麼

- 新版本不會繼承上一版的 Owner 架位或顯示名稱。同一個資料夾通常會落到同一個主題，但 Owner 手動移過的架位不會跟著走。
- growth engine 的 provenance 沒有加頁碼。它用重新切段的文字，segment id 不一定對得上存下的 segments。
- 沒有 OCR。沒有印刷頁碼，只有實體頁。
- 沒有呼叫任何真模型。

## 要人決定什麼

1. SPEC 的 `spec_change_policy` 要先核准才能升版本號。`source_revisions` 段已經寫好，版本號維持 0.20，等首席架構師審核。
2. 用上傳路徑當身分，是否足夠？一個常見情況是：Owner 第一次拖整個資料夾，第二次只拖一個檔案。這時路徑不同，會變成另一份來源。
