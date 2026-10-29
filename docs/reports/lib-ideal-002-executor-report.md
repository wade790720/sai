# LIB-IDEAL-002 執行者報告：來源修訂沿革與 PDF 頁碼溯源

分支：`worktree-agent-ac6ea8f12336f0dfd`（rebase 到 `origin/main` 的 `cce4d63`）。已提交，未推送。

## 來源身分的設計決定

同一個 Workspace 裡，collection 檔案跨匯入的身分是「上傳路徑」：collection item 的 `original_path`，也就是去掉共同上層資料夾之前的路徑。比對時不分大小寫（Owner 用 Windows），顯示時保留上傳時的寫法。選它的原因是既有模型已經存這個值，不需要新的儲存。

- 先比 bytes。同 bytes 是完全重複，照舊記 `same_bytes_as`，永遠不是新版本。
- 同路徑、不同 bytes，是最新一版的下一版。記 `revision_of`（上一版的 source id）、`revision`（第一版是 1）、`lineage`（第一版的 source id）。
- 新版本沿用這條鏈的 `independence_key`。同一份文件的新版本是同一個出處，不算第二份獨立佐證。
- 換路徑、改檔名、URL 匯入或其他 Workspace，都算另一份來源。用相似文字或標題判斷修訂不在範圍內。

## 做了什麼

1. **修訂鏈**（`sai/knowledge/ingestion/collection.py`）：`_prior_copies` 多回傳 `path:<上傳路徑>` → 該路徑最新一版。`_stage` 在同 bytes 檢查之後判斷修訂。同一秒做的兩次 inventory 不會打亂順序，因為依版本號排序。
2. **只追加，不覆寫**：每一版都是自己的 staging run 和 source id。舊版本的文字、segments 和 staged bundle 都不動。引用指向 source id 與 segment id，所以會落在它當時引用的版本。
3. **來源頁**（`sai/knowledge/library.py`）：`page()` 回傳 `revisions: [{id, revision, content_hash, imported_at, current}]`，由舊到新；只有一版時是 `[]`。新增 `segments()`（啟用的 segments，或 staged 的 `segments.jsonl`，檢查與 `_text` 相同）和 `locate(source_id, quote)`。
4. **PDF 頁碼**：`SourceSegment.page` 是新欄位（PDF 才有，從 1 起算的實體頁）。`intake._load_pdf` 把附件讀取器的頁界傳下去，`segment_text` 依段落第一個字所在的頁給頁碼。各頁之間以空行相接，所以一段不會跨兩頁。如果正規化移動了位移，就不給頁碼並加一則警告，不會猜。
5. **引文定位**（`sai/runtime/essence.py`）：`locate_quotes` 為每個通過的引文檢查加上 `segment_id` 和 `page`，邏輯句和衝突兩邊都會加。存下的 row 也保留它們。`PIPELINE_VERSION` 不變，所以舊結果不會變成過時。
6. **無文字層的掃描檔**：照舊是 `pdf_no_text_layer`，不進 staging。collection 卡片已經逐檔顯示「掃描檔，需要 OCR」，本票沒有改這部分，只加了測試。
7. **UI**（`LibraryView.tsx`、`model.ts`、zh-TW 與 en 的 `saiShell.json`）：來源頁列出各版本，可以點開其他版本。引文的「為什麼」裡會顯示「第 N 頁 · 第 M 段」。`quoteLocator()` 有一則 vitest。
8. **文件**：在 SPEC 新增 `source_revisions` 段，版本號沒有升（見「要人決定什麼」）。CURRENT_STATE 的 `knowledge-intake-pipeline` note 補了一句。zh-TW 與 en 手冊的能力表那一列已更新。LOG 加了一筆。

## 獨立測試 FAIL 後的修正

