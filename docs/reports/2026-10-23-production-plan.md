# Sai V4 → 正式版 計畫（M0）

> 任務：V4 原型 → 正式版，M0 盤點與提案。
> 日期：2026-10-23。分支 `claude/2026-10-23-production-plan-m0-7da4b0`，基準 `main` @ `e8267fe`（已用 `git fetch` 確認與 `origin/main` 相同）。
> 原型：`proto/knowledge-first-home` @ `54a8d28`（只讀，沒有 merge）。
> 狀態：**提案，尚未批准。** 本文件不改 SPEC、ADR 或產品程式。
> 一頁批准表：[`2026-10-23-2026-10-23-production-plan-approval.md`](2026-10-23-2026-10-23-production-plan-approval.md)。

狀態用語（不混用）：
- **有**：正式 app 已有，可直接用。
- **部分**：有後端或有畫面，但不完整，或形狀不同。
- **無**：要新做。
- **MOCK**：原型裡只是假的。
- **待批准**：需要 Owner 決定，批准前不實作。

---

## 1. M0 做了什麼（證據）

| 項目 | 結果 |
|---|---|
| 讀 §0 文件 | AGENTS.md、SPEC v0.4（ui、knowledge_growth、read_now、research_run、research_search、research_evidence、test_isolation）、CURRENT_STATE、LOG 最後 5 筆、DECISIONS ADR-052–063、OPEN_QUESTIONS、核心憲章、原型筆記全文。 |
| 原型檔案 | 存在。V4 共 7 個檔、約 3,370 行（`KnowledgeHome4.tsx` 824、`Reading.tsx` 579、`HomeOrbit.tsx` 509、`v4Data.ts` 323、`V4Extras.tsx` 193、`DailySync.tsx` 182、`k4.css` 757）。另引用 V2 的 `MapLayer`、`Inspector`、`scenes.ts`、`mockData.ts`。截圖 01–16、`v4-demo.mp4`、`sai-promo-v3.mp4` 都在。 |
| 跑 V4 | port 5199 上已有同一條指令的 vite（原型 worktree，`vite.js ui --port 5199 --strictPort`），沿用，沒有另開。沒有用 8787，沒有跑 `npm run dev`，沒有呼叫付費模型。 |
| 實際操作 | 首次設定（金鑰 → 外送開關）→ 首頁 → 首頁送出開新對話 → 選字 → 便利貼 → 存檔 → Profile → Knowledge（看到 6 個重點）。Console 沒有錯誤。 |
| 盤點 | 既有 `runtimeApi.ts` 全部函式、`server.py` 全部路由、SaiHome 結構、測試基礎、關鍵字搜尋（excerpt／highlight／daily／profile／frontier）。 |

### 1.1 盤點發現（會影響計畫）

1. **回覆不是串流。** 交接文件寫「`runtimeTurn`（串流）」不正確。`POST /v1/chat` 一次回整段；`runtimeTurn` 是「我送出的訊息到了沒」的對帳查詢。等待時 SaiHome 每 450 ms 輪詢 run events 顯示階段。M1 沿用這個做法，不需要改契約。真串流列為決策 I（可延後）。
2. **沒有 feature flag 機制、沒有 toast、沒有首次設定、沒有整頁錯誤畫面。** 只有 `VITE_SAI_API` 和幾個 localStorage key。
3. **`ui/` 沒有任何測試檔與測試工具。** 只有 `ui/scripts/check-*.mjs` 斷言腳本。Python 有 117 個測試檔。
4. **已有但 UI 沒用的後端：** `/v1/outcomes`、`/v1/runs/{id}/outcome`、`/v1/reviews`（Self Review）、`/v1/proposals`、`/v1/context`（Self／PROJECT 項目，GET/POST/PATCH/DELETE）、`/v1/knowledge/search`、`/v1/growth/candidates`（清單）。M4、M6 可以直接用。
5. **完全沒有後端：** Excerpt／Highlight、錨點、Daily Plan、晚間覆盤、年度活動、Frontier。
6. **Outcome 綁定 run。** `OutcomeRecord` 以 `run_id` 為鍵。覆盤的「學到的事」沒有 run，要進 Experience 需要契約擴充（決策 E）。
7. **Projects 已存在，形式是 Personal Context 的 `PROJECT` 類別**（`sai/runtime/personal_context.py:61`）。Daily Plan 可以從這裡草擬，不必新建 Projects 模型。
8. **ADR-059 Hybrid C（SQLite）只是目標架構，還沒有實作，切換要另外授權。** 新資料先用現行 JSONL 寫法（append-only、狀態變更寫新列、workspace 戳記），欄位設計成之後能搬進 SQLite。
9. **V4 本身和產品原則有幾處衝突（正式版要改）：**
   - 首頁核心下方與輸入框顯示模型名稱（`claude-opus-5-5 · mock`）。違反原則 4。正式版移除；模型只在 View 面板與 Settings。
   - 首次設定把「網頁搜尋」預設為開。SPEC 規定預設 OFF。見決策 C。
   - 使用者可以對 **Sai 自己的回覆**畫重點。被畫的文字是模型推論，不是來源。見決策 A／B 的「引文來源」欄。
   - V4 的 Ctrl+K 用 capture 攔掉正式 app 的 `SearchShortcut`。正式版只能有一個搜尋。
