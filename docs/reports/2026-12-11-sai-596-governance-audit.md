# SAI-596 治理文件盤點與瘦身提案

日期：2026-12-11。分支 `sai-596-governance-audit`，疊在 SAI-595 之上。這份報告只盤點與提案，沒有刪、搬或改任何治理檔。

判斷原則來自工單。一條規則要有測試、lint 或腳本守著，否則刪掉或改成檢查。可以從 git、程式或測試推導的內容，不再另存一份。

## 量測方式

- 大小一律算 git 追蹤的檔案位元組（`git ls-files` 加檔案大小），不是磁碟區塊。工單摘要的數字（state 812 KB、SPEC 598 KB、ADR 521 KB、reports 57 MB）比這裡大，差在區塊大小與未追蹤檔。
- 量測腳本與完整輸出放在這一輪的證據資料夾 `.audit/sai-594-597/evidence/sai-596/`（本機，不進 git）。`audit.py <段落>` 重跑各段，`spec_sample.py` 列 SPEC 抽樣條文，`spec_verdicts.py` 產生逐條對照，`rules.py` 列規則寫在哪裡、誰守著。
- 「最近 30 天」指 2026-11-11 到 2026-12-11，HEAD 上 266 個 commit。

## 總覽

| 類別 | 檔案數 | 位元組 | 最近 30 天改到它的 commit |
| --- | --- | --- | --- |
| `docs/source/LOG.jsonl` | 1 | 2,124,612 | 223 |
| `docs/source/state/` 與 `CURRENT_STATE.json` | 176 | 437,415 | 202 |
| `docs/source/spec/` 與 `SPEC.yaml` | 80 | 421,549 | 62 |
| `docs/source/decisions/` 與 `DECISIONS.json` | 81 | 340,654 | 23 |
| `docs/source/` 全部 | 346 | 3,443,787 | |
| `docs/reports/` | 684 | 44,978,145 | 52 |
| 對照：`sai/`、`ui/src`、`scripts/`、`tests/` 的程式（只算 `.py`、`.ts`、`.tsx`、`.mjs`、`.css`） | 929 | 9,111,405 | |
| 對照：同四個目錄的全部追蹤檔 | 1,029 | 11,239,029 | |

`docs/source` 是過濾後程式的 38%，是四個目錄全部追蹤檔的 31%（不過濾那一列在 SAI-595 之後重量，`fix1-sizes.txt`）。runtime 只讀其中一個值，`sai/runtime/core.py` 從 SPEC 讀 `system.version`。其餘都只給代理、驗證腳本與開發用文件入口讀。

## LOG.jsonl

**現況。** 883 列，平均每列 2,406 B。最近 30 天 266 個 commit 有 223 個改到它。LOG 因此用 `merge=union`，但 GitHub 的合併不套用 union。

**跟 git log 重複多少。** 計算方式在 `audit.py log`。

- 883 列中有 715 列（81%）的 `task_id` 出現在 HEAD 上某個 commit 訊息裡。435 列是 SAI-n 工單，其中 405 列找得到 commit。
- 依欄位算位元組，真的能從 git 推導的只有 5.4%（100,665 B）。其中 `timestamp`、`task_id`、`agent`、`model`、`spec_version` 佔 3.1%（commit 時間、訊息、作者、當時的 SPEC），真正的檔案清單 42,341 B 佔 2.3%（`git show --stat`）。
- 870 列有 `changes`，其中 718 列的 `files_changed` 是 `changes` 的逐字複本，共 360,231 B，佔 LOG 位元組 19.4%。這部分是重複，但 `git show --stat` 推不出來，因為內容是敘述不是檔名。原因是 `scripts/devlog.py` 第 99 與 109 行在只給一個欄位時拿它填另一個。兩項的計算在 `fix1-log.txt` C 段。
- 敘述欄位（`changes`、`verification`、`objective`、`lessons` 等）跟對應 commit 訊息的逐字重疊只有 6.4%（三字一組比對）。commit 訊息短，LOG 的敘述大多不在 git log 裡。