1. **空白頁讓整份 PDF 失去頁碼（BLOCKER）**：原因是空白頁留下四個換行，正規化把它們併成兩個，頁界的檢查因此整個放棄。現在 `intake._join_pages` 會跳過空白頁，再把各頁接起來。空白、只有圖或掃描的中間頁不會收到任何段落，其他頁的頁碼保持正確。
2. **一份文件只算一筆**：`Library._lineage_index()` 算出要隱藏的 id。目錄、主題數、「同主題的其他來源」和主題萃取都只用一條鏈的最新版。同 bytes 的副本在同一個架位上只算一筆：第一份在這個架位時用第一份，否則用最早上架的那份。Owner 移到別處的副本，仍在它自己的架位上顯示。`POST /v1/essence` 帶 `source_ids` 時，一份文件只留一個 id；單獨要求舊版本仍可執行。舊版本與副本都能用 id 打開。
   - 原本 main 對副本什麼都不做，目錄會列出每一份。改成「每個架位一份」而不是「全部隱藏」，原因是：全部隱藏會讓 Owner 移走第一份之後，主題整個消失。`m9-library` 的 E2E 會在同一次執行裡重複拖入同 bytes，全部隱藏時這個 E2E 就壞了。
3. **大小寫**：身分路徑用 casefold 比對，item 保留上傳時的寫法。測試員的 `test_case_difference_is_another_source` 是記錄舊行為的，已改成 `test_case_difference_is_the_same_source`。
4. **效能**：版本清單用 `_lineage_index()`，依 shelves 檔的狀態（mtime、大小）和來源快取快取。新匯入會新增一行 shelves，所以會重建。有一個測試確認兩次開來源頁之間不會重建，新匯入之後會重建。
5. **E2E**：測試員的 `ui/e2e/tester-lib-ideal-002.spec.ts` 原本要靠外部準備的 PDF 資料夾，而且預期兩筆。現在改成自己產生 PDF，預期一份文件一筆，預設開最新版，可以切到第 1 版，zh-TW 與 en 的定位文字都會檢查。
6. **已知且接受**：跨兩頁（或兩段）的引文不會有定位。檢查本身照常通過，只是沒有頁碼和段落。

## 測試

全部用 mock。`tests/knowledge/test_source_revisions.py` 有 7 個測試，測試員的 `tests/knowledge/test_lib_ideal_002_tester_edges.py` 有 7 個，都已提交。

- `python -m pytest -q`：`3374 passed, 1 skipped in 1105.78s (0:18:25)`
- `npx vitest run --dir src`：`Test Files  39 passed (39)`、`Tests  229 passed (229)`
- `tsc -p tsconfig.app.json --noEmit` 和 `tsc -p tsconfig.node.json --noEmit`（buildinfo 放在 scratch）：都是 exit 0
- `vite build`（wrapper config，outDir 和 cacheDir 放在 scratch）：`✓ built in 1.12s`
- Playwright：在新的隔離 sandbox runtime（:8796）和 vite（:5181）上，`m9-library.spec.ts` 加 `tester-lib-ideal-002.spec.ts` 是 `6 passed (28.9s)`，`m8-collection.spec.ts` 是 `1 passed (3.5s)`
- `python scripts/validate_docs.py`：`validate_docs: PASS`

## 沒做什麼

- 新版本不會繼承上一版的 Owner 架位或顯示名稱。同一個資料夾通常會落到同一個主題，但 Owner 手動移過的架位不會跟著走。
- growth engine 的 provenance 沒有加頁碼。它用重新切段的文字，segment id 不一定對得上存下的 segments。
- 沒有 OCR。沒有印刷頁碼，只有實體頁。
- 沒有呼叫任何真模型。

## 要人決定什麼

1. SPEC 的 `spec_change_policy` 要先核准才能升版本號。`source_revisions` 段已經寫好，版本號維持 0.20，等首席架構師審核。
2. 用上傳路徑當身分，是否足夠？一個常見情況是：Owner 第一次拖整個資料夾，第二次只拖一個檔案。這時路徑不同，會變成另一份來源。