10. **原則 1 與現行自動成長衝突。** SPEC `knowledge_growth` 從每一輪對話自動提出 Candidate（CONVERSATION 輸入）。原則 1 說知識只從使用者標記的地方進來。見決策 B2。

---

## 2. 差距矩陣：V4 畫面 × 既有前後端

欄位：前端（正式 app 有沒有畫面）、後端（有沒有 API／儲存）、接法。

### 2.1 首頁殼與導覽

| V4 畫面／功能 | 前端 | 後端 | 接法 |
|---|---|---|---|
| 首頁環狀零件（Knowledge、Sources、Memory、Experience、Projects、Skills） | 無（MOCK） | 部分 | Knowledge 數量 ← `runtimeUniverse`；Memory ← `/v1/context`；Experience ← `/v1/outcomes`＋Case／Pattern；Projects ← `/v1/context` 的 PROJECT 項目；Skills ← 先顯示空（無後端）。Sources 只列真的有資料的來源。 |
| Sai Core 點擊 → View 面板＋Recent activity 一起收起 | 部分（`SaiCore` 元件有） | 有 | 移植 V4 互動；Core 狀態 ← run events。 |
| View 面板：Core state、Model、Proposals、Parts、Theme | 無 | 部分 | Model ← `runtimeProviders`；Proposals ← `/v1/proposals`。移除除錯控制（轉速、點陣開關）。 |
| Recent activity（每筆動態 = 一筆事件） | 部分（RuntimeCircuit 用事件） | 有 | `runtimeEvents`，轉成白話句子。 |
| 外圈 60 天（每日收錄數；之後加「被喚回」） | 無 | 無 | 由 Excerpt `created_at` 推算（M2 後）。M1 不顯示外圈或顯示空。 |
| Dock（Home、Knowledge、Chat、Video、Profile、Search、Settings） | 部分（SaiHome 左軌：Home、Knowledge、Docs、Settings） | — | 移植 V4 dock；Video 到 M5 前不顯示。 |
| 主題（sai、ocean、neon） | 無 | 無 | 前端 localStorage，個人便利設定。 |
| 連續縮放 Home → Knowledge | 無 | — | 移植；保留原型筆記 §7 的坑的解法。 |
| 動態島（Daily Sync） | 無 | 無 | M4。 |

### 2.2 對話

| V4 畫面／功能 | 前端 | 後端 | 接法 |
|---|---|---|---|
| 對話清單、分組、搜尋 | 部分（SaiHome 有清單，沒有分組與搜尋） | 有 | `runtimeListThreads`；分組在前端依日期算。 |
| 新對話、改名、刪除（確認） | 有 | 有 | `runtimeRenameThread`、`runtimeDeleteThread`；新對話由第一則訊息建立（沿用現行）。 |
| 首頁送出 → 開新對話 | 無 | 有 | `runtimeChat` 不帶 `thread_id`。 |
| 回覆（Markdown、程式碼、引用） | 有 | 有 | 直接重用 `MarkdownMessage`、`CitationMark`、`CodeBlock`。 |
| 等待中的階段 | 有（輪詢） | 有 | 重用 `runtimeRunEvents` 輪詢；不需要串流。 |
| 失敗留在訊息上＋重試 | 部分（有對帳與重送，沒有逐則重試鈕） | 有 | 重用 `classifySendFailure`＋`client_turn_id` 對帳；加逐則「重試」鈕。 |
| 「用了你 n 個重點」一行，可展開 | 部分（WhyPanel 完整版） | 部分 | M1：由 `runtimeRunSummary` 精簡成一行（用了幾筆 Knowledge）。M2：改成真的 Excerpt 數。 |
| 「讀了 n 個網頁」 | 部分（Read-Now 收據、ResearchCard） | 部分 | Read-Now 收據改成一行。自動上網待決策 C。 |
| 附件「＋」與拖放 | 部分（「＋」有，拖放無） | 有 | 重用 `useAttachments`、`AttachmentTray`；加拖放。 |
| Growth receipt（Knowledge evolved） | 有 | 有 | 待決策 B2：若停止對話自動成長，此收據改為只在使用者畫重點時出現。 |
| 刪對話時保留重點、標「來源已刪」 | 無 | 無 | M2，Excerpt 後端的一部分。 |

### 2.3 畫重點與 Knowledge

