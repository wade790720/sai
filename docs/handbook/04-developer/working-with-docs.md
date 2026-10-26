# 如何改文件（DOCS）

## 兩層

| 層 | 放什麼 | 權威？ |
|----|--------|--------|
| `docs/source/*` | SPEC / STATE / LOG / DECISIONS / ROADMAP | **是** |
| `docs/handbook/*` | zh-TW 敘事手冊 | 否（解說） |

## 改手冊

1. 編輯 `docs/handbook/**/*.md`  
2. 若新頁：更新 `docs/handbook/index.yaml`  
3. `python scripts/build_docs_bundle.py`  
4. 在開發版文件入口（`/next?view=docs`）查看  

## 改狀態真相

只能更新 `CURRENT_STATE` / `LOG`（經 `devlog.py`）等 canonical 檔——**不要**在 handbook 發明第二份狀態資料庫。

## 截圖與證據不進 git

- 截圖、錄影、QA 的 JSON 與腳本都是證據。證據不進 git。
- 證據放在 side-session-notes，或放在證據封存資料夾：`C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\<報告資料夾>\`。
- 報告（`docs/reports/**/*.md`）只連到證據，不帶證據本身。
- 一份報告最多留 3 張關鍵截圖在 repo。要留時，用 `git add -f`。
- `.gitignore` 會擋下 `docs/reports/` 子資料夾中 `.md` 以外的檔案。
- 封存資料夾根目錄有 `SHA256SUMS.txt` 與 `manifest.json`，可用來核對每個檔案。

## 驗證

```bat
python scripts/validate_docs.py
python scripts/build_docs_bundle.py
```