**跟 Notion 報告重複多少。** 執行者報告的本機副本（`.audit/*/reports/sai-*.md`，143 張工單）就是貼進 Notion 的內容。報告是中文、LOG 是英文，所以比的是跟語言無關的錨點，包括路徑、識別字與兩位數以上的數字。192 列 LOG 有對應報告，LOG 敘述裡的錨點有 60.1% 也出現在報告裡（`log_vs_reports.txt`）。人工看 SAI-569 一列，LOG 的每一句都是報告某一段的英文縮寫。

**其他觀察。** 455 列的 `lessons` 是空的，2026-11-22 之後 138 列有 72 列是空的。122 個 `task_id` 有不只一列。

**建議：凍結。** 現有 2.1 MB 留著當歷史，不再追加。

- 每張票的紀錄改放兩處，commit 訊息的本文寫目標、改了什麼、驗證，Notion 報告寫完整內容。教訓寫進 `followups.md` 或記憶。
- 省下的量。12 月前 11 天加了 112 列，約 270 KB，照這個速度推估每月約 700 KB。凍結後大多數 commit 不再碰同一個檔案，`merge=union` 那一行可以拿掉。
- 受影響的腳本與測試：`scripts/devlog.py`（`add` 刪掉）、`scripts/validate_docs.py` 的 LOG 列檢查（留著檢查凍結的檔案或刪掉）、`scripts/verify_log_corrections.py`、`scripts/ctx.py log`、`scripts/build_docs_bundle.py`（開發用文件入口的「開發紀錄」頁）、`sai/docs_source.py` 的 `load_log`、`log_tail`、`tests/test_devlog_mirror.py`、`tests/test_devlog_spec_version.py`、`tests/test_docs_context_budget.py`、`.gitattributes`、`.github/workflows/candidate-trace.yml` 的路徑排除、AGENTS.md 規則 6。

## state/ 與 CURRENT_STATE.json

**現況。** 111 個 system、40 個 ui 檔、24 個頂層檔。`sai/` 底下除了 `sai/docs_source.py` 沒有任何程式讀 CURRENT_STATE。

**可以從程式、測試或 git 推導的部分。**

- state 字串的位元組有 80% 是點名工單編號的句子（`roadmap-state-keys.txt` E 段），也就是逐張票的歷史，跟 LOG 重複。最大的 `systems/test-isolation.json`（27,521 B）用 `followups_2026_10_13` 到 `followups_2026_12_08` 七個鍵記了 38 張票。
- `ui/` 40 個檔有 29 個用工單或里程碑命名（`uiux_fix_a11y_001.json`、`home_next_m1.json`、`release001_fix001.json` 等），共 35,684 B。這些是工作紀錄，不是現況。
- system 的 `status: verified` 要靠測試成立，卻沒有指到測試。

**已經過時的部分。**

- ROADMAP `exempt_keys` 列了 13 個不是能力的 system（審查紀錄、v0.1 模組），共 12,808 B，加上 `universes.json`（358 B）。SAI-269 刪掉 v0.1 模組後，`universe-router`、`interrupt-manager`、`world-state`、`context-manager`、`learning-engine`、`memory-manager` 已經沒有程式。SAI-269 的 followups 已記下要用 `ctx.py retire` 退役。
- `working.json` 仍列「Universe Router config」、「WorldState schema」、「Interrupt Manager L0–L3」。`partial.json` 仍列「LOL Live Client」與「UI not bound to live Sai WorldState」。
- `next_priorities.json` 22 條，BRIEF 顯示的前 5 條是 2026-11-07 到 11-22 的 SAI-368、426、500、424 與 RETRIEVAL-HYBRID-001。
- `phase.json` 還寫「Sai v0.1, LIVING UNIVERSE v0.1」，BRIEF 第一段照抄。

**建議。**

