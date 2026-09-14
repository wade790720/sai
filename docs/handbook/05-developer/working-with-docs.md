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
4. UI `/docs/handbook` 查看  

## 改狀態真相

只能更新 `CURRENT_STATE` / `LOG`（經 `devlog.py`）等 canonical 檔——**不要**在 handbook 發明第二份狀態資料庫。

## 驗證

```bat
python scripts/validate_docs.py
python scripts/build_docs_bundle.py
```
