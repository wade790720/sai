# 如何改文件（DOCS）

## 兩層

| 層 | 放什麼 | 權威？ |
|----|--------|--------|
| 手冊 `docs/handbook/` 第一層的八頁 | 核心層：為什麼、是什麼、怎麼運作、什麼不該做 | **是**：產品方向（只由 Owner 修改） |
| `docs/source/*` | SPEC / STATE / LOG / DECISIONS / ROADMAP | **是**：實作細節與紀錄 |
| 手冊其餘頁面 | zh-TW 解說 | 否（解說） |

核心層與 SPEC 衝突時，停下來交給 Owner 決定，不自行選邊。

## 改手冊

1. 編輯 `docs/handbook/**/*.md`  
2. 若新頁：更新 `docs/handbook/index.yaml`  
3. 在開發版文件入口（`/next?view=docs`）查看  

## 改狀態真相

只能更新 `CURRENT_STATE` / `LOG`（經 `devlog.py`）等 canonical 檔，**不要**在 handbook 發明第二份狀態資料庫。

## 拆檔後怎麼改 canonical 檔

`SPEC.yaml`、`CURRENT_STATE.json`、`DECISIONS.json` 是索引，內容一個部分一個檔。目的是讓每次開工只讀需要的部分，不必整份載入。

| 要改什麼 | 改哪裡 |
|----------|--------|
| SPEC 某一段 | `docs/source/spec/<key>.yaml`；新段落＝新檔＋在 `SPEC.yaml` 的 `sections` 加一行（順序就是 SPEC 的順序） |
| SPEC 版本 | `spec/system.yaml` 的 `system.version`，以及 `SPEC.yaml` 的 `system_version` |
| CURRENT_STATE 某一部分 | `docs/source/state/<key>.json`；短的值直接寫在 `CURRENT_STATE.json` |
| 新增一個 system | `state/systems/<name>.json`，並把名稱加進 `CURRENT_STATE.json` 的 `systems.order` |
| 新增 ADR | 先做下面的「新增 ADR 之前」。然後寫 `docs/source/decisions/ADR-NNN.json`，再跑 `python scripts/ctx.py reindex` |
| LOG | 只用 `python scripts/devlog.py add`；不改、不搬舊列（`verify_log_corrections.py` 用列號核對） |
| 退役 SPEC 段落、state 部分或 ADR | `python scripts/ctx.py retire spec|state|adr ...` 會刪除檔案，並在索引留一行：代號、標題、退役日期、由什麼取代。SPEC 和 state 的那一行留在自己的索引；ADR 的那一行搬到 `docs/source/decisions/RETIRED.json`，所以 `DECISIONS.json` 只列生效中的 ADR。不留 `archive/` 資料夾 |
| 查已退役的代號 | `python scripts/ctx.py adr <代號>`（`spec`、`state` 相同）會印出索引那一行，以及從 git 歷史讀內容的指令 |

`LOG.jsonl` 用 `merge=union` 合併（`.gitattributes`）：新增的列不會衝突。更新分支用 `git rebase main`，`main` 的列會排在前面。`git merge main` 會把自己的列排到上面，等於搬動舊列，所以不用。`data/dev/executions.jsonl` 只是本機鏡像，不進 git。

`ui/src/generated/docs.bundle.json` 是產生出來的檔，不進 git，不要手改。`npm test`、`npm run dev`、`npm run build` 之前會自動產生它；dev server 開著時，`docs/` 一改就重新產生。要手動產生：在 `ui` 執行 `npm run docs:bundle`。

改完跑 `python scripts/ctx.py brief --write`，再跑 `python scripts/validate_docs.py`。驗證會檢查索引和檔案是否一致、BRIEF 是不是最新，以及閱讀預算：每次開工必讀（AGENTS.md＋BRIEF＋常駐規則）不超過 8,000 token，單一檔不超過 8,000 token。`python scripts/ctx.py budget` 可看目前用量。

程式要整份文件時，用 `sai.docs_source` 的 `load_spec`、`load_state`、`load_decisions`，不要自己讀索引檔。

## 新增 ADR 之前：先掃過現有的 ADR

Owner 在 2026-11-06 定的規則：生效中的 ADR 不能互相矛盾。新增一份之前，照下面做。

1. 跑 `python scripts/ctx.py adr`，讀過所有生效中 ADR 的標題。
2. 同一個主題的 ADR，每一份都用 `python scripts/ctx.py adr <代號>` 讀全文。
3. 新的 ADR 寫明它比對過什麼、取代了什麼：
   - `checked_against`：讀過並比對過的 ADR 代號清單。
   - `replaces`：被取代的 ADR 代號或條款的清單（例：`"ADR-097 point 3"`）。沒有取代任何東西就寫 `"nothing"`。
4. 舊的 ADR 在同一個 PR 處理。整份被取代：退役（`python scripts/ctx.py retire adr <代號> --replaced-by "<新代號>"`）。只改一部分：改它的內文，並在 `amended` 記一筆（日期、改了什麼、為什麼）。被刪掉的原文不留在檔案裡，只在 git 歷史。
5. 送出前再確認一次：兩份生效中的 ADR 不能對同一件事說不同的話。

`validate_docs` 會檢查編號大於 ADR-101 的 ADR：都要有 `checked_against`（代號要在索引裡）與 `replaces`。內容有沒有矛盾，程式檢查不出來，要靠第 2 步。

## 變更影響檢查（提議中的慣例，尚未核准）

> 狀態：提議。2026-10-28 由 SAI-INTELLIGENT-LIBRARY-CLOSEOUT-001 提出，待 Chief Architect 與 Owner 決定。AGENTS.md 沒有改。

Sai 的能力有實質改變時，執行者要做一次文件與 Roadmap 的影響檢查。實質改變包括：做好或移除一項功能、合併 PR、改架構契約、新能力或新整合、改權限或同意的行為、驗收通過或退回、棄用、規劃中的能力變成已做好、測試發現新的限制。

每次都回答這七題，寫進那張票的報告：

1. 影響哪些 Architecture Atlas 節點？
2. 哪些手冊頁描述這些節點？
3. 哪些 Roadmap 節點或里程碑要改？
4. `CURRENT_STATE` 還正確嗎？
5. `SPEC` 或 ADR 需要 Owner 明確決定嗎？
6. zh-TW 與 en 兩種手冊都要改嗎？
7. 有沒有新的未解發現，要寫進 `OPEN_QUESTIONS`？

規則：

- 狀態只寫在 canonical 檔（`CURRENT_STATE`、`ROADMAP`、`SPEC`、`DECISIONS`、`LOG`、`OPEN_QUESTIONS`）。Atlas 與手冊只投影這些狀態，不另外手寫一份。
- 「程式已合併」「工程驗證通過」「產品驗收通過」是三種不同的狀態，要分開寫。
- 引文比對不等於事實或語意正確；人工確認不等於獨立證據。

## 截圖與證據不進 git

- 截圖、錄影、QA 的 JSON 與腳本都是證據。證據不進 git。
- 證據放在 side-session-notes，或放在證據封存資料夾：`C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\<報告資料夾>\`。
- 報告（`docs/reports/**/*.md`）只連到證據，不帶證據本身。
- 一份報告最多留 3 張關鍵截圖在 repo。要留時，用 `git add -f`。
- `.gitignore` 會擋下 `docs/reports/` 子資料夾中 `.md` 以外的檔案。
- 封存資料夾根目錄有 `SHA256SUMS.txt` 與 `manifest.json`，可用來核對每個檔案。

## 驗證

```bat
python scripts/ctx.py brief --write
python scripts/validate_docs.py
```