| 項目 | 建議 | 節省 | 影響 |
| --- | --- | --- | --- |
| 13 個 exempt system 與 `universes.json` | 刪除（`ctx.py retire`） | 13,166 B | `ROADMAP.yaml` 的 `exempt_keys`、`tests/test_dev_docs_portal_roadmap.py::test_legacy_v01_core_is_exempt_not_a_node` |
| `working`、`partial`、`not_implemented`、`mock`、`broken`、`next_priorities`、`phase` | 刪除，進度只看 ROADMAP 的 `items` | 34,833 B | `sai/docs_source.py`（BRIEF 的 Phase 與 Next priorities）、`scripts/validate_docs.py` 第 365 行要求 `phase`、`ui/src/features/docs/views/StateView.tsx`、`OverviewView.tsx`、`types.ts` |
| `ui/` 29 個工作紀錄檔 | 刪除，歷史在 git | 35,684 B | 無。ROADMAP 沒有任何節點的 `state_key` 或 `exempt_keys` 以 `ui.` 開頭（`fix1-roadmap-ui-keys.txt`） |
| 每個 system 的逐票歷史 | 改成固定形狀 `{status, note（300 字內）, tests}`，歷史留在 git | 估約 250 KB（80% 的字串位元組點名工單） | `scripts/validate_docs.py` 加形狀檢查與 `tests` 檔案存在檢查，`scripts/split_docs_source.py` |

## spec/

**現況。** 79 份 spec 檔加 `SPEC.yaml` 索引（4,525 B），共 421,549 B。

**抽樣方式。** 依檔名排序，每 7 份取 1 份（79 份除以 10 取整），取前 10 份（`fix1-spec-step.txt`）。條文是 YAML 的葉節點，簿記鍵（`status`、`source_task`、`decision` 等）不算，一串短字串或一組短值算一條。每條分成規則（測試可以檢查）或描述（定義、未來、不做、模組路徑），再對每條規則人工找測試名稱。逐條對照在 `spec-sample-mapping.md`。

| SPEC | 條文 | 規則 | 有 | 部分 | 無 | 過時 |
| --- | --- | --- | --- | --- | --- | --- |
| about_you | 9 | 8 | 7 | 1 | 0 | 0 |
| claims | 19 | 15 | 13 | 2 | 0 | 0 |
| dev_docs_portal | 19 | 17 | 12 | 1 | 2 | 2 |
| growth_delta | 3 | 2 | 2 | 0 | 0 | 0 |
| kernel_workspace_boundary | 84 | 22 | 9 | 6 | 7 | 0 |
| localization | 5 | 3 | 3 | 0 | 0 | 0 |
| permission_hard_rules | 1 | 1 | 1 | 0 | 0 | 0 |
| provider_model_catalog | 5 | 5 | 3 | 1 | 1 | 0 |
| research_search | 9 | 8 | 8 | 0 | 0 | 0 |
| source_collection | 7 | 4 | 2 | 0 | 2 | 0 |
| 合計 | 161 | 85 | 60 | 11 | 12 | 2 |

**結果。** 85 條規則有 60 條有測試（71%），加上部分有測試是 71 條（84%）。161 條裡有 76 條（47%）不是規則，大多在 `kernel_workspace_boundary`（84 條裡 62 條是概念、未來與舉例）。兩條在 SAI-595 之後過時：`dev_docs_portal.roadmap_v2.node_fields` 還要求 `serves`，`dev_docs_portal.map` 還寫「每層一條帶」，測試已經改守 scenario。SAI-595 已改掉 `node_fields` 裡的 `serves`，剩下 `map` 那一條。

**建議。**

- 改成檢查。每份 SPEC 加 `tests:` 欄位列測試檔，`validate_docs.py` 檢查檔案存在。新條文沒有測試就寫進 `not_done`。影響 `scripts/validate_docs.py`、`scripts/ctx.py`、`scripts/split_docs_source.py`、`tests/test_docs_context_budget.py`。
- 刪除描述。`kernel_workspace_boundary`（12,482 B）的概念、未來匯出型別與舉例（62 條）由核心層 `docs/handbook/core-charter.md` 說明，SPEC 只留 `hard_rule`、scope 合約與 ingestion 規則。這是 Owner 的硬規則，要 Owner 決定。
- 修正兩條過時條文，交給架構者（SPEC 是保護路徑）。