| V4 畫面／功能 | 前端 | 後端 | 接法 |
|---|---|---|---|
| 選字 → 便利貼（note、intent、歸檔建議） | 無（MOCK） | 無 | M2；新 Excerpt API（決策 A）。 |
| Sai 兩種聲音（grounded 實線、inference 琥珀虛線） | 無（MOCK，regex 規則） | 部分 | grounded ← 既有檢索（`/v1/knowledge/search`＋Excerpt 檢索）；inference ← 新的建議呼叫（決策 B）。沒有夠強的關聯就不顯示。 |
| 落地動畫 | 無 | — | 移植，純前端。 |
| 重點 inspector：回到原處、改歸檔、移除連結、刪除 | 無 | 無 | M2。 |
| Knowledge L0 Universe／L1 Domain | 部分（`/knowledge` 3D Lens） | 有 | `runtimeUniverse`、`runtimeWorldGraph` → V2 `MapLayer` 的資料轉接層。空資料誠實顯示（ADR-058）。 |
| L2 證據鏈（Concept → Claim → Evidence → Source） | 部分 | 部分 | Candidate 與 CLAIM 資料有；轉成 V2 inspector 格式。 |
| L1 Frontier 技能樹 | 無（MOCK） | 無 | 決策 H：延後。正式版先不顯示。 |
| 琥珀點 = 你的重點 | 無 | 無 | M3，讀 Excerpt。 |
| 候選確認／修改／拒絕、Domain 確認／改名 | 有（`/knowledge` 面板） | 有 | V4 拿掉了審核介面。見決策 B。 |

### 2.4 搜尋、設定、錯誤

| V4 畫面／功能 | 前端 | 後端 | 接法 |
|---|---|---|---|
| Ctrl+K（重點、概念、對話） | 部分（`GlobalSearchDialog`：頁面＋Candidate） | 部分 | 擴充既有 `GlobalSearchDialog`，加對話與重點來源；概念改用 `/v1/knowledge/search`。**不做第二個搜尋。** |
| 語言切換 en／zh-TW | 有（`LanguageSwitcher`、i18next，每語系約 1,284 key） | — | 重用。V4 的 `STR` 表與 V2 的 `kh2` 全部搬進 i18next。 |
| Settings：金鑰 | 有（`ProviderControl`） | 有 | 重用 `runtimeSaveProviderKeys`、`runtimeProviders`；簡化外觀。 |
| Settings：外送開關（網搜、字幕） | 有（General 區） | 有 | `runtimeSetSearchPermission`、`runtimeSetReadNowSettings`。網搜開關的語意待決策 C。 |
| Settings：Runtime 開關 | 有（`RuntimeControl`，`/__sai/*`） | 有（只限開發期） | V4 拿掉。決策 F。 |
| 首次設定（金鑰 → 外送） | 無 | 部分 | 新畫面；資料寫入用既有金鑰與設定 API。 |
| 「Sai 無法啟動」整頁 | 無（只有一行錯誤字） | 有（`/v1/status`） | 新畫面；重試呼叫 `runtimeStatus`。 |
| Toast | 無 | — | 移植 V4 的小 toast，不加套件。 |

### 2.5 Daily Sync、Profile、外部來源、成長

| V4 畫面／功能 | 前端 | 後端 | 接法 |
|---|---|---|---|
| 動態島：≤3 件事、勾選、確認 | 無（MOCK） | 無 | M4；計畫從 `PROJECT` 項目與 Excerpt 草擬（決策 E）。 |
| 晚間覆盤日記 | 無（MOCK） | 無 | M4；新 DailyReview 紀錄（決策 E）。 |
| 「學到的事」→ Experience Outcome | 無 | 部分（Outcome 綁 run） | 決策 E。 |
| Profile 年度方格、統計 | 無（MOCK，hash 產生） | 無 | 由真實時間戳推算，不另存打卡表（決策 E）。 |
| 「Sai 從覆盤學到的事」可改可刪 | 無（按鈕無作用） | 部分 | 寫成 Personal Context 的 `INFERRED`＋`CANDIDATE` 項目，沿用 ADR-060／063 的確認、修改、刪除。 |
| 影片＋擴充元件側欄 | 無（MOCK） | 部分（YouTube connector、Read-Now 字幕） | M5；決策 G。 |
| PDF（pdf.js） | 無 | 部分（附件閱讀） | M5。 |
| Outcome → Case → Pattern → Skill 提案 | 無 | 部分（Outcome、Case、Pattern candidate、Self Review、Adjustment Proposal 都有） | M6；Skill 無。 |

---

## 3. 決策提案 A–H（另加 I、J）

每項：問題、選項、建議、對 SPEC 與憲章的影響。**全部待批准。**

### A. 新物件 Excerpt（重點）

- **問題：** SPEC 沒有「使用者畫的重點」這種物件。OQ-022（Mention／SourceAnchor）仍 OPEN。
- **選項：**
  1. Excerpt 是獨立紀錄，不進 KnowledgeBundle。Knowledge 畫面用「投影」把它顯示在概念旁。
  2. 存檔時直接轉成 Claim／Evidence／Hypothesis（依 intent）。
  3. 塞進現有 Candidate 當新 kind。
