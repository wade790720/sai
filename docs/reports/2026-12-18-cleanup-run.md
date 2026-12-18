# 2026-12-18 全專案清理：註解、中文文案、英文文案

分支 `chore/cleanup-2026-12-18`，從 main 3f20b11d 切出。三輪依序進行：清註解（/pstack:no-comments）、中文文案（zh-tw-writing）、英文文案（/pstack:unslop）。範圍是全專案，包含歷史報告。不動的檔案：`tests/fixtures/`、由腳本產生的檔案、`LOG.jsonl` 與 `executions.jsonl`、由 ROADMAP 產生的 Atlas、模型輸出的原文（例如 `drafts/` 資料夾）。

共改 754 個檔案：程式 482 個（只動註解與 docstring）、Markdown 262 份、翻譯 JSON 10 個。

## 驗證

- **程式碼不變。** 482 個程式檔逐一比對去掉註解後的 token，和 HEAD 相同。`headingIds.ts`、`noteMarkdown.ts` 被 tokenizer 誤報（正規表示式裡有反引號），改用 TypeScript printer 比對後相同。
- **標題不變。** Markdown 沒有任何標題行被改，頁內錨點不受影響。
- **檢查。** `prose_check.py` 對所有改過的檔案通過；`validate_docs.py` 通過；UI 的 vitest（113 檔、1151 個測試）、oxlint、tsc、vite build 通過。完整 pytest 是 6564 passed、18 skipped、11 xfailed，有 2 個失敗：程式碼規則和 slop 的 ratchet 測試。兩者都是因為問題變少（5 個大檔案行數減少、`build_docs_bundle.py` 少一個 ruff I001），依測試提示更新 `tests/big_file_lines.json` 與 `tests/code_rules_baseline.json` 後重跑通過（56 個）。

## 第一輪：清註解

54 批，482 個檔案，刪 2733 行、加 361 行。只刪註解與 docstring。被 `__doc__` 讀取的模組 docstring 保留。

我改回或補上的：

- `tests/test_sai_428_growth_thinking_off.py` 的 `Spy` 補回 MOCK 標記（AGENTS.md 規定 mock 要標 MOCK）。
- `tests/test_timing.py` 的 docstring 原本指向 `tests/timing.py` 裡已刪掉的 LINEAR_8X 說明，改成自己寫清楚門檻。
- 刪 docstring 後留下的 24 個空行，用 `ruff format --range` 排好，讓 `test_changed_lines_are_formatted` 通過。

### 審查時發現的問題（未修，供開票）

依嚴重度排列。完整清單在各批的工作報告裡，這裡列需要處理的。

**疑似 bug。**

- `PersonalWorldRouter.route`（`sai/runtime/world_router.py`）的 store 寫入在 try 之外，違反 WORLD-001A；原 docstring 說「Never raises」並不成立。
- `domain_candidate`、`domain_signal`、`domain_placement`、`personal_context` 四個 store 在沒給 `persist_dir` 時會落到真正的 `data/world`，測試可能寫到 Owner 的資料。
- `POST /v1/attachments` 沒有冪等鍵，重送會重複建立。
- `verify/cleanup.mjs` 依記錄的 PID 結束程序，但沒確認那個 PID 還是自己啟動的程序。
- `retrieval_server.damaged` 把讀不到的檔案當成正常。
- `DomainPlacementStore`、`DomainSignalStore`、`ExcerptStore.get` 沒檢查 workspace。
- `ConnectorCache.previous` 會丟出 ValueError。
- `record_growth` 沒經過 `is_empty` 檢查。
- `backup.require_runtime_stopped` 只檢查連接埠。
- `archive_export._create` 在 POSIX 上有競態；vector index 也有一處競態。
- `GrowthService.run` 的 `provider` 預設為 None，所以沒有綁定 provider 的成長分支仍會被執行。
- `CognitionJobStatus` 少了 ENQUEUE_FAILED。
- `SaiWorkspace.since` 拿瀏覽器的時鐘和 runtime 的時鐘比較。
- `ProviderControl` 在 render 期間呼叫 setState；`useLoginPoll` 用自己的計時器在 5 分鐘後停止；`saveApprovals` 有空的 catch。

**測試沒有在驗證任何事。**

- `test_world_001e1`（`knowledge_file` 永遠是 None）、`test_ui_i18n`（測的是 Python 的副本）、`understand_numbers.grouped`（assert 不可能失敗）、`_pid_alive`（把 ACCESS_DENIED 當成程序已結束）、`test_witness_keys_in_essence_and_chat_catalog`（沒有 assert）。
- `test_concept_key` 的名稱和 assert 的內容相反。
- `test_c2_no_external_research_capability_is_stated` 可能已過時：ADR-054 與 ADR-123 已加入網路搜尋。

**後端數值手抄到前端。** `essenceCallCeiling` 的 8／3／30、`UNIVERSE_LIMIT`、modelKeys 的 KEY_IDS、CODE_TTL_S 300、路由的 FIRST="groq"。後端一改，前端不會跟著變。