## decisions/

**現況。** 79 份生效，320,962 B，加上 `DECISIONS.json` 19,692 B。50 份已在 `RETIRED.json`。

**可以進 RETIRED.json 的。**

- ADR-057。內文第一句寫自己是 SAI-320 之前的歷史，`CandidateKind.CLAIM` 已刪。剩下的四條規則併進 ADR-124 後退役，省 1,654 B。
- ADR-006。只剩一句「observe／analyze／suggest／record」的保守自主原則，Interrupt Manager 已在 2026-11-06 拿掉，SAI-269 刪掉 v0.1 模組。這句原則要不要留，由 Owner 決定。
- 其餘 26 份被後來的 ADR 列在 `replaces` 裡的，全部只被取代其中幾點（例如「ADR-012 point 1 and point 3」），不能整份退役。ADR-028 的 `promote_bundle` 仍在 `sai/knowledge/workspace_store.py`，不是退役候選。

**可以按主題合併的。** 7 組共 33 份、148,218 B（`decisions-groups.txt`）。

| 主題 | ADR |
| --- | --- |
| 模型鏈與供應商 | 048、097、102、104、122、130、131 |
| 主張與證據 | 012、056、057、084、088、112、121、124 |
| 檔案庫檢索 | 028、108、110 |
| 同意與授權 | 085、089、129 |
| 資料存放 | 103、116、118、126 |
| 介面殼層 | 067、080、109、127 |
| 文件治理 | 079、093、094、100 |

合併成一組一份「現行決定」，`amended` 與 `replaces` 的歷史留在 git。全部 ADR 中 `amended` 佔 11%、`context` 佔 12%、`consequences` 佔 19%，合併後估計可省 3 到 4 成，約 50 KB。這個數字是推估，要等第一組合併完才量得到。

**其他觀察。** 11 份 ADR 的文字含 v0.1 的名稱（`sai.core`、WorldState、Interrupt Manager、Universe、v0.1），清單是 ADR-006、012、031、039、040、050、062、079、080、118、125。其中幾份的 universe 指個人宇宙，要逐份確認。41 份從沒有在程式或測試裡被提到。新 ADR 撞號已發生過，SAI-582 與 586 都用了 ADR-130。

影響：`scripts/ctx.py adr` 與 `retire`、`scripts/validate_docs.py` 的 ADR 編號檢查、`sai/docs_source.py` 的 `load_decisions` 與 `_check_retired`、`ui/src/features/docs/views/DecisionsView.tsx`、`atlasData.ts`、`atlasGuards.ts`、`tests/test_docs_context_budget.py`，以及程式註解裡的 ADR 編號。

## docs/reports/

**現況。** 684 個檔、44,978,145 B，git pack 383 MiB。

| 類型 | 檔案 | 位元組 | 佔比 |
| --- | --- | --- | --- |
| `.png`、`.jpg`、`.jpeg` 截圖 | 242 | 26,272,471 | 58.4% |
| `.json`（多為 benchmark 的 `score.json`） | 162 | 15,379,891 | 34.2% |
| `.md` 報告 | 181 | 1,836,806 | 4.1% |
| 其他 | 99 | 1,488,977 | 3.3% |

超過 500 KB 的檔有 5 個，共 3.2 MB。2026-11 新增、至今還在的有 35.5 MB，12 月到目前是 0.3 MB。

`docs/reports/README.md` 規定只留被 SPEC、state、ADR、handbook 或程式引用的報告，但沒有檢查守著。133 個頂層項目中，68 個（22.3 MB）有被引用，29 個（12.7 MB）只被 LOG 引用，35 個（10.0 MB）沒有任何檔案引用（`reports_refs.txt`）。

**建議。**

