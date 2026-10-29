# LIB-IDEAL-002 執行者報告：來源修訂沿革與 PDF 頁碼溯源

分支：`worktree-agent-ac6ea8f12336f0dfd`（rebase 到 `origin/main` 的 `cce4d63`）。已提交，未推送。

## 來源身分的設計決定

同一個 Workspace 裡，collection 檔案跨匯入的身分是「上傳路徑」：collection item 的 `original_path`，也就是去掉共同上層資料夾之前的路徑。選它的原因是既有模型已經存這個值，不需要新的儲存。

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

## 測試

`tests/knowledge/test_source_revisions.py` 有四個測試，全部用 mock：PDF segment 的頁碼；完全重複和修訂的區分（三版鏈、換路徑、舊版本文字不變、舊引文在舊版找到第 3 頁）；essence 引文帶 segment 和頁碼並存下；掃描檔不進 staging。

- `python -m pytest -q`：`1 failed, 3351 passed, 13 skipped in 1075.06s`。唯一失敗的是 `tests/ui/test_attachment_composer_003d.py::test_state_machine_checks_pass`，原因是 worktree 沒有 `ui/node_modules`（`Cannot find package 'typescript'`），與本票無關。
- `python -m pytest -q tests/knowledge tests/test_runtime_chat_003b.py`：`246 passed`。
- `python scripts/validate_docs.py`：`validate_docs: PASS`。

## 沒做什麼

- 沒有跑 vitest、tsc、vite build 和 Playwright E2E。這個 worktree 沒有 `ui/node_modules`，依規定沒有安裝。UI 的改動沒有驗證過。
- 新版本不會繼承上一版的 Owner 架位或顯示名稱。同一個資料夾通常會落到同一個主題，但 Owner 手動移過的架位不會跟著走。
- growth engine 的 provenance 沒有加頁碼。它用重新切段的文字，segment id 不一定對得上存下的 segments。
- 沒有 OCR。沒有印刷頁碼，只有實體頁。
- 沒有呼叫任何真模型。

## 要人決定什麼

1. SPEC 的 `spec_change_policy` 要先核准才能升版本號。`source_revisions` 段已經寫好，版本號維持 0.20，等首席架構師審核。
2. 用上傳路徑當身分，是否足夠？一個常見情況是：Owner 第一次拖整個資料夾，第二次只拖一個檔案。這時路徑不同，會變成另一份來源。