- **建議：選項 1。**
  - 欄位：`id`、`quote`、`note`、`intent`（insight／disagree／question／apply）、`anchor`、`source_ref`、`quote_origin`、`source_state`（AVAILABLE／SOURCE_DELETED）、`filing`（concept_ref＋狀態）、`links[]`、`inference`、`created_at`、`revision`。`workspace_id` 由伺服器決定（ADR-062）。
  - 錨點：chat = `thread_id`＋`message_id`＋字元區間＋引文雜湊；video = `provider:external_id`＋秒數；web = W3C `TextQuoteSelector`（exact／prefix／suffix）＋去敏 URL；pdf = `source_ref`＋頁碼＋區間。
  - `quote_origin` 記錄被畫的文字是誰的話：USER_TEXT、SAI_REPLY、WEB_PAGE、TRANSCRIPT、DOCUMENT。**SAI_REPLY 的引文是模型推論，永遠不能當 Evidence**（沿用 SPEC：ASSISTANT_INFERENCE 不可成為 Evidence）。
  - intent 對應 Claim／Evidence(CHALLENGES)／Hypothesis／Case 只是顯示用的投影，不寫入 Knowledge 真相模型。
  - 儲存：先用 JSONL（`data/highlights/`，append-only，修改寫新列），欄位對齊之後的 Hybrid C 表。
  - 著作權：只存短引文與錨點，不存整頁。
- **影響：** 憲章 §13（Knowledge 真相模型）架構審查；SPEC 升版 v0.5，新增 `excerpt` 段；新 ADR；部分回答 OQ-022。

### B. 使用者親手畫線＝建立當下即確認

- **問題：** SPEC 與 ADR-060／063：Sai 寫入的都是 CANDIDATE，只有人能 confirm。V4 拿掉審核收件匣。
- **建議：**
  - 使用者建立的 Excerpt（quote＋note＋intent）建立時即 CONFIRMED，`confirmation_means = USER_AUTHORED`。這不違反「模型不能確認自己的提案」，因為作者是人。
  - 歸檔：存檔時使用者選定的概念 = 使用者的決定（CONFIRMED）。Sai 預選的建議若沒被改動就存檔，也算使用者採納。
  - Sai 的連結與推測：維持 CANDIDATE，以琥珀虛線顯示，可就地移除；使用者明確採納才轉成自己的筆記。
  - 確認不會提高權威：CONFIRMED = 人採納了它，不是外部驗證（沿用 CLAIM 的語意）。
- **B2（附帶）— 對話自動成長：** 原則 1 與 SPEC `knowledge_growth` 的 CONVERSATION 輸入衝突。選項：
  1. 關掉對話自動提案；Knowledge 只從 Excerpt 與使用者啟用的來源成長。
  2. 保留自動提案，但不顯示在首頁，只當「假設」被喚回。
  3. 維持現狀。
  - **建議選項 1**，以設定開關實作（預設關），舊 Candidate 原樣保留、唯讀可見。理由：SPEC 自己寫明這功能最可能的失敗是「一直學，學到變雜訊」。
- **影響：** SPEC `knowledge_growth` 加一條人工建立規則；B2 改 CONVERSATION 輸入預設；新 ADR（或併入 A 的 ADR）。憲章 §6「Sai 主動保存」改為「Sai 從你標記的地方保存，並負責整理與連結」（原型筆記 §5，Owner 決定）。

### C. 自動上網

- **問題：** SPEC `research_search`：預設 OFF；每次研究要本人同意；研究只能由本人啟動；Read-Now 不主動提議搜尋。V4：首次同意一次，Sai 自己決定何時上網。
- **選項：**
  1. 常設同意：首次設定同意一次（可撤回、存成收據），之後 Sai 可自己啟動受治理的研究。
  2. 半自動：Sai 判斷需要時，在回覆中提出「要不要查網路？」，一鍵同意這次。
  3. 維持現狀（使用者說「幫我查」才研究）。
- **建議：** 原則上採選項 1，但 **M1、M2 先維持現狀（選項 3）**，選項 1 排在 M3 之後。理由：自動觸發要改兩條 SPEC 硬規則，風險高，又不是首頁與畫重點迴圈的前提。
  - 選項 1 實作時保留：Query Gateway、隱私閘、每次 ≤5 次搜尋、月上限、搜尋結果不保存。
  - 首次設定的網搜開關預設 **OFF**（不同於 V4 原型）。
  - 有上網的回覆標「讀了 n 個網頁」；網路內容不自動進 Knowledge，但使用者可以畫重點收錄（`quote_origin = WEB_PAGE`）。
- **影響：** 改 `research_run.trigger`（目前「No autonomous research」）與 `research_search.consent`（目前每次同意）；需 ADR＋SPEC 升版。與 OQ-025 相關。

### D. 新首頁取代 `/`

- **問題：** 現行 `/` 是 SaiHome；AGENTS.md 禁止第四個平行世界。
- **建議：**
  - 新模組 `ui/src/features/sai-home/`。M1 期間掛在暫時路由 `/next`（不需要新的 flag 機制），驗收後 `/` 改指向它，`/next` 移除。暫時路由是遷移路徑，不是第四個世界。
  - Knowledge 是首頁的縮放層級（`/?view=knowledge` 可深連）。M3 完成後，`/knowledge` 轉址到首頁的 Knowledge 層；3D Lens 是否保留另議。
  - `/docs`、`/map`、`/settings` 不變。首頁零件之後可讀 `/map` 的 scene graph（不寫死在元件裡）。
  - 舊 SaiHome 的 Research 面板、compact／full、Runtime Circuit 不移植；程式在 `/` 切換後移除。
