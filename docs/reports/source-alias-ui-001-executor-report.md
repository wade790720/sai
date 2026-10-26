# SOURCE-ALIAS-UI-001 執行者報告

分支：`source-alias-ui-001`（自 `semantic-extraction-001` 的 `fc30aeb` 開出）。這張票單獨一個 commit，不推送。

## 做了什麼

來源頁可以加上一個人給的別名。加上之後，中文查詢打得到英文來源。別名不出現在標題、摘錄或引用裡。

- `SaiCore` 持有一份 `SourceAliasStore`，搜尋與對話的 retriever 共用它。`supplied_by` 由寫入路由固定為 `HUMAN_SUPPLIED`，actor 記為 `user`，不採用客戶端傳來的值。
- `POST /v1/library/sources/{id}/aliases`。來源必須已在這個 Workspace，否則 404。空別名 400。
- `GET` 來源頁多回 `aliases`。
- 圖書館抽屜有別名區：既有別名、輸入、加上。
- 測試：`tests/knowledge/test_source_alias_ui.py`。對 `source.heron` 加上「蒼鷺調查」後，`/v1/knowledge/search` 的中文查詢命中該來源，回傳的 title 與 excerpt 都不含這個別名。

`CURRENT_STATE` 的 `knowledge-runtime-retrieval` note 補了一句，並把先前「還沒有別名路由」改成那段 closeout 當時的事實。沒有新增 system 鍵。狀態仍是 verified。

## 沒做什麼

- 沒有自動翻譯，也沒有回填既有來源。
- 沒有改 `source_alias.py` 的比對規則。
- 沒有寫 Playwright。驗收是搜尋命中與引用不含別名，由上面的 HTTP 測試覆蓋。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有停、也沒有重開 8787。

## 要人決定什麼

`knowledge-runtime-retrieval` 沒有單獨的別名鍵。這張票把路由和畫面補進既有 note。若要獨立的 system 鍵，要改 ROADMAP 的 `state_key`，那是受保護路徑。

持久的 core 一律用 `SAI_ROOT` 下的同一個別名檔，即使知識庫根目錄不是預設位置。這是為了讓搜尋和對話讀同一份。若希望自訂根目錄的知識庫仍配一個空的別名庫，要人定。

## 四項檢查

- `python scripts/validate_docs.py`：PASS（log corrections 4 findings，皆已由有效 supersession 更正）。
- `pytest -q`：3196 passed，1 skipped，1296.21s。第一次全量是 1 failed、3195 passed、1 skipped、1065.33s，失敗是別名寫入守衛還不認識圖書館路由；守衛改成只允許 `server.py` 寫入後重跑全量通過。
- `npx vitest run --dir src`（ui）：35 files，197 passed。
- `npx vite build`（ui）：成功，19.53s。既有的 500 kB chunk 警告還在。
