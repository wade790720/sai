# DOCS-CONTEXT-BUDGET-001 執行者報告

分支：`claude/docs-context-budget-001`（自 `main` 的 `982fa8b` 開出）。Owner 在 2026-11-01 批准開工。不進 `main`，由 Owner 合併。

## 結果

每次開工必讀的文件，從約 17 萬 token 降到約 3,500 token。

| 項目 | 之前 | 之後 |
|------|------|------|
| 每次開工必讀（AGENTS＋常駐規則＋SPEC＋CURRENT_STATE） | 約 170,785 | 約 3,463（AGENTS＋BRIEF＋常駐規則） |
| 涉及架構時再加 DECISIONS | 約 230,902 | 只讀用到的 ADR，一份約 500 |
| 一張 Knowledge 小修票的例子（Tier 0＋2 段 SPEC＋2 個 STATE 部分＋1 份 ADR） | 約 230,902 | 約 15,084 |
| `AGENTS.md` | 約 3,316 | 約 1,621 |

估算方式：中日韓文字 1 字約 1 token，其他字元約 3.6 字元 1 token（`sai.docs_source.estimate_tokens`）。上表的例子裡有一個超出預算的豁免檔（約 8,460），不算它的話約 6,600。

## 做了什麼

1. **拆檔，內容不變**。`SPEC.yaml`、`CURRENT_STATE.json`、`DECISIONS.json` 保留原檔名，改成索引。內容放在 `docs/source/spec/`（82＋1 個段落檔）、`state/`（`systems` 129 個檔、`ui` 32 個檔、其餘每個鍵一檔）、`decisions/`（每個 ADR 一檔）。SPEC 依頂層鍵按文字切開，連前面的說明註解一起放進該段的檔案；依序拼回去，和原檔逐位元組相同。
2. **單一載入點** `sai/docs_source.py`：`load_spec`、`load_state`、`load_decisions` 回傳和原本單一檔案一樣的物件。`build_docs_bundle.py`、`validate_docs.py`、`devlog.py`，以及 runtime 讀 SPEC 版本的 `_detect_spec_version` 都改用它。沒有索引的舊格式（例如測試 fixture）照舊可讀。
3. **查詢工具** `scripts/ctx.py`：`spec`、`state`、`adr`、`log`、`budget`、`brief`、`reindex`。`devlog.py` 加 `tail`。
4. **BRIEF**：`docs/source/BRIEF.md` 由 `ctx.py brief --write` 產生，內容包括版本、階段、前五項優先、系統狀態統計與未驗證清單、各份文件的位置、查詢指令，約 1,630 token。
5. **AGENTS.md 精簡**：每條規則保留短版。細節原文搬到 `docs/handbook/04-developer/agent-reference.md`，並加入手冊索引。`.cursor/rules/sai-continuity.mdc` 改成只要求讀 AGENTS 與 BRIEF。
6. **預算護欄**：`validate_docs.py` 新增三項檢查。第一，索引和檔案要一致（沒有缺檔、沒有孤兒檔、ADR 索引列和檔案相符、`system_version` 和 `system.version` 相符）。第二，BRIEF 必須是最新的。第三，閱讀預算：Tier 0 ≤ 8,000、AGENTS ≤ 2,500、BRIEF ≤ 3,000、每個索引和部分檔 ≤ 8,000。豁免要在 `BUDGET_EXEMPT` 寫明理由。
7. **搜尋排除**：新增 `.cursorindexingignore`，把 `docs/reports/`、`LOG.jsonl`、`data/dev/executions.jsonl`、`ui/src/generated/` 排除在 Cursor 的程式碼搜尋外，但仍可指名開啟。
8. **治理紀錄**：ADR-093；SPEC 0.25 → 0.26，新增 `docs_layout` 段落；CURRENT_STATE 的 `spec_version`、`systems.continuity-docs`、`next_priorities` 第一項；手冊的 `getting-started.md`、`working-with-docs.md` 與 `README.md` 說明新的讀法和改法。
9. **測試**：新增 `tests/test_docs_context_budget.py`（16 個，已列入 quick）。`test_dev_docs_portal_roadmap.py` 改用 loader 讀 STATE。

## 驗收對照

- 等價檢查：`python scripts/split_docs_source.py --check-against 982fa8b` 在拆檔完成、還沒改內容時 PASS（SPEC 逐位元組相同；STATE、DECISIONS 完全相等，key 順序也相同）。之後對 `main` 的差異只有本票刻意加的內容：SPEC 少 1 行（舊版本號）、多 61 行（新版本號、change_note、`docs_layout`）；STATE 只有 `spec_version`、`continuity-docs`、`next_priorities[0]` 三處；DECISIONS 只多了 ADR-093。
- `docs.bundle.json`：重新產生後，`spec`、`state`、`decisions`、`log`、`handbook` 等內容和拆檔前相同。差異只在 `generated_at` 和 `sources`（行號改成指向索引列）。ADR 在 portal 的「在編輯器開啟」仍然對得到每個 ADR。
- 預算檢查已接進 validate_docs，超標的 fixture 會失敗，非常駐的 `.mdc` 不計入 Tier 0（測試涵蓋）。

## 沒做什麼（和 ticket 寫的不同之處）