- **影響：** SPEC `ui.routes` 與 AGENTS.md「三個路由」敘述更新；新 ADR。不改後端。

### E. Daily Sync、覆盤、年度活動的資料歸屬

- **建議：**
  - **計畫：** 新 `DailyPlan` 紀錄（日期、≤3 項、每項連到一個 `PROJECT` 項目或 Excerpt、狀態）。Sai 只能從既有 PROJECT 與 Excerpt 草擬；沒有來源就不草擬。使用者確認後才算數。
  - **覆盤：** 新 `DailyReview` 紀錄（完成、延後、卡在哪、學到的事、精力）。
  - **學到的事 → Outcome：** Outcome 目前綁 `run_id`。擴充 Outcome 允許 `origin = DAILY_REVIEW`＋`review_id`（取代 run）。
  - **年度方格：** 不另建打卡表；從 Excerpt、計畫、覆盤的時間戳推算。只另存「休息日」標記。
  - **推論（例：週二常延誤）：** 寫成 Personal Context `INFERRED`＋`CANDIDATE`，附來源（哪幾次覆盤），沿用 ADR-060／063 的確認、修改、刪除。不默默推論。
  - **打卡規則：** 週末與休息日不中斷；斷了不懲罰；不推播。
- **影響：** SPEC 新增 `daily_sync` 段與 Outcome 擴充；ADR；碰到 OQ-008（Self Model 隱私）與 OQ-006（成長指標）。憲章 §10 反目標要檢查：計畫必須連到專案或重點，不能是通用待辦。

### F. 啟動即開

- **建議：** 只適用於未來的打包版。開發期規則不變（TEST-ISOLATION-001／002、`npm run dev` 是 Owner 專用）。正式 UI 不放 Runtime 開關；Sai 起不來時顯示整頁狀態與重試。目前沒有打包版（Companion 已封存），所以本項現在只是原則。
- **影響：** 無 SPEC 變更（現在）。打包時另開 ADR。

### G. 瀏覽器擴充元件（capture surface）

- **建議：** 方向同意，細節延到 M5 開始前另寫 ADR。先定三條底線：
  - 只存短引文（建議上限 500 字元，Owner 可改）＋錨點，不存整頁。
  - 擴充元件只送到本機 runtime（loopback），沿用既有 origin 檢查。
  - 權限只要求目前分頁，不要求「所有網站」常駐。
- **影響：** 新子系統；ADR＋SPEC 升版（M5）。

### H. Frontier（建議，不是知識）

- **建議：** 延後到 M6 之後。正式版 Knowledge 先不顯示 Frontier 環。若要做，獨立 Suggestion 模型，不進 KnowledgeBundle，不用「未解鎖 = 你不會」的語言。
- **影響：** 現在無。

### I. 回覆串流（附加，可延後）

- **問題：** V4 的體驗暗示串流；現行 `/v1/chat` 不串流。
- **建議：** M1 不做；沿用輪詢階段。等實際使用覺得慢再開。串流要新 HTTP 契約（SSE），屬契約變更。
- **影響：** 現在無。

### J. 前端測試工具（附加，需要新套件）

- **問題：** 交接 §7 要求單元測試與 E2E；`ui/` 沒有任何測試工具。
- **建議：** 加 dev 套件 `vitest`（單元：client 介面、錨點邏輯）與 `@playwright/test`（M1、M2 各一條 E2E，跑隔離 runtime）。不加 testing-library，元件測試先不做。
- **影響：** `ui/package.json` 新增兩個 devDependency。無 SPEC 變更。


### N. M6b 成長迴圈（2026-10-24 新增，待批准）

- **問題：** M6a 盤點發現，Outcome → Case → Pattern → Skill 這條路在 UI 上走不通：
  - 沒有列出 Case／Pattern／Procedure 的 API（確認／拒絕的 API 有，但拿不到 id）；
  - 介面上沒有地方記錄回覆的 Outcome，所以 Case 永遠不會產生；
  - 沒有 Skill 物件；
  - 覆盤不能變成 Case（ADR-065 明定禁止）；
  - Self Review 只能手動 POST。
- **建議（五小項，可分開回答）：**
  - **N1 唯讀清單 API：** `GET /v1/memory?kind=CASE|PATTERN|PROCEDURE&status=`（workspace 範圍、唯讀），讓成長頁能接上既有的確認／拒絕。只加讀取，不改語意。
  - **N2 回覆的「有用／沒用」：** 用既有的 `POST /v1/runs/{id}/outcome`。這也是北極星指標「被用在決定上」的訊號（§6）。既有的學習規則照常運作（Outcome → Case 由現行信任門檻決定）。
  - **N3 Skill ＝ 已確認的 Procedure：** 不新建物件。確認的 Pattern → Sai 從相關 Case 提出 Procedure 候選（既有 `POST /v1/memory/procedure`）→ 你確認後在首頁顯示為 Skill。Sai 不會自己確認。
  - **N4 覆盤 → Case：只能由你按鈕觸發。** 在覆盤的「學到的事」旁加「當成一個 Case」；建立 OBSERVED 的 CASE 候選，origin DAILY_REVIEW，獨立性以日期為單位；永不自動。這會修改 ADR-065 第 (2) 點，需要新 ADR。
  - **N5 Self Review：** 成長頁加一個「請 Sai 檢討最近的表現」按鈕（既有 `POST /v1/reviews`），不自動、不排程。
