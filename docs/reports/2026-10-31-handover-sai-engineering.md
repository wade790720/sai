# 交接：圖書館與成長這條線（SAI 工程開發 → Cursor，2026-10-31）

這份文件給接手的 Cursor。內容是圖書館與成長這條線的程式地圖、四張待做票的切入點、基準怎麼跑，以及這幾天的執行規則。規則以 AGENTS.md 執行者守則為準，這裡只補這條線特有的部分。請和架構師給 Cursor 的提示詞 `docs/reports/2026-10-31-cursor-executor-prompt-library.md` 一起讀。

## 一、程式地圖

### 授權與模型鏈（ADR-087）
- 圖書館的呼叫綁一個服務與它的模型鏈，不綁單一模型（LIB-GRANT-CHAIN-001）。只在額度用完、太頻繁、模型不能用或冷卻中，才換鏈上的下一個模型。永遠不換服務，也不落 mock。
- `sai/models/provider_chain.py`：`answer_route`（:25）找出目前回答的服務；`provider_chain`（:59）取該服務的鏈；`walk`（:84）沿鏈呼叫，帶 `only_providers` 與 `allow_fallback=False`；`library_call`（:118）是整理、Library Jobs 與精華共用的入口。
- `sai/knowledge/library_jobs.py` `grant()`（:123）：授權有呼叫數、token、期限與整個授權的金額上限（AUDIT-005），不是有限正數的預算一律拒絕（`budget_invalid`）。
- **timeout 就停，不換模型。** timeout、5xx、斷線時，請求可能已被服務過，換模型就可能重複付費。這是付費邊界，不為任何功能放寬（架構師 2026-10-31）。

### 成長入口
- 聊天回合：`SaiCore._turn_growth`（`sai/runtime/core.py:1888`）是 inline 與背景 worker 唯一的入口（GROWTH-PROVIDER-BIND-001）。只用回答這一輪的服務與它的鏈。由 mock 代答（`prefer_mock` 關閉）時跳過，記 `skipped_mock_answer`。服務不明（舊 job、舊重播）時跳過，記 `provider_unknown`。`post_turn_provider` 在 `PRIVATE_METADATA`，不送給畫面。
- 啟用來源：`GrowthService.from_activated_source(grant=...)`（`sai/runtime/growth_service.py:296`）已經能接授權，但 `server.py` 的 `_grow_from_activated_bundle`（:3296）沒有傳授權進去。所以啟用的成長仍走一般路由（`routing.py` 的 KNOWLEDGE_EXTRACTION 順序，帶 fallback，最後是 mock）。這就是 LIB-ACTIVATE-GROWTH-GRANT-001 要修的。
- world routing：WORLD-ROUTE-PROVIDER-BIND-001 讓它也綁回答的服務，規則同成長（`SaiCore._turn_world`，core.py:1900，兩者共用 `_unbound_turn`（:1908）判斷要不要跳過）。
- **已知缺口（JOB-RETRY-TIMEOUT-001，P2，交給 Cursor；Depends On LIB-ACTIVATE-GROWTH-GRANT-001）**：背景 job 裡的成長或 world routing 失敗時，job 會在幾秒內重試，最多 3 次（`cognition_job.py` `MAX_ATTEMPTS`）。timeout 會讓那個模型進入冷卻，鏈上只有一個模型時，重試不會付費。鏈上有兩個以上模型時，重試會跳過冷卻中的模型，改呼叫下一個，等於在 timeout 後立刻多付一次。這和 ADR-087「timeout 就停」的精神不一致。建議改成：timeout 之後，這一批等下一輪再試，不在同一個 job 內換模型。

### 領域與整理（LIB-GROWTH-DOMAIN-CAP-001）
- 上限：`MAX_DOMAINS` = 8，計算全部 active domain，一個數字。
- `sai/runtime/domain_formation.py`：`existing_domain_label`（:464）先找既有 domain 再建。合併條件只有兩種：同 concept key，或核心字重疊（較短 label 的核心字全在對方裡，且至少共用 2 個字）。`_tree_full`（:508）；所有會建 domain 的路徑都經過 `_form`（:406）的上限檢查，包括 `evaluate_turn`。
- `sai/runtime/lexical_bridge.py`：通用中心詞清單 `GENERIC_HEAD_WORDS`（:116）與 `core_overlap`。這張清單只能放「單獨出現不足以合併」的詞。
- `sai/knowledge/library_reorg.py` `_nearest_shelf`：超過上限的提議只比 domain 名稱，不比 topic。平手或找不到相近的，就是 `needs_shelf`：不佔位、不給碼、接受時拒絕，提議文字是「需要架位：…」。合併的提議帶 `merged_from`，文字是「併入 X，原名 Y」。
- 原則：拿不準就不合併。

### 語意證據（LIB-IDEAL-004，ADR-088 accepted）
- 每個長文件主張有兩個標記：`quote_label`（字面引文，LIB-IDEAL-003 規則不變）與 `support_label`（ENTAILED／CONTRADICTED／NEUTRAL／UNCHECKED）。兩者都不代表「是真的」。
- `sai/runtime/support.py`（`SUPPORT_VERSION` = support/3）：`local_checks`（:337）只會往下調；`combine`（:415）只有模型說 ENTAILED 才會回 ENTAILED，否則丟例外；`model_check`（:515）只在同意 `support_check` 後，走同意的服務與鏈，只收主張編號與標記。
- 數字比對規則在 `sai/runtime/understand_numbers.py`：比字面 span，不解析數值，讀不懂的數字一律失敗關閉。

