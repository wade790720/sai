# docs/reports

這裡放 ticket 的設計稿、驗收報告、量測結果與截圖證據。

## 命名

- 檔名與資料夾一律用 `YYYY-MM-DD-主題`，日期在前，列出來就照時間排序。
- 日期是報告寫成的那一天。主題用小寫英文加連字號，ticket 代號照原樣寫（例：`2026-11-01-uiux-fix-a11y-001`）。
- 一份報告配一批截圖時，資料夾與 `.md` 用同一個名稱（例：`2026-11-01-uiux-audit/` 與 `2026-11-01-uiux-audit.md`）。
- `scripts/library_benchmark.py` 與 `scripts/v1_5_acceptance_prep.py` 產出的檔名已照這個規則。

## 留什麼

- 只留還被 SPEC、STATE、ADR、handbook 或程式碼引用的報告，以及交接文件。
- 沒有人引用的報告直接刪除，不另開封存資料夾（與 ADR-100 同一原則）。內容留在 git 歷史。
- 一般 executor report 寫在 Notion 與 LOG，不放這裡。

## 找回已刪除的報告

LOG 舊的列寫的是舊路徑。用下面的指令找回內容：

```bash
git log --all --format=%h -1 -- docs/reports/<舊檔名>
git show <commit>^:docs/reports/<舊檔名>
```

2026-11-06 整理：刪除 54 個沒有引用的項目，其餘 42 個改成日期在前的名稱。
