# Sai 兩頁 Docs 實作驗收報告

日期：2026-10-28（Asia/Taipei）。本報告可完整貼回「數位整理方法比較」原 ChatGPT 聊天。

本次兩頁 Docs 實作與隔離 UI 驗證已完成；全量 pytest 通過，裸跑 Vitest 保留一項既有 runner 收集問題。Owner 視覺接受與 main 合併尚未進行。

## 交付範圍

只實作「來源 → 圖書館」與「記憶」兩頁 Docs，以及兩頁需要的渲染、導航、雙語、測試與狀態紀錄。沒有擴寫其他 Docs，沒有新增底層圖書館或心理推論能力。

工作目錄：`C:\Users\Wade_TPE\Documents\Sai`。

從 `origin/main` fetch，起點 main / origin/main 都是 `ac358d6efda327099be3ee15504ec9e8ef6e4d61`。直接在現有 checkout 建立 `feature/docs-library-memory`；沒有建立 worktree，沒有在 main 提交、合併、部署或推送。

實作 commit：`8598f608844031b5c9960c6b4bfb59949eb2813e` — docs: explain library lifecycle and evidence-grounded memory。另以獨立 report commit 保存本報告；完整 hash 見本聊天輸出報告。

## 原始資料回收與權威核對

- 成功以 read_thread 回收「數位整理方法比較」：`6ae0ddc2-60f0-83e8-9c9f-f4dda260b7a6`，包含七環節與整合流程。
- 成功回收「AI理解個人理論」：`6ae0eca5-867c-83e8-8a43-fffeca464459`，包含方法與個人分析。公開於專案的文件只提煉通用方法、使用虛構示例；沒有將 Owner 的個人分析或原 session 全文編入 Kernel 或資料。
- 已實際檢視原聊天附圖 `image(20261027-232631).png`：深色底、紫色認知軌道、青綠次級關係、中心與節點。
- 已讀 AGENTS.md、SPEC 0.17、CURRENT_STATE、DECISIONS、近期 LOG、working-with-docs、既有 Docs/UI、記憶程式及 v1.5 計畫。
- 相關 Notion 票據亦已讀取：[KNOWLEDGE-LIBRARY-002](https://app.notion.com/p/40556cf4ab0381f2b00afc17445f6904)、[LIBRARY-REORG-001](https://app.notion.com/p/40656cf4ab0381ee9b24fa6f9298f2a7)。狀態只作參考，不當作獨立工程驗證。

## 第一頁：來源 → 圖書館

新增來源手冊分組，放入圖書館；頁面包含七環節的目的、產物、Sai 對照與限制。

- 主線：Capture → Understand → Classify → Connect。
- Govern：置於主線外的跨階段邊界，說明授權、出處、信任。
- Retrieve / Maintain：持續能力，獨立呈現，不是第六與第七個一次性關卡。
- 說明原件／來源、衍生知識、暫存與啟用、人工決策優先、檢索與維護回路。
- 明確標示 Durable Library Jobs、全面證據品質標籤與自主維護不能視為已完成。

流程圖是可選取文字的 React + SVG + CSS，具語意 figure、標題與有序節點；不是 raster 或即時遙測。桌面為中心與環形軌道，手機改為直向閱讀，避免縮小成不可讀的宇宙圖。

## 第二頁：記憶

沿用既有 `memory-learning` ID，擴充為長期、以證據為基礎的個人理解模型。

- 長期互動觀察：來源、日期、情境、原話、行為與結果。
- 個人假說：有情境限制的 if–then、支持證據、反例、替代解釋。
- 明確確認：本人確認哪一句、何時及適用條件；沉默、模型信心與重複引用都不是確認。
- 不確定性：證據缺口、時間效力、解釋／預測／因果支持分開。
- 記憶形成：可信 COMPLETE run + Outcome → CASE OBSERVED；至少兩個獨立相似 run → PATTERN CANDIDATE；PROCEDURE 明確建立；本人確認或拒絕。
- 動態更新：新證據、修正、supersede 與歷史；不將人固定成永久標籤。

保留並說明每日回顧、每日想起、Learned Experience 的既有限制。文件清楚區分 Personal Context 的 DECLARED / INFERRED origin 與 MemoryRecord OBSERVED lifecycle。原聊天的心理研究數字未重新查核，未當作已驗證科學結論刊入文件；未把概念模型畫成已實作的 Personal Understanding Engine。

## 導覽與 SPEC 的決策差異

Docs 採「來源 → 圖書館」，屬閱讀分類。SPEC `knowledge_library.surface` 明定產品圖書館仍在 V4 知識視圖分頁。因此這次沒有搬產品入口、修改路由、儲存或資料模型。

若總指揮希望產品也搬到 Sources，應另訂產品導覽決策與相容路由驗收。本次不修改 SPEC、不升版本、不新增 ADR；沒有核心契約變更。

## 驗證結果

| 檢查 | 結果 |
| --- | --- |
| `python scripts/build_docs_bundle.py` | PASS |
| `python scripts/validate_docs.py` | PASS；既有 4 項 LOG findings 均有有效 supersession |
| `pytest -q` | PASS：3231 passed、1 skipped，957.57 秒 |
| `npx vitest run` | FAIL：11 份既有 Playwright e2e 檔案被 Vitest 誤收集；207 個單元測試通過 |
| `npx vitest run src` | PASS：37 files、207 tests，含本次新增 6 個契約測試 |
| `npx tsc -b` | PASS |
| `npx vite build` | PASS；既有大型 chunk 警告保留 |
| impeccable detector | PASS：空 finding 列表 |
| 隔離 UI smoke | PASS：2 頁 × 2 語言 × 400／800／1440px，共 12 組 |
| `git diff --check` | PASS |

裸跑 Vitest 的錯誤是 `Playwright Test did not expect test()/test.beforeEach()`，來源均為未修改的 e2e 檔案。本次沒有刪測試、改 runner 設定或降低既有覆蓋；使用專案 `npm test` 相同的 src 邊界確認單元測試。沒有在本次另外 checkout main 重跑，故不宣稱獨立完成 main 的基線執行。

UI smoke 在獨立的 `127.0.0.1:5198` 開發 UI 與全新 Edge context 執行。沒有啟動 runtime；只有 `/v1/status` 由瀏覽器攔截回覆明確 MOCK 資料，其他後端及外部請求全數阻擋。因此這是文件 UI 驗證，不是後端整合驗收或真實模型品質驗收。

檢查文章語言、四個語意節點、整頁與流程圖水平溢出、失效 Markdown 連結及 JavaScript 頁面錯誤；全部通過。已目視檢查桌面／手機／平板截圖，修正字型、手機目錄佔位與流程方向後再次驗證；這是本執行者驗證，尚非 Owner 或獨立審查者接受。

## 畫面與證據

本聊天 outputs 資料夾中的 `ui-smoke.json` 保存 12 組結果。`sources-library-*`、`memory-learning-*` 為頁面截圖；`diagram-*` 為完整流程圖截圖。`SHA256SUMS.txt` 可核對全部截圖。證據未加入 Sai Git。

- [圖書館流程圖（zh-TW 桌面）](C:/Users/Wade_TPE/Documents/Codex/2026-10-28/referenced-chatgpt-conversation-this-is-an-2/outputs/diagram-sources-library-zh-TW-1440.png)
- [記憶流程圖（en 手機）](C:/Users/Wade_TPE/Documents/Codex/2026-10-28/referenced-chatgpt-conversation-this-is-an-2/outputs/diagram-memory-learning-en-400.png)
- [圖書館（zh-TW 桌面）](C:/Users/Wade_TPE/Documents/Codex/2026-10-28/referenced-chatgpt-conversation-this-is-an-2/outputs/sources-library-zh-TW-1440.png)
- [記憶（en 手機）](C:/Users/Wade_TPE/Documents/Codex/2026-10-28/referenced-chatgpt-conversation-this-is-an-2/outputs/memory-learning-en-400.png)
- [12 組 UI 驗證 JSON](C:/Users/Wade_TPE/Documents/Codex/2026-10-28/referenced-chatgpt-conversation-this-is-an-2/outputs/ui-smoke.json)
- [pytest 結果](C:/Users/Wade_TPE/Documents/Codex/2026-10-28/referenced-chatgpt-conversation-this-is-an-2/outputs/pytest-result.txt)
- [截圖校驗碼](C:/Users/Wade_TPE/Documents/Codex/2026-10-28/referenced-chatgpt-conversation-this-is-an-2/outputs/SHA256SUMS.txt)

## 如何打開

既有 Docs 為 dev-only，正式 production build 按既有規格不含入口。在 Sai 專案先執行 `python scripts/build_docs_bundle.py`，再用既有開發 UI 開啟：

- `/next?view=docs&doc=%2Fhandbook%2Fsources-library`
- `/next?view=docs&doc=%2Fhandbook%2Fmemory-learning`

使用既有語言切換可讀 zh-TW／en。英文全文與流程圖已翻譯；其他手冊的既有中文標題未擴大翻譯，這兩頁的導覽標籤為雙語。

## 主要檔案

- `docs/handbook/02-how-sai-works/sources-library.md`：新增圖書館說明。
- `docs/handbook/02-how-sai-works/memory-learning.md`：擴充既有記憶頁。
- `docs/handbook/en/{sources-library,memory-learning}.md`：兩頁英文全文。
- `docs/handbook/index.yaml`：來源分組與兩頁雙語標籤。
- `ui/src/features/docs/{SaiFlow.tsx,sai-flow.css,flowModel.ts}`：可存取流程圖、節點模型與響應式樣式。
- `ui/src/features/docs/focusedDocs.ts`：僅兩頁的英文內容與出處映射。
- `ui/src/features/docs/views/HandbookView.tsx`：沿用既有閱讀器，識別受限流程圖 fence；依語言選擇兩頁內容與正確的出處／行號。
- `ui/src/features/docs/flowModel.test.ts`：六個新增測試，包含節點順序、雙語、語意標題、限制說明、來源及 origin／lifecycle 分離。
- `docs/source/CURRENT_STATE.json`、`docs/source/LOG.jsonl`：交付狀態與已知失敗。
- `docs/reports/docs-library-memory-acceptance-2026-10-28.md`：倉庫中的執行報告，證據保存在本聊天 outputs。

## 工作樹與紀錄

開始時只有 `ui/src/generated/docs.bundle.json` 已被修改，內容差異僅 `generated_at`。已保存其原始 bytes；本次不提交這份 generated 檔，結束時還原為工作前內容，讓原未提交變更保持完整。source 交付可由標準 bundle 產生器重建。

CURRENT_STATE 已更新 `last_updated` 與 `systems.docs-handbook.focused_library_memory`。LOG 已追加 `DOCS-LIBRARY-MEMORY-001`，時間 2026-10-28T07:49:38+08:00；因裸跑 Vitest 的既有錯誤，整體紀錄採 PARTIAL，沒有寫成全部檢查通過。LOG 使用既有 scripts/devlog.py 的正規化及 append 函式；因使用者禁止寫 Owner 真實 data，僅把鏡像輸出改導至本次工作暫存目錄，canonical LOG 仍追加原檔。沒有修改 devlog.py。

## 沒做與限制

未接觸 Owner 真實資料、未存取／停止／重啟 8787、未呼叫付費或真實模型、未改 secrets、未合併 main。沒有改 SPEC、DECISIONS、ROADMAP、受保護 dev-docs 目錄或 validate_docs.py。沒有發送 Notion 留言或修改票據。

仍需 Owner／總指揮判斷：兩頁視覺與文字的產品接受度、是否另行遷移產品圖書館導覽，以及是否另開 runner 收集範圍修正。這些不阻止本次 Docs 原始碼交付，但裸跑 Vitest 不可宣稱全部綠燈。

## 原聊天回傳狀態

原聊天回傳狀態另記於本聊天 outputs 的最終報告與 delivery-status.json；這份 Git 報告建立時尚未呼叫 send_message_to_thread，不宣稱送達。

## Owner 回報後修正

Owner 實際開啟時看不到新頁，原因是前次收尾還原了舊 generated bundle。已重新產生並納入後續提交，兩頁 body 均存在、validate_docs 通過。先前「不提交 generated、還原工作前內容」的交付方式已由本修正取代；原始 timestamp-only 檔案仍備份在本聊天 work/bundle-before.json。未重啟 8787。

## Owner 視覺更正

依 Owner 新附的原 session 圖片，已將兩頁環形圖改為直向卡片＋箭頭＋底部並列能力。圖書館明確合併 Understand／Classify／Connect，Govern 仍跨階段。先前報告的環形視覺描述由此更正。此次 Vitest 207 tests、型別與建置通過；完整 pytest 3231 passed／1 skipped 為前次結果，本次純文件／UI 修正未重跑後端全套。新截圖覆寫原 outputs；原聊天回報結果另存 delivery-status.json，不預先聲稱送達。

## 圖書館正文整理與 Owner 澄清

本次只整理圖書館，記憶頁未更動。正文改以整理方法的分工、七環節如何構成整合體驗、自主整理減少管理工作、跨文件證據判讀與持續維護為核心。移除 session 來源、進一步閱讀、工程檔名／分支／票據回報，以及「為什麼在來源底下」段落。

Owner 明確澄清：「來源 → 圖書館」只是當時解釋位置的談話，沒有要寫入 Docs。先前本執行者及原聊天將它解讀為 Docs 導覽決策皆不正確。已移除新增的 Sources 分組，圖書館放回既有如何運作章節的 Knowledge 之後；保留舊 page ID 以免既有網址失效。未改產品導覽或資料模型。

驗證：docs validation、2 files／9 targeted Vitest tests、tsc、vite build、正文／索引斷言與實際 5173 靜態文件資料均通過。此次純文字與手冊索引變更未重跑後端 pytest 全套，也未宣稱做了新一輪視覺驗收。

## 記憶正文整理

比照圖書館整理記憶頁 zh-TW/en，聚焦個人特有規律、情境反應、價值取捨、經歷敘事、判斷維度、證據更新；保留觀察／假說／本人確認的區分、證據鏈示例、主動驗證與動態修正。移除 session 回收、程式欄位與檔名、每日功能精確配額及對照依據。圖書館及流程元件未改。

docs validation、targeted Vitest 2 files／9 tests、tsc、vite build、正文斷言及實際5173文件資料均通過。純文字改寫未重跑後端pytest或新增視覺驗收。

## 記憶結構圖依原 session 還原

前圖合併證據與推論、缺少獨立預測層，未忠實表達原意。已回讀原「AI理解個人理論」原文，還原長期對話與真實回饋 → Evidence Layer → Inference Layer → Prediction Layer → Validation Layer；驗證持續回饋到證據與推論層。移除自行新增的記憶底部雙欄，保留每項人格／價值觀推論需獨立證據鏈的重點。中英文同步，圖書館呈現未改。

6個結構契約測試、tsc、vite build、docs validation與4組中英文手機／桌面隔離UI均通過，已目視比對新圖與Owner參考圖。此次未重跑後端全套pytest。最新ui-smoke.json為此次4組記憶結果，非前輪12組紀錄。

## 記憶圖文分離與對齊

記憶圖排版修正：證據鏈原則與概念模型說明移至雙語 Markdown 正文，圖內只保留輸入／四層卡片、箭頭及回饋路徑。回饋文字改用獨立 div/span 置中，避免正文段落樣式影響。6個契約測試、tsc、vite build、docs validation、4組隔離UI均通過；實測置中誤差小於0.01px，圖內無正文註記。圖書館未改；未重跑後端全套。

## 圖書館標題與底部留白

圖書館章節與圖內標題同步改為「Sai 最終理想的使用體驗流程」，en同步。底部註記覆蓋高優先級正文段落樣式，正常字距、6px上距、0px下margin，圖框底部實測13px。6個測試、tsc、vite build、docs validation及4組中英文桌面／手機量測通過，無溢出。記憶圖未改。

## Main 整合授權與檢查

Owner explicitly requested rebase merge to main. origin/main and local main at ac358d6; git rebase origin/main up to date. Pre-merge validate_docs, 207 frontend tests, tsc and vite build PASS. Prepared on feature branch for fast-forward integration into local main; no push performed by this record. Prior full pytest 3231 passed/1 skipped; not rerun for Git-only integration; known bare Vitest/Playwright collection finding remains.