- **LOG 沒有按月歸檔**。`verify_log_corrections.py` 用「`LOG.jsonl` 第幾列加 sha256」驗證歷史，搬動任何一列都會打壞這個 release gate。改成單檔保留，另加 `ctx.py log` 和 `devlog.py tail`，並在規則裡禁止整份讀。
- **`docs/reports/` 沒有搬到 archive**。LOG 舊列和 Notion ticket 都寫死了這些路徑，LOG 又不能改。改用 `.cursorindexingignore` 把它排除在搜尋外。
- **CURRENT_STATE 的歷史鍵沒有刪**（`capture_m5`、`v4_wave1` 等）。刪掉會改到內容，而且有些鍵是 ROADMAP 的 `state_key`，ROADMAP 是保護路徑。現在每個鍵各自一檔，不讀就不花 token。
- 沒有大量改寫程式碼註解，只在 AGENTS.md 加上「註解寫原因、不寫 ticket 代號」的規則。
- 沒有改 ROADMAP、手冊 00／01／05、`ui/src/features/dev-docs/**`。
- 沒有處理這張 ticket 頁尾的另外 8 項。
- 沒有更新 Notion 上這張 ticket 的狀態（工具呼叫被拒）。

## 要人決定什麼

1. **SPEC 有兩段 `knowledge_growth`**（現在的 `spec/knowledge_growth.yaml` 和 `spec/knowledge_growth-2.yaml`）。YAML 解析時第一段整段被第二段蓋掉，這在拆檔前就是這樣。validate 現在會印警告。要由 Owner 決定：第一段是要併進第二段、改名，還是刪掉。
2. **`state/systems/knowledge-intake-pipeline.json` 超出預算**（約 8,460 token，單一個 `note` 字串）。目前列為豁免。精簡它是內容變更，建議另開一張小票。
3. `next_priorities` 的前幾項多半是「已完成」紀錄，BRIEF 會照抄。要不要整理，由 Owner 決定。

## 四項檢查

- `python scripts/validate_docs.py`：PASS（另有一則 `knowledge_growth` 重複的 WARN）。
- `pytest -q -n 4 --dist loadgroup`（完整套件，執行者自己跑）：4339 passed，3 skipped，2 failed，218.33s。失敗的是 `test_test_isolation_001.py::test_15_credentials_present_still_cause_no_egress` 和 `test_test_isolation_002.py::test_runtime_server_refuses_the_real_root[upper]`，都是子行程逾時。在未修改的 `main`（`982fa8b`）上，同一個環境也是這兩個失敗，所以不是本票造成的。
- `pytest -q -m quick`：539 passed，2 skipped，2 failed（同上兩個），208.90s。此時新測試檔還沒列入 quick。
- `npx vitest run --dir src`（ui）：49 files，266 passed，5 failed。失敗的是 `roadmapMap.test.tsx` 4 個（預期中文、拿到英文的畫面語言斷言）與 `highlight/model.test.ts` 的 `pickerRows` 1 個（排序比對）。在未修改的 `main` 上，同一個環境也是這 5 個失敗。
- `npx vite build`（ui）：成功，4.05s。既有的 500 kB chunk 警告還在。

測試指引：無

## 第二輪（Owner 2026-11-01 回覆後）

Owner 對上面「要人決定什麼」的回覆：合併與精簡同意；next_priorities 可以整理；過時內容先出審查表；核心層加進保護路徑並改權威順序。

1. **`knowledge_growth` 合併**：以 LIVING-003 那段為主體，把 LIVING-001 那段才有的 6 個欄位（`model_call`、`core_rule`、`auto_creatable`、`never_automatic`、`required_on_every_write`、`storage`）併進去，終身狀態的規則寫成 `lifecycle_terminal`。合併前，這 6 個欄位（含 10/30–10/31 的授權規則）在解析後的 SPEC 與文件入口裡都看不到。逐欄比對：兩段的內容都完整保留。SPEC 頂層鍵重複現在是 validate 錯誤，不再只是警告。
2. **intake note 精簡**：`systems.knowledge-intake-pipeline` 從約 8,458 降到約 1,057 token，改成九項現況和一份待辦。note 裡標「未合併」的項目都已經在 main 的程式裡（逐一 grep 確認），已改正；重複的 LIB-IDEAL-004 段落只留一份。舊全文原樣保存在 LOG `DOCS-CONTEXT-BUDGET-001-INTAKE-NOTE`。預算例外清單已清空。
3. **next_priorities**：從 29 項降到 11 項，只留還沒完成的事。拿掉的項目都先查過 LOG 或程式碼，原文保存在 LOG `DOCS-CONTEXT-BUDGET-001-PRIORITIES`。
4. **權威順序與保護路徑**（ADR-094）：手冊 00／01／02 是核心層，決定產品方向，只由 Owner 修改；SPEC 決定實作細節；兩者衝突時以 `CORE CONFLICT` 停下來。`docs/handbook/02-how-sai-works/**` 加進保護路徑。改了 AGENTS.md、常駐規則、`docs/README.md`、`working-with-docs.md`、核心憲章開頭（受保護，Owner 同意），以及 SPEC `docs_layout.authority_layers`。
5. 過時的 SPEC、ADR 與 STATE 審查表另外交給 Owner 勾選，這張票不封存任何東西。

檢查：`python scripts/validate_docs.py` PASS（沒有警告）；`pytest -q -m quick` 539 passed、2 skipped、2 failed（同上兩個環境既有失敗）。Tier 0 約 3,600 token。

測試指引：無