- **影響：** N1 加一條 SPEC 讀取路由；N4 需 ADR 並修改 ADR-065；其餘沿用既有契約。全部不碰程式碼、設定或權限（憲章 §8）。

---

## 4. 模組與介面設計草案

### 4.1 目錄

```
ui/src/features/sai-home/
  SaiHomeNext.tsx        路由入口（M1 掛 /next，驗收後掛 /）
  clients/
    types.ts             各領域型別（下方）
    chat.ts              ChatClient：runtime 實作（包既有 runtimeApi）
    highlights.ts        HighlightsClient：runtime 實作（M2 後端完成後）
    knowledge.ts         KnowledgeClient：runtimeUniverse＋runtimeWorldGraph → 場景
    daily.ts / profile.ts
    mock/                MOCK 實作；只在後端還不存在時用
    ClientsProvider.tsx  依領域選實作；任一領域是 mock 時，角落顯示 MOCK 標示
  shell/                 HomeOrbit、Dock、ViewPanel、RecentActivity、Toast
  chat/                  ChatView、ThreadList、Composer（重用既有元件）
  highlight/             useHighlighting、StickyEditor、ExcerptInspector、Flight
  knowledge/             MapLayer、Inspector、scenes（從 V2 移植）
  daily/ profile/        M4
  onboarding/            FirstRun、StartupScreen
```

- 搜尋不放這裡：擴充既有 `features/search/GlobalSearchDialog.tsx`。
- 設定：重用 `features/settings` 的 `ProviderControl` 與既有 API，只換外觀。
- 字串：新 i18next 命名空間 `saiHome`（en、zh-TW 兩份完整）；V2 的 `kh2` 併入。

### 4.2 重用而不重寫

M1 的對話邏輯從 `SaiHome.tsx` 抽成 hook（例：`useConversation`），新舊畫面共用，直到舊畫面移除。保留：
- `client_turn_id` 對帳與 `classifySendFailure`；
- `conversationOwnership`（切換對話時丟掉晚到的回覆）；
- `AttachmentsProvider`／`useAttachments`（含 vision 同意）；
- `MarkdownMessage`、`CitationMark`、`CodeBlock`、`WhyPanel`（精簡版）。

### 4.3 介面草案（TypeScript）

```ts
// clients/types.ts — 草案，M1/M2 實作時定稿
export type Intent = 'insight' | 'disagree' | 'question' | 'apply';
export type QuoteOrigin = 'USER_TEXT' | 'SAI_REPLY' | 'WEB_PAGE' | 'TRANSCRIPT' | 'DOCUMENT';
export type Lifecycle = 'CANDIDATE' | 'CONFIRMED' | 'REJECTED';

export type Anchor =
  | { kind: 'chat'; threadId: string; messageId: string; start: number; end: number; quoteHash: string }
  | { kind: 'video'; sourceRef: string; tStart: number; tEnd?: number }      // sourceRef = provider:external_id
  | { kind: 'web'; url: string; exact: string; prefix?: string; suffix?: string } // url 已去敏
  | { kind: 'pdf'; sourceRef: string; page: number; start: number; end: number };

export interface Excerpt {
  id: string;
  quote: string;
  note: string;
  intent: Intent;
  anchor: Anchor;
  quoteOrigin: QuoteOrigin;
  sourceState: 'AVAILABLE' | 'SOURCE_DELETED';
  filing: { conceptRef: string | null; status: Lifecycle; origin: 'USER' | 'SAI' };
  links: { excerptId: string; status: Lifecycle }[];      // Sai 的連結，預設 CANDIDATE
  inference?: { text: string; status: Lifecycle };         // Sai 的推測，琥珀虛線
  createdAt: string;
  revision: number;
}

export interface HighlightsClient {
  list(q?: { conceptRef?: string; threadId?: string }): Promise<Excerpt[]>;
  suggest(draft: Pick<Excerpt, 'quote' | 'note' | 'intent' | 'anchor'>):
    Promise<{ filing?: string; grounded: Excerpt[]; inference?: string }>; // 不寫入
  create(draft: Omit<Excerpt, 'id' | 'createdAt' | 'revision' | 'sourceState'>): Promise<Excerpt>;
  update(id: string, patch: Partial<Pick<Excerpt, 'note' | 'intent' | 'filing'>>, expectedRevision: number): Promise<Excerpt>;
  removeLink(id: string, linkId: string): Promise<Excerpt>;
  dismissInference(id: string): Promise<Excerpt>;
  remove(id: string): Promise<void>;
}

export interface ChatClient {          // 全部包既有 runtimeApi，不新增後端
  listThreads(): Promise<ThreadSummary[]>;
  openThread(id: string): Promise<Thread>;
  send(input: { threadId?: string; text: string; attachmentIds: string[]; clientTurnId: string }): Promise<TurnResult>;
  reconcile(clientTurnId: string, threadId?: string): Promise<DeliveryState>;
  rename(id: string, title: string): Promise<void>;
  remove(id: string): Promise<void>;
}

export interface KnowledgeClient {
  scene(): Promise<KnowledgeScene>;   // universe + world graph → L0–L2；空就回空
  search(q: string): Promise<SearchHit[]>; // /v1/knowledge/search
}

export interface DailyClient {         // M4，後端待決策 E
  today(): Promise<DailyPlan | null>;
  draft(): Promise<DailyPlan | null>;  // 沒有 PROJECT/Excerpt 來源 → null
  confirm(plan: DailyPlan): Promise<DailyPlan>;
  toggle(itemId: string, done: boolean): Promise<DailyPlan>;
  saveReview(r: DailyReviewInput): Promise<DailyReview>;
}

export interface ProfileClient {       // M4
  year(): Promise<DayActivity[]>;      // 由時間戳推算
  learned(): Promise<SelfItem[]>;      // /v1/context INFERRED 項目
}
```