**沒用到或重複的程式。** `.docs-arch*` 的 26 行 CSS 沒有任何元素使用；`entity_is_active` 和 `PortraitService.wait` 只有測試在用；標題 id 的產生邏輯複製了 3 份；`letter.basisHTML` 回傳原始 HTML，靠手動跳脫。

## 第二輪：中文文案

16 批，約 115 份 Markdown 與 7 個 zh-TW 翻譯檔。依序參照 `sai/runtime/zh_tw_style.py`、`docs/handbook/glossary.md`、zh-tw-writing 規範。大部分改動是把串接子句的「；」改成「，」或「。」、拿掉中文字之間多的半形空格、把「—」改成冒號或逗號。

翻譯檔：讀取中提示的「⋯」統一成 UI 其他地方用的「…」（19 處）、「快捷鍵」改「快速鍵」、「已回滾」改「已復原」。`LibraryScreens.test.tsx` 有一行跟著改。

我改回原文的兩處（改寫動到了 Owner 的話或原意）：

- `2026-11-01-v1-5-acceptance-prep.md`：「（Owner 確認）」後面原本的破折號保留，沒改成冒號。
- `2026-11-12-sai-403-cross-region-links-rerun.md`：「Owner 的決定：實驗達標，接著做正式功能」保留原樣。

**粗體後面不加空格。** `**…。**中文` 在 GitHub 的 CommonMark 下粗體可能不會結束，但 UI 的三個 Markdown 元件都載入了 `remark-cjk-friendly`，在 app 裡顯示正常，而且 repo 原本就大量使用這種寫法，所以不補空格。

### 請 Owner 確認的用詞

- 「我自己寫的」改為「由執行者自行撰寫」。
- 「底層邏輯」改為「共通原理」；`usage-scenarios.md` 有一處因為對應 S03 的標題而保留。
- 「回滾」改為「復原」。
- 「我的環境」改為「驗測環境」。
- 「領域候選」改為「區域候選」。
- 「錯的連結會被走路放大」改寫了。
- 「閉環」改為「迴圈」（已確認不是 Atlas 的階段名稱）。

## 第三輪：英文文案

21 批，344 份含英文的文件與 11 個英文翻譯檔。依 `.claude/skills/unslop/SKILL.md`：刪副詞與贅字、被動改主動、把箭頭和沒有動詞的片段寫成句子、粗體標籤改以句號結尾。2026-10 的舊執行報告裡，很多數字和字黏在一起（例如 `exit0`、`all21checks`），已補回空格，數字與 SHA 都沒變。

- `AGENTS.md` 只改一行：箭頭串成的流程改成句子，步驟順序不變，閱讀預算仍在 2500 token 內。
- 英文翻譯檔只改 4 個字串，沒有測試需要跟著改。
- 第二輪改過 `docs/reports/sai-500/prompt-arms.md` 的一行，但它由 `prompt_arms.py` 產生，已還原。

### 跳過的產生檔

`docs/source/BRIEF.md`（`scripts/ctx.py brief --write`）、`2026-12-09-sai-540-must-kill-check.md`（`check_list.py`）、`sai-500/prompt-arms.md` 與 `sai384-floors.md`（同資料夾的腳本）、`chat-retrieval-eval/` 的報告（`scripts/library_retrieval_eval.py`）、兩份 vercel skill 的 `AGENTS.md`（由 vercel 的建置工具編出，腳本不在本 repo）。若要改這些檔的文字，要改產生它們的腳本。

### 可能有誤、照原文保留的地方

- `.claude/skills/explain-interface/from-an-image.md` 第 28 行「tiered inferred」可能是「tagged inferred」。
- `.claude/skills/verify/SKILL.md` 第 71 行寫「all thirteen journeys」，但第 67 行列了 20 個。
- `ui/README.md` 開頭仍說 UI 是「Demo / mock data」。
- `ui/UI_IMPLEMENTATION.md` 引用的 `ui/src/features/cognitive-map/` 和 `ui/src/lib/api.ts` 已不存在，整份可能可以刪。
- `saiWorkspace.map.lead` 的英文開頭「Direction is what it is;」讀起來少了字。
- vercel 規則檔：`setState` 規則說 functional update 能減少記憶體洩漏，存疑；`useTransition` 範例沒擋舊請求晚回；`state-decouple-implementation` 的範例用了沒定義的 `sync`；`js-hoist-regexp` 的範例定義了 `EMAIL_REGEX` 卻沒用；SVG 動畫沒有硬體加速的說法可能過時。

## 給 Owner 的注意事項

- **vercel 規則檔與上游不一致。** 三輪都改了 `.claude/skills/vercel-*` 的規則原始檔，但編譯出的 `AGENTS.md` 沒重建，兩邊有幾句措辭不同；下次從上游同步時這些改動會被蓋掉。若想讓第三方 skill 保持和上游一致，可以整個資料夾還原。
- **`library.ts` 衝突。** main 的工作目錄裡有一處尚未 commit 的 `ui/src/lib/runtimeApi/library.ts` 改動（路徑字串只組一次），這個分支也改了同檔的註解。兩邊合併時要看一下。
