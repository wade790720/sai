# DOCS-ARCHIVE-001 執行者報告

分支：`claude/docs-archive-001`，從 `claude/docs-context-budget-001` 的 `3c7aac4` 開出。這張票依賴前一張的拆檔結構，所以兩條分支要依序合併。不進 `main`，由 Owner 合併。

依據：Owner 在 2026-11-01 勾選的「過時內容審查表」，在 Notion 上是 DOCS-CONTEXT-BUDGET-001 的子頁面。

## 做了什麼

原則是封存，不刪除。被封存的東西都還在 `archive/`、git 與 LOG 裡，只是不再算進有效的 SPEC、DECISIONS 與 CURRENT_STATE。

1. **封存工具**：`python scripts/ctx.py archive spec|state|adr ...`。validate 會檢查兩件事：archive 裡的每個檔都在索引中，以及 ADR 的狀態和存放位置一致（deprecated／superseded 一定在 `decisions/archive/`）。`ctx.py adr` 預設只列有效的 ADR；BRIEF 只算有效的 ADR（84／95）。
2. **ADR**
   - 封存 10 筆：003、005（由 080 取代）、007（由 093、094 取代）、008、011（由 080 取代）、020、025、041、042、043。每筆都加上 `retired`，寫明日期、理由與取代者。
   - 087、089 從 proposed 改成 accepted。
   - 054 標記為部分被 055 取代：只有搜尋供應商換成 Tavily，閘道、同意與預算規則都不變。
   - 012 只保留資料模型。刪掉的標題、決策與後果都原樣記在 `amended.removed`。
3. **SPEC（0.26 → 0.27）**
   - 封存 8 段：universes、visualization_lenses、live_board、runtime_circuit、future_systems、four_models、core_modules、memory。
   - `principles` 刪掉 universe-isolation，`knowledge_universe` 刪掉 zoom_levels，原文都在 LOG。
   - `ui` 改寫成 V4 首頁的說法，並註明 `@xyflow/react` 只用在開發用的 Roadmap 地圖。
   - 新增 `docs_layout.archive`。
4. **CURRENT_STATE**：封存 13 個 legacy system、9 個只是願望的 system，以及 7 個工作紀錄鍵（prepr_review、r001、v4_wave1 到 v4_wave4、home_feedback）。
5. **ROADMAP**（本票授權）：只移除指向已封存條目的 21 個 exempt_keys 與 8 個 state_key，節點本身不動。願望類的 future 節點原本就在，現在只是不再連到 STATE。
6. **scenes 退役**：檔案移到 `docs/source/archive/scenes/`。validate 與 bundle 不再讀取，bundle 的 `scenes` 固定是空的。
7. **其他配合修改**
   - 文件入口的 SpecView 拿掉「核心模組」清單，否則 core_modules 封存後畫面會壞。
   - validate 不再要求 SPEC 必須有 core_modules。
   - ADR-020 的遊戲化想法改列為 OPEN_QUESTIONS 的 OQ-036。
8. **核心憲章第 13 節**（本票授權）：「部分完成」那一行改成直接指向 CURRENT_STATE，不再列出已退役的模組。
9. ADR-095、AGENTS.md 新增一行「退役就用 archive，不刪除」、`agent-reference.md` 的 scenes 說明同步更新。

## 驗收對照

逐項比對 `3c7aac4` 的結果：

- SPEC 只少了那 8 段，有改動的只有 system（版本與說明）、principles、knowledge_universe、ui、docs_layout。
- STATE 只少了 7 個鍵與 22 個 system，有改動的只有 spec_version、next_priorities、continuity-docs。
- ADR 只多了 095。另外 14 筆有改動：封存的那幾筆只改了 status 並加上 `retired`；012、054、087、089 只改了上面列出的欄位，並加上 `amended`。
- 被封存的 SPEC 文字與 STATE 內容，和封存前完全相同。

## 沒做什麼、和審查表不同之處

- **`capture_m5`、`growth_m6b`、`sandbox_m7`、`research_auto_c`、`daily_editing`、`saas_prep` 沒有封存。** 審查表把它們列成工作紀錄，這是我列錯了：它們是 ROADMAP 能力節點的 `state_key`，記錄的是現行能力的狀態。把它們改成能力名稱，可以另開一張小票。
- 審查表沒列到的工作紀錄類 system（pr5-chief-review、multimodal-acceptance、living-004-epic、docs-handbook 等）照舊保留。
- `intervention_levels`：Owner 勾的是「預設建議：保留」，所以保留。
- 沒有刪掉 `sai/core/`、`sai/universes/` 的程式，那屬於另一項待辦。
- 沒有審查 `02-how-sai-works`，已另開 DOCS-CORE-REVIEW-001（Backlog）。
- 憲章第 13 節「已驗證」舉例裡的 Self Review，指的是已實作的回顧（MVP-005）；STATE 的 `self-review` 則是尚未實作的 SELF-001。兩者名稱相撞，這次沒改，留給 DOCS-CORE-REVIEW-001 處理。

## 要人決定什麼

1. 合併順序：先合併 `claude/docs-context-budget-001`，再合併這條。
2. 上面那 6 個以 ticket 命名的 STATE 鍵，要不要改成能力名稱。

## 四項檢查

- `python scripts/validate_docs.py`：PASS（沒有警告）。
- `pytest -q -n 4 --dist loadgroup`（完整套件，執行者自己跑）：4342 passed，3 skipped，2 failed，229.56s。失敗的是 `test_test_isolation_001.py::test_15_credentials_present_still_cause_no_egress` 和 `test_test_isolation_002.py::test_runtime_server_refuses_the_real_root[upper]`，都是子行程逾時；同一個環境下，未修改的 `main` 也是這兩個失敗。
- `npx vitest run --dir src`（ui）：266 passed，5 failed。失敗的是 `roadmapMap.test.tsx` 4 個與 `highlight/model.test.ts` 1 個，和 DOCS-CONTEXT-BUDGET-001 報告裡在未修改的 `main` 上看到的失敗相同。
- `npx vite build`（ui）：成功。`tsc -p tsconfig.app.json --noEmit`：沒有錯誤。

## 測試指引

對應頁面：`docs/handbook/05-tester/how-to-test.md`（文件入口部分）。

1. 用開發版開啟文件入口：`/?view=docs`（只在開發版有，正式建置沒有）。
2. 點「規格」：預期看到原則與權限，不再出現「核心模組」區塊。
3. 點「決策」：預期仍列出所有 ADR；已封存的 ADR（例如 ADR-008、ADR-043）狀態顯示 deprecated 或 superseded。
4. 不要做的事：不要接正式的 8787 runtime 或真實 `data/`；這項檢查只看文件入口，不需要任何模型呼叫。