### 4.4 後端 HTTP 草案（批准 A／B／E 後才寫進 SPEC）

| 方法與路徑 | 用途 | 里程碑 |
|---|---|---|
| `GET /v1/highlights?concept=&thread=` | 列出 | M2 |
| `POST /v1/highlights/suggest` | 歸檔建議、grounded 舊重點、推測；不寫入 | M2 |
| `POST /v1/highlights` | 建立（CONFIRMED，作者 USER） | M2 |
| `PATCH /v1/highlights/{id}` | 改 note／intent／歸檔；`expected_revision` | M2 |
| `DELETE /v1/highlights/{id}` | 刪除（tombstone） | M2 |
| `DELETE /v1/conversations/{id}` 擴充 | 刪對話時把該對話的重點標 SOURCE_DELETED | M2 |
| `GET/POST /v1/daily/{date}`、`POST /v1/daily/{date}/review` | 計畫與覆盤 | M4 |
| `GET /v1/activity/year` | 年度方格（推算） | M4 |

規則：所有寫入走 origin 檢查與 workspace 戳記（ADR-062）；本機 loopback；測試走 TEST-ISOLATION。

---

## 5. 里程碑與驗收標準

每個里程碑都要：`npx tsc -p tsconfig.app.json --noEmit`、`oxlint`、`vite build` 通過；後端改動跑 `pytest`；用隔離 runtime（`SAI_AUTOSTART=isolated`、暫存 `SAI_ROOT`、非 8787 port）在真實瀏覽器操作並截圖；更新 CURRENT_STATE、devlog、`validate_docs.py`。

### M1 新首頁＋真對話（不需要決策 A、B、C、E）

前置批准：D、J；I 確認延後。

驗收：
1. `/next` 打開是 V4 首頁殼；主畫面沒有 MOCK 文案、開發標籤、模型名稱。
2. 首頁送出 → 建立新對話，真 runtime 回覆（隔離 runtime 用 mock provider，不呼叫付費模型）。
3. 對話：清單、改名、刪除（確認）、附件「＋」與拖放、等待中階段。
4. 讓 runtime 回錯 → 失敗留在該則訊息，按重試成功；停掉 runtime → 整頁「Sai 無法啟動」，重開後重試恢復；短暫錯誤用 toast。
5. 「用了 n 個重點」一行可展開，數字來自 run summary。
6. Ctrl+K 只開一個搜尋，能搜到概念與對話。
7. en／zh-TW 切換，新畫面沒有寫死英文（腳本檢查兩語系 key 一致）。
8. Settings：存金鑰、語言、外送開關（網搜預設 OFF）；首次設定只出現一次。
9. 單元測試：ChatClient、失敗分類；E2E：首頁送出 → 回覆 → 改名 → 刪除。
10. Owner 用一天後同意，`/` 才切換到新首頁。

### M2 畫重點迴圈（需要 A、B）

驗收：
1. 在對話中選字 → 便利貼 → 存檔 → 落地動畫 → 重新整理後重點仍在（真的寫入隔離 runtime）。
2. 下一輪相關提問，回覆附「用了你 1 個重點」，點開能回到原訊息的原字元位置。
3. Sai 的推測以琥珀虛線顯示，並標「不是你的筆記」；無夠強關聯時不顯示。
4. 改歸檔、移除連結、刪除，各自寫入並在重整後保留。
5. 刪對話 → 重點保留，標「來源已刪」。
6. 對 Sai 回覆畫的重點，`quote_origin = SAI_REPLY`，不會變成 Evidence（pytest 證明）。
7. 單元測試：錨點建立與還原（含文字改變後找不到的情況）；E2E：選字 → 存檔 → 喚回。

### M3 Knowledge 宇宙接真資料

驗收：
1. 空 Workspace：首頁縮放進 Knowledge 顯示誠實空狀態（ADR-058），沒有合成資料。
2. 有資料：L0–L2 的數量與 `runtimeUniverse`／`runtimeWorldGraph` 一致。
3. 琥珀點數量 = 真實 Excerpt 數。
4. 1,000 筆重點時縮放仍順（量測 FPS，不夠就改用聚合）。
5. `/knowledge` 依決策 D 轉址。

