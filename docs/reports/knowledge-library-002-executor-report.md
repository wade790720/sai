# KNOWLEDGE-LIBRARY-002 執行者報告

分支：`knowledge-library-002`（自 `main` 的 `213d37a` 開出）。未提交。

## 做了什麼

知識視圖多了一個「圖書館」分頁。左邊是領域、主題兩層，可以收合；右邊是來源（標題、類型、匯入日期、啟用與否、被引用次數）和搜尋。點來源開抽屜：摘要、原件、概念、候選、引用次數、同主題的其他來源。移架用既有的 Listbox 選領域與主題。重新整理後架位還在。

- 新目錄 `ui/src/features/sai-home/knowledge/library/`：`LibraryView.tsx`、`model.ts`、`model.test.ts`、`library.css`。沒有新的下拉、沒有 3D、沒有動畫。
- `KnowledgeView.tsx` 加上地圖／圖書館分頁。預設仍是地圖，Escape 在地圖上的行為不變。
- `runtimeApi.ts` 加了四個呼叫：`GET /v1/library`、`GET /v1/library/sources`、`GET /v1/library/sources/{id}`、`POST .../shelf`。
- `saiShell.json` 的 zh-TW 與 en 都有圖書館字串。
- `ui/e2e/m9-library.spec.ts`：合成資料夾（Course、Books）→ 兩層目錄 → 移到另一個主題 → 重新整理後仍在新架位。打到 `:8787` 的請求會直接失敗。
- 「問這份」把來源放進既有的 `selected_context`（type、id、label、summary），下一次送出帶上它，並切到對話。這需要 `useConversation.ts`、`attachments/model.ts` 的送出紀錄，以及 `SaiHomeNext.tsx` 接上。票面的檔案清單沒有這三個，沒有它們按鈕到不了對話。

`CURRENT_STATE` 的 `knowledge-intake-pipeline` note 補了一句。沒有新增 system 鍵。

## 沒做什麼

- 沒有拖曳，也沒有讓人打一個全新的領域或主題名稱。v1 的「移到…」是在既有架位裡選。
- 來源頁的「引用過它的回答」目前是次數。`GET /v1/library/sources/{id}` 只回 `citation_count`，沒有回答本文。沒有為了這張畫面改後端。
- 同主題的其他來源是再用列表接口濾出來的，不是新欄位。
- 問這份沒有把本機檔案重新做成附件。來源 id 走 `selected_context`，不是新的上傳協定。
- 沒碰受保護路徑，沒有改 SPEC，沒有改 ROADMAP。
- 沒有停、也沒有重開 8787。

## 要人決定什麼

ROADMAP 的 `knowledge-library` 仍沒有 `state_key`。這一句寫在既有的 `knowledge-intake-pipeline`。若要獨立狀態，要由架構側補鍵。

若抽屜要列出引用過它的回答本文，後端要多一個欄位。這張票的改哪裡沒有 `server.py`。

若移架要能新建領域或主題名稱，需要一個文字欄。v1 只用 Listbox 選既有標籤。

## 隔離 runtime 誤寫

第一次 E2E 開在 `localhost:5173`，那是另一個畫面，請求打到正在跑的 `:8787`，圖書館路由回 404。合成資料進了本人的 `data/`：集合 `col_eb4f49d209efb0d44ea7`、`col_56831855b88cb90798d0`，以及對應的 staging 與兩個 blob。磁碟上的這些檔已經刪掉。8787 的行程沒有重開，記憶體裡可能還留著這兩個集合 id。通過的那次改走 `http://127.0.0.1:5173`，API 是隔離的 `:8795`。

## 四項檢查

| 指令 | 結果 |
|---|---|
| `python scripts/validate_docs.py` | PASS（log corrections 4 findings，皆已由有效 supersession 修正）。LOG 追加後再跑一次，仍是 PASS。 |
| `pytest -q` | 3188 passed，1 skipped，1147.11s |
| `npx vitest run`（在 `ui`） | 196 passed；另外 11 個 `e2e/*.spec.ts` 被 vitest 載入而失敗（Playwright 的 `test()`，含新的 `m9-library`）。`npx vitest run --dir src`：35 files，196 passed。`npx playwright test e2e/m9-library.spec.ts`（`E2E_BASE_URL=http://127.0.0.1:5173`，runtime `:8795`）：1 passed，26.9s |
| `npx vite build`（在 `ui`） | 成功，11.29s。既有的 chunk 大於 500 kB 警告仍在 |