- 搬出 git，只對之後新增的檔。截圖與 benchmark 的 JSON 改放 CI artifact 或 GitHub release 附件，報告的 `.md` 留在 git 並附連結。不重寫 git 歷史，所以 pack 不會變小，但之後的截圖與分數檔不再進 pack。11 月那一批就有 35.5 MB。
- README 的規則改成檢查。加一個測試，`docs/reports` 每個頂層項目都要被 `docs/reports` 以外的檔案引用。凍結 LOG 之後，只被 LOG 引用的 29 個也會變成沒被引用。
- 從工作樹刪除沒被引用的 35 個（10.0 MB）和只被 LOG 引用的 29 個（12.7 MB），內容留在 git 歷史。要 Owner 決定。
- 影響：`scripts/library_benchmark.py`、`scripts/v1_5_acceptance_prep.py`、`scripts/eval_cross_region_links.py`、`scripts/eval_claims_links_retrieval.py` 的輸出路徑，`tests/fixtures/library_benchmark/README.md`，verify skill 的截圖位置。

## 重複的規則

來源有 AGENTS.md（8,938 B）、CLAUDE.md（1,616 B）、BRIEF.md、`.cursor/rules`、`docs/handbook/reference/developer/` 兩頁，以及 Owner 的 Claude 記憶（51 個檔、122,824 B，不在 repo 裡）。逐條結果在 `rules.txt`。

| 規則 | 寫在 | 誰守著 |
| --- | --- | --- |
| 只停自己啟動的 PID | CLAUDE.md、3 個記憶檔 | `scripts/agent_guard.py` |
| git push 單獨執行 | CLAUDE.md、2 個記憶檔 | `scripts/agent_guard.py` |
| 移除 worktree 前先拆 junction | CLAUDE.md、8 個記憶檔 | `scripts/agent_guard.py` |
| 寫作規則 | AGENTS.md、CLAUDE.md、2 個記憶檔 | `scripts/prose_check.py`（hook 與 CI） |
| UI 只用共用元件 | AGENTS.md、CLAUDE.md | `nativeControls.lint.test.ts` |
| 測試不呼叫模型、不寫真的 `data/` | AGENTS.md、agent-reference.md、各 3 與 5 個記憶檔 | `tests/conftest.py` 沙箱 |
| 不停 8787 上的 runtime | AGENTS.md、CLAUDE.md、agent-reference.md、6 個記憶檔 | 只擋依名稱 kill，8787 本身沒有檢查 |
| rebase，不用 `git merge` | AGENTS.md、2 個記憶檔 | 沒有 |
| 不用 `git stash` | 2 個記憶檔與每份執行簡報 | 沒有 |
| 一張票一個 commit | AGENTS.md、5 個記憶檔 | 沒有 |
| Notion 狀態流程 | AGENTS.md、5 個記憶檔 | 沒有 |
| 保護路徑 | AGENTS.md、1 個記憶檔 | 沒有 |
| Replace means delete | AGENTS.md | 沒有 |

**互相矛盾的地方。**

- AGENTS.md 規則 2 要執行者等分支 CI 綠了自己推上 main。記憶 `tested-work-straight-to-main`（Owner 2026-12-08）說不開 PR、直接推 main。這一輪的 Owner 決定又說執行者不推，由協調者成批上 main。
- AGENTS.md 規則 5 要跑 `pytest -q -m quick` 與 `npm run build`。2026-12-10 起的執行簡報說不跑 `-m quick`，worktree 裡絕不跑 `npm run build`（會寫進主 checkout 的 `node_modules`）。
- AGENTS.md 規則 6 的 Notion 流程寫「Branch pushed: Review」，沒有 PR 之後這一步的時機不明。

**建議。**