### M4 Daily Sync＋覆盤＋Profile（需要 E）

驗收：
1. 沒有 PROJECT 與重點時，動態島不草擬任何事，並說明原因。
2. 有資料時，草擬 ≤3 件，每件都連到來源；確認後才算數。
3. 覆盤存檔 → 產生一筆 Outcome（`origin = DAILY_REVIEW`）。
4. 年度方格的每一格都能追到真實紀錄；週末與休息日不中斷連續天數。
5. 「Sai 學到的事」能確認、修改、刪除，並附來源次數。
6. 22:30 自動彈出用假時鐘測試。

### M5 外部來源（需要 G）

驗收：YouTube 字幕側欄畫線回到秒數；網頁畫線用 Text Fragments 回到原段；PDF 用 pdf.js 回到頁碼；只存短引文。

### M6 成長迴圈

驗收：Outcome → Case → Pattern → Skill 提案每一步都要人核准；首頁 Skills、Experience 零件只顯示真實資料。

---

## 6. 上線後會長出什麼（可驗證指標）

| 時間 | 使用者看到 | 怎麼驗證 |
|---|---|---|
| 第 1 天 | 空宇宙（誠實）；第一個重點落地；第一次回覆用上它 | Excerpt 數 ≥1；某回覆的 run summary 含該 Excerpt |
| 第 1 週 | 幾十個重點分到 3–5 個領域；回覆出現「用了你 n 個重點」；Daily Sync 依專案草擬 | 已歸檔 Excerpt 涵蓋的概念數；喚回次數；草擬計畫的來源連結率 = 100% |
| 第 1 個月 | 年度方格有顏色；第一次在你忘記時喚回舊重點；覆盤累積成 Outcome | 「建立 ≥14 天後首次被喚回」的 Excerpt 數；DAILY_REVIEW Outcome 數 |
| 第 3 個月 | 第一批 Pattern 候選；核准後成為 Skill；注意力分布變化 | Pattern Candidate 數；人核准的 Skill 數 |
| 第 1 年 | 首頁被真實資料撐滿；回顧哪些重點改變了決策 | 被用在決定上的重點數（北極星） |

**北極星：被喚回、而且被用在決定上的重點數。**
- 「被喚回」= 該 Excerpt 出現在某次回覆的 run summary。
- 「用在決定上」= 使用者對該回覆標「有用」，或該回覆後記錄了 Outcome。先用前者，簡單可量。
- 只在本機計算，使用者可見。首頁外圈第二色顯示。
- 「存了 60 天從沒被喚回」的重點數，列為要改善的訊號（不是懲罰）。
- 此定義碰到 OQ-006（成長指標），隨決策 E 一起批准。

---

## 7. 風險與待查

1. **V4 單檔過大**（`KnowledgeHome4.tsx` 824 行管所有狀態）。移植時拆成上面的目錄，不整檔搬。
2. **V2 `kh2` 是 import 副作用註冊**。移植時改成正常的 i18n 資源檔。
3. **規模**：幾千筆時首頁點陣與 L2 要 Canvas 或聚合（原型筆記 §8）。M3 驗收第 4 條處理。
4. **錨點漂移**：對話訊息內容不變，chat 錨點穩定；網頁與 PDF 可能找不到原文，要有「找不到原處」狀態。
5. **SEC-HTTP-CONNECTION-CLOSE-001（P1）仍在審查**。新增端點沿用同一個 handler，不影響本計畫，但 M2 後端合併前要確認它的狀態。
6. **Notion 工單**：這項工作目前沒有 Notion 工單，要不要建由 Owner 決定。

---

## FOR CHIEF ARCHITECT REVIEW

請審查以下關卡（M0 只交文件，沒有程式變更）：

1. **G-A Excerpt 物件**：獨立紀錄＋投影，而不是寫入 Knowledge 真相模型，是否足以通過憲章 §13？`quote_origin = SAI_REPLY` 永不成為 Evidence 的規則是否完整？
2. **G-B 人工建立即確認**：`USER_AUTHORED` 確認是否與 ADR-060／063 的「人確認的是主張，不是 id」一致？B2 關閉對話自動成長是否需要遷移既有 Candidate？
3. **G-C 自動上網**：延到 M3 之後的分期是否可接受？常設同意如何與 ADR-054 的「每次同意」相容？
4. **G-D 路由**：`/next` 暫時路由是否違反「不建第四個世界」？
5. **G-E Outcome 擴充**：`origin = DAILY_REVIEW` 取代 `run_id` 是否會破壞 Case／Pattern 的獨立性計算（目前以 `source_run_ids` 去重）？
6. **G-J 測試工具**：新增 vitest＋@playwright/test 是否可接受？
7. **盤點正確性**：「回覆不是串流」、「Outcome 綁 run」、「Hybrid C 未實作」三項事實請獨立確認。

狀態：M0 文件 **已完成**；V4 試跑 **已完成**；所有決策 **待批准**；M1 **未開始**；沒有 commit、沒有 push。