## 二、四張待做票

1. **LIB-ACTIVATE-GROWTH-GRANT-001（P1）。**啟用來源的成長拿授權、走鏈。陷阱：現有授權只涵蓋 `library_reorg` 用途，而且綁在已在目錄裡的來源，而啟用時來源還不在目錄裡。所以要動的是**授權的取得流程**：同意畫面要寫清楚用途、來源範圍、服務、鏈與預算。這可能要改 UI。沒有授權就跳過成長並記原因，不落 mock、不走一般路由。timeout 照 ADR-087 停下，下一輪重試同一批。驗收要重跑正式基準，讓成長真的跑起來。
2. **LIB-GROWTH-DOMAIN-CANDIDATES-001（P1，接在上一張後面）**：成長只建「候選」（concept 標題的 domain 訊號），正式的 8 個 domain 只由整理決定。過渡期：對成長先前建出的 domain，整理可以提議合併或改名，騰出位置。陷阱：Owner 確認過的 domain 與 Owner 的架位不能自動動。兩字門檻會把「健康」併「健康醫療」擋成需要架位，這是已接受的代價。驗收用 qwen3.6-plus 那種成長 68/98 的情況，未分類降到個位數。
3. **MODEL-CHAIN-002。**沒有自己鏈的能力（例如 VISUAL_DESIGN）改用同服務的 GENERAL 鏈，鏈用完就回錯，不落 mock（LIB-IDEAL-001 的 Q38 就是落進 mock）。另含：有自己鏈的能力，即使只有一個模型，也不被 GENERAL 蓋掉。陷阱：這是 SPEC `model_chain` 的改寫，要開新 ADR。`routing.py` 有 AUDIT-010 與 PROVIDERS-HEALTH-001 的改動，先讀過再動。
4. **LIB-IDEAL-004-CONTRAST-001（P2）。**中文「X，不是 Y」的主張，模型把正確的 X 判成 CONTRADICTED（樣本 P66、P67）。二選一：本機已辨識出對比子句時，把模型的 CONTRADICTED 降成不確定的 NEUTRAL 並記 `set_by`，或在提示詞補一句對比子句的讀法。不改「只降不升」，不讓任何路徑產生新的 ENTAILED。

FOLLOWUP 票（LIB-IDEAL-003／004、AUDIT-004、LIB-GRANT-CHAIN-001 各一張）都是 P3，每一項都已寫明情境與預期，Notion 上查得到。

## 三、patch 與驗證者的探針
- GROWTH-PROVIDER-BIND-001 當時先拿掉、後來做回來的程式，已經在 main 上，那份 patch 不必再用。
- 驗證者寫的探針放在本 session 的 scratchpad（`C:\Users\Wade_TPE\AppData\Local\Temp\claude\C--Users-Wade-TPE-Documents-Sai\4f87f9d1-60c3-402f-96a7-463ea76f3142\scratchpad\`，例如 `v004e\`、`v004f\`、`vdcap2\`、`vgpb\`）。它們是暫存資料，可能被清掉，需要的回歸測試都已經寫進 repo 的 `tests/`。

## 四、基準怎麼跑
- 圖書館基準：`python scripts/library_benchmark.py --spawn --phases classify`。可用 `--docs`、`--questions` 跑切片，`--rescore` 只重新計分已存的 run JSON。報告在 `docs/reports/2026-10-30-lib-ideal-001-baseline.md`，第六、七節是 GRANT-CHAIN 與 DOMAIN-CAP 的數字。
- 語意證據：`python scripts/eval_support.py`（本機，102 組人工標記樣本），加 `--live --spawn --env-file <.env.local>` 跑真模型。報告在 `docs/reports/2026-10-31-lib-ideal-004-support.md` 第二節。
- 隔離：`--spawn` 會開暫存的 `SAI_ROOT`，設 `SAI_REQUIRE_ISOLATED_ROOT=1`，用自己的埠，清掉所有像祕密的環境變數，只放回需要的金鑰。不碰 8787、5173 與 `data/`。金鑰從 `.env.local` 唯讀讀取，不寫進檔案或 log。
- Qwen：Owner 的 qwen GENERAL 鏈有 14 個模型（`config/models.yaml`），每個模型各有免費額度到 2026-12-14，「Free quota only」開著。qwen3.8-max 與 qwen3.7-max-preview 已經用完。鏈會自己往下走，但啟用的成長目前不走鏈，見第二節第 1 張。

## 五、這幾天學到的執行規則
- **早 commit、多 commit。** 用量撞上限時，沒 commit 的 worktree 整個不見，進度歸零。
- **worktree 要拆時，先拆 `ui\node_modules` junction。** 用 PowerShell 確認 `LinkType -eq 'Junction'` 後，`[System.IO.Directory]::Delete(path,$false)`，確認主 checkout 的 node_modules 數量沒變，再 `git worktree remove`。shell 的 cwd 不能在要刪的資料夾裡。
- **`data/dev/executions.jsonl` 永遠不 commit。** rebase 前先 `git checkout --` 還原它。
- **LOG.jsonl 衝突一律兩邊都留，依 timestamp 排序。CURRENT_STATE 的 note 衝突是 main 的文字加上自己的句子。**
- **停止規則：每張票最多兩輪獨立驗證。** 擋推送的只有結構性問題，以及一般中英文文件常見、能重現的不安全結果，其餘切 FOLLOWUP。
- **timeout 不換模型。** 見第一節。
- **拿不準就不合併、不升級。** 本機檢查只降不升，成長與整理在不確定時留給 Owner。