- CLAUDE.md 的「Enforced rules」表是唯一一張「規則、出過的事、誰守著」的清單，AGENTS.md 引用它，不再各寫一次。
- 已經有檢查守著的規則，記憶裡的重複說明刪掉，包括 `no-broad-process-kill`、`push-only-after-green`、`worktree-junction-removal`、`push-branch-ref-not-head`。
- 改成檢查。`agent_guard.py` 加擋 `git stash` 與 `git merge main`，加擋對 8787 埠程序的 stop。保護路徑可在 CI 比對改動路徑與 commit 訊息裡的工單，要 Owner 決定值不值得。
- AGENTS.md 規則 2、5、6 改成現在的流程。AGENTS.md 不是核心文件，但改它是架構者的事。
- 省下的量。上面四個記憶檔 5,657 B、72 行，加上 `MEMORY.md` 裡它們的 4 行索引 704 B。AGENTS.md 重寫 Enforced rules 表的兩行（規則 7 的寫作規則、UI 只用共用元件）261 B，改成一行指向表格。合計約 6.6 KB、78 行（`fix1-rules-saving.txt`）。量不大，價值在同一條規則只剩一處要改。
- 影響：`scripts/agent_guard.py` 與 `tests/test_agent_guard.py`（加擋三種指令）、AGENTS.md、CLAUDE.md 的 Enforced rules 表（加三列）、`docs/handbook/reference/developer/agent-reference.md`、上面四個記憶檔與 `MEMORY.md`。

## 進度是否另存一份

SAI-595 之後 ROADMAP 的 `items` 是唯一的進度清單，Atlas 由 `sync_progress.py` 產生。下面幾處還另存了一份。

- CURRENT_STATE 的 `working`、`partial`、`not_implemented`、`mock`、`broken`、`next_priorities`、`phase`（34,833 B）。內容停在 11 月，有幾條指向已刪的 v0.1 模組。建議見 state 一節。
- BRIEF 的「Phase」與「Next priorities」由上面兩個鍵產生，鍵刪掉後改從 ROADMAP 的 in_progress 節點產生。
- CURRENT_STATE 每個 system 的 `status` 跟 ROADMAP 節點的 `status` 是兩份。`validate_docs` 規則 2 只擋「節點寫 shipped、state 寫 partial」這一個方向。建議 system 的 status 退役，由節點 status 加測試檔表示。
- 執行報告（例如 `2026-12-11-run-sai-556-591.md`）的「Atlas」一節是這一輪改了什麼的敘述，屬於歷史，不是第二份進度表。handbook 沒有進度表（`git grep` 進度相關字詞）。

## 需要 Owner 決定

| 項目 | 建議 |
| --- | --- |
| LOG.jsonl 凍結，不再追加 | 凍結，每張票的紀錄改由 commit 本文與 Notion 報告承擔 |
| CURRENT_STATE 的進度清單（working 等七個鍵） | 刪除，進度只看 ROADMAP |
| state 每個 system 的逐票歷史 | 改成 status、300 字內的 note、測試檔三欄 |
| state/ui 的 29 個工作紀錄檔與 13 個 exempt system | 用 `ctx.py retire` 刪除 |
| SPEC 每份加 `tests:` 並由 validate_docs 檢查 | 做 |
| `kernel_workspace_boundary` 只留硬規則與 scope 合約 | 做，概念說明交給核心層 |
| ADR-057 退役、併進 ADR-124 | 做 |
| ADR-006 的保守自主原則 | 移一句到核心層後退役 |
| ADR 按七個主題合併 | 先合併「模型鏈與供應商」一組，量實際節省後再決定其他組 |
| 新的截圖與 benchmark JSON 不進 git | 改放 CI artifact 或 release 附件 |
| 工作樹裡沒被引用的報告（22.7 MB，含只被 LOG 引用的） | 刪除，內容留在 git 歷史 |
| docs/reports 引用規則改成測試 | 做 |
| 規則只寫在 CLAUDE.md 的 Enforced rules 表 | 做，記憶裡已有檢查的規則刪掉 |
| agent_guard 加擋 `git stash`、`git merge main`、停 8787 | 做 |
| AGENTS.md 規則 2、5、6 跟現行流程對齊 | 做，由架構者改 |
