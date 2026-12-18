# RUST-TRUSTED-KERNEL-SPIKE-001 — Sai 安全建構架構研究報告

- 日期：2026-10-21
- 角色：Fable（獨立首席軟體架構師與安全稽核）
- Notion 票：https://app.notion.com/p/40056cf4ab0381afbdfcf854914eb145
- 基線：`main` = `origin/main` = `8d4602a`（乾淨）。整合分支 `claude/core-integrity-integration` 於盤點時為 `61c71c5`（票上記載的驗證碼為 `5e501af`，HEAD `9685557`，本報告標為**移動目標**）。Companion 殼最新為 `claude/companion-island` `cea55c9`。
- 性質：唯讀研究。未改倉庫、worktree、Living Docs、D1/W1 票或任何使用者資料。概念驗證（PoC）隔離在 scratchpad，只用 std 與合成資料，未下載任何 crate，未碰 `:8787`。
- 證據分類（每個重要主張都標一種）：**[程式碼證明]** 以檔案行號可查；**[隔離測試證明]** 以本報告的 PoC 或量測腳本跑出；**[語言保證]** 來自 Rust 或 Python 的語言規範；**[未驗證假設]** 推論，尚未以程式驗證。
- 工作底稿（同目錄 `rustspike/`）：`A_trust_boundaries.md`（信任邊界盤點）、`B_typing_and_tests.md`（型別與測試量測，含 mypy 原始輸出與 JSON）、`C_tauri_inventory.md`（Tauri 殼盤點）、`F_poc_results.md`（PoC 結果）、`poc/`（Rust 專案，247 行）。

---

## A. 執行摘要

**結論：現在不要做 Rust 遷移。選項為「不遷移，改做強化 Python（架構 A）」，並訂出未來重新評估的客觀觸發條件。**

理由，各附證據：

1. **Sai 今天沒有可以讓 Rust 守住的邊界。**所有程序（runtime、守護迴圈、vite、Tauri 殼）以同一個 OS 使用者執行，直接開 `data/` 底下的檔案，沒有 ACL、沒有跨程序鎖。[程式碼證明：`A_trust_boundaries.md` §7] 任何 Rust 元件只要跟 Python 在同一個信任域，Python 一行 `open()` 就繞過。[隔離測試證明：PoC `py_bypass.py` 與 `bypass_fs.rs` 讀到同一批位元組]

2. **D1（撕裂寫入）與 W1（跨 Workspace 讀取）都不是記憶體安全問題，也不是型別能證明的問題。**D1 是持久化協定（尾列檢查、單次寫入、fsync）。Rust 版的 PoC 產生跟 Python `append_jsonl_line` 一模一樣的位元組，OQ-032 的「不確定提交」在 Rust 裡原樣出現。[隔離測試證明：PoC 測試 `d1_indeterminate_commit_*`] W1 是 API 形狀問題：讀取方法沒有帶 workspace。Rust 能讓偽造的 workspace 代號**在 crate 內**無法表示（E0423），但擋不住後來加的一個未過濾存取器，也擋不住直接讀檔。[隔離測試證明：`foreign_ws.rs` 編譯失敗；`w1_negative_*` 通過]

3. **Owner 真正的痛點是 review 負擔，而 Sai 的 review 負擔在語意，不在管線。**審計累計的 11 個缺陷加 D1/W1，沒有一個是編譯器能完整擋的類別，只有 E3 的程序內競爭與 W1 的 API 形狀算部分。[程式碼證明：見 §C 表] 測試套件 1,539 個函式，治理與信任類最大宗。[隔離測試證明：`B_typing_and_tests.md`]

4. **真正能讓「未來 AI 產生的程式碼」繞不過的機制，是跟語言無關的：**資料庫層的約束與觸發器（ADR-059 v2.6 已設計、63 個負向測試釘死）、CI 裡的機械門（禁止 seam 以外的原生 append、store 讀取必須帶 handle）、以及 OS 層的資料隔離。這三項在 Python 下就能做，成本是週，不是月。

5. **既有的 Rust（Tauri companion 殼）不是核心，也沒有任何權限。**它是純展示層加一個上傳信差，4 處 `unsafe`，沒有 capability 檔。[程式碼證明：`C_tauri_inventory.md`] 它不能當「已經有 Rust 可信核心」的起點。

6. **量測修正了我先前兩個口頭估計。**型別：函式註解覆蓋 99%，mypy 預設 156 錯、strict 275 錯，問題在 698 個 `Any`。測試：票證形狀占 70% 到 87%，但高重疊只有 18 對檔案，可降 10% 到 20%，不是我先前說的三成。[隔離測試證明]

**建議**：架構 A，三道機械門（§G），ADR-059 切換不變。Rust 只留在殼。未來 Rust pilot 的 go/no-go 觸發條件見 §I。如果 Owner 仍要一個 Rust 實驗，§J 給出唯一有意義的最小版本，前提是先有 OS 層隔離。

---

## B. Sai 目前的信任邊界

全部錨點在 `main 8d4602a`。完整表在 `A_trust_boundaries.md`。

### B.1 Workspace 權限

| 項目 | 事實 | 證據 |
|---|---|---|
| 身分來源 | 每個程序啟動時讀一次 `SAI_WORKSPACE_ID`；`SaiCore.workspace_id` 蓋到每一筆寫入 | `server.py:88-93`、`core.py:163,180` [程式碼證明] |
| 客戶端送的 `workspace_id` | 只做「不一致就拒絕」，不會放寬 | `server.py:1490,1777,1790,1805` [程式碼證明] |
| 例外（main 上的洞） | `POST /v1/knowledge/{run}/activate` 把客戶端的 `destination_scope.id` 原樣交給 `promote_bundle` | `server.py:1648-1652` [程式碼證明]；整合分支已補 |
| store 層 | 每個 store 的 `get(id)` 都是全域的，過濾是呼叫端的責任 | 各 store [程式碼證明] |
| W1 未過濾讀取 | `get_events_for_run`／`run_summary`／`list_runs`（`core.py:1788-1799`）、`/v1/events` 近期饋送（`server.py:863`，繞過 core）、`list_outcomes`（1865）、`get_review`（2518）、`get_proposal`（2529）、`GET /v1/world/domains/{id}`（`server.py:1021-1022`）、依 id 的 PATCH/DELETE | [程式碼證明] |
| 舊列 | `workspace_id=None` 的列任何人都擁有 | `core.py:1861,1902` [程式碼證明]；OQ-030 已由 Owner 核准改為只屬 local-default |

**結論**：權限是**程序層級**，不是每請求層級。整個系統只有一個 Workspace 身分，由環境變數決定。W1 的風險模型是「兩個 SaiCore 共用同一個 `SAI_ROOT`」，不是多租戶。

### B.2 權限與同意

| 閘門 | 檢查位置 | 可以繞過的方式 |
|---|---|---|
| 網路搜尋同意 | workspace 旗標在 `data/settings/providers.json` + 每次 run 的型別化同意（`search.py:121-137`、`core.py:828-852`） | 直接呼叫 adapter |
| Read-Now | 對使用者文字的決定性判斷（`read_now.py:97-111`）；SSRF 防護在 `SafeFetcher`（`fetch.py:98,118,125,166`） | 直接呼叫 fetcher；引號內 URL 問題為已知缺陷 |
| 影像同意 | 每則訊息的路由清單（`core.py:1412-1416`、`vision.py:149-157,173-186`） | 直接呼叫 provider |
| `PermissionLayer` | `sai/core/permissions/__init__.py:66`；**runtime 呼叫者 0 個**，只有 legacy CLI orchestrator（`sai/core/orchestrator/__init__.py:42`） | 不在路徑上 |
| 測試隔離 | `assert_isolated_root()` 只在 `SAI_REQUIRE_ISOLATED_ROOT=1` 才生效（`paths.py:66`） | 不設環境變數 |
| World reset | 需要逐字 `RESET`（`world_reset.py:458`）；`restore()` 不需要 | 直接呼叫 service |

**結論**：所有同意閘門都在 `SaiCore` 的呼叫路徑**裡面**，它們是慣例，不是邊界。這點跟語言無關：Rust 的同意閘門若在同一程序，一樣可以被繞過。[程式碼證明]

### B.3 持久化完整性

| 事實 | 證據 |
|---|---|
| main 上 22 個原生 `open("a")` JSONL 寫入點，0 個 `fsync`，1 個撕裂尾列安全寫入（`source_alias.py:192-198`） | [程式碼證明] |
| 約一半寫入沒有鎖包住 write（memory、outcome、proposal、conversation、cognition_job、growth、collection、stream、integrity、usage） | [程式碼證明] |
| 原子改名寫入者：`secrets.py:147-152`、`world_reset.py:161-178`、`workspace_store.py:139-204`、`attachments/store.py:82,150`、`extract.py:196`、`provider_settings.py:70-77`、`route_health.py:115-117`、`heartbeat.py:49-66` | [程式碼證明] |
| 讀取者全用 `read_jsonl_safe`，例外 `usage.py:119-124`：`read_text()` 在 try 外，撕裂多位元組尾列會在 router 建構時拋例外 | [程式碼證明，未執行] |
| `read_now.py:285-287` 日誌輪替是非原子重寫 | [程式碼證明] |
| 整合分支 D1：`sai/jsonl_store.py::append_jsonl_line(path, line) -> bool`，每路徑執行緒鎖、`"ab+"` 無緩衝、補尾列 `\n`、短寫入拋例外、明文不保證 fsync／多程序；22 個寫入者遷入，剩 `logging_util.py` 與 `sai/memory/__init__.py` | [程式碼證明，移動目標] |

**關鍵**：seam 是**建議性的**。沒有任何東西阻止未來一段 AI 程式碼再寫一個 `open(path, "a")`。這在 Rust 裡也一樣，除非原生檔案 API 被包在私有模組裡，而 Python 端仍然可以開檔。

### B.4 知識來源與驗證

| 事實 | 證據 |
|---|---|
| 模型輸出的 `origin` 標籤會進入信任決策，但在預設 OFF 的旗標後面：`growth_engine.py:485-492`；已啟用來源的引文檢查只在 `growth.require_quote_for_activated_source` ON 時執行（`:702-708`）；`world_router.py:418,445-454` 允許模型的 `USER_STATEMENT` 標籤設 `origin=DECLARED`，除非 `require_verbatim_user_statement` ON | [程式碼證明] |
| 所有模型抽取的項目進 CANDIDATE。CONFIRMED 的路徑：`approve_candidate`（轉換表 + `approved_by` 字串）、`PersonalContextStore.confirm`、以及 `create(origin="DECLARED")` 預設直接 CONFIRMED（`personal_context.py:85-91,304`）、`DomainCandidateStore.confirm` | [程式碼證明] |

**結論**：這是政策問題。編譯器不知道一個字串是模型說的還是使用者說的。能把它變成型別的做法（來源為型別參數）在 Rust 和 Python 裡都能寫，差別只在 Python 的靜態檢查可以被 `Any` 沖掉。

### B.5 狀態轉換與核准

| 事實 | 證據 |
|---|---|
| 只有 `KnowledgeCandidateStore.set_status` 有前一狀態檢查（`candidates.py:109-113,434-449`） | [程式碼證明] |
| `ProposalStore.update_status`、`MemoryStore.update_status` 接受任何字串，守衛在上一層 | [程式碼證明] |
| `CognitionJobStore.mark_*`／`requeue_pending` 不檢查（`cognition_job.py:318-391`）；domain／placement 的 reject／detach 不檢查 | [程式碼證明] |
| 狀態表示：43 個 `str, Enum` 類別；字面值比較 `status == "` 18 處、`kind == "` 11 處；dataclass 9 個 frozen 對 62 個可變 | [隔離測試證明：`typing_ast.json`] |

### B.6 工具與代理執行

沒有「依模型指示執行 shell」的路徑。subprocess 只有固定 argv：`git rev-parse`（`core.py:73`）、沙箱 PDF worker（`extract.py:279-287`）、hermes `--version`。`sai/core/*`（除 identity、event_bus）、`sai/perception`、`sai/universes` 是 legacy，只有 `python -m sai run` 會碰。`data/` 以外唯一的寫入是存金鑰時的 `.env.local`。[程式碼證明]

### B.7 程序與檔案系統模型

| 程序 | 對 `data/` 的存取 | 秘密 |
|---|---|---|
| runtime server（含程序內 cognition worker） | 直接讀寫 | 啟動時把金鑰載入程序環境（`secrets.py:79-83`） |
| legacy `sai run --loop` | 直接 | 同上 |
| vite dev | 產生 runtime；只讀 `.env*` 取 `SAI_ROOT` | 無 |
| Tauri companion（只在三個 worktree） | **無**；只走 HTTP | 無 |

同一 OS 使用者、無 ACL、無跨程序鎖。[程式碼證明]

### B.8 既有 Rust：Tauri companion（`cea55c9`）

`main.rs` 504 行、`state.rs` 563 行（252 行是測試）。相依 tauri 2.12.4、windows 0.62、webview2-com 0.39；HTTP 以 `TcpStream` 手刻。兩個 `#[tauri::command]`（`island`、`stage_action`）。**0 個子程序**，不啟動 Python。對 `127.0.0.1:8787` 7 個 GET、1 個 POST（`/v1/attachments`，使用者點擊後）。`unsafe` 4 處、生產碼 `.unwrap()` 0、`.expect(` 3、無 `forbid(unsafe_code)`、無 clippy 設定、**無 `capabilities/` 目錄**（產生的 capabilities 為 `{}`）。`SECURITY.md:17-24` 自述殼未驗證且與任何本機程序無法區分。[程式碼證明]

**結論**：純展示殼，無安全權限。它是 Rust 工程政策（§H.3）的第一個適用對象，不是可信核心的種子。

---

## C. Rust 的安全保證對比剩餘的邏輯風險

### C.1 Rust 保證什麼，對 Sai 的哪些缺陷有效

| 保證 | 類別 | 對 Sai 的意義 |
|---|---|---|
| 無 use-after-free、無緩衝區溢位、無資料競爭（safe Rust） | [語言保證] | Python 本身已記憶體安全。Sai 唯一的 C 表面是 PIL 解析圖片。資料競爭：E3 的**程序內**部分會被 `Send`/`Sync` 擋下；**跨程序**檔案競爭不會 |
| 窮舉 `match`、無 null | [語言保證] | 對 5 個狀態機有幫助；Python 的 `Enum` + mypy `assert_never` 可達同效，但會被 `Any` 沖掉 |
| 私有欄位、模組可見性 | [語言保證] | 偽造 `WorkspaceHandle` 在 crate 內不可表示（PoC E0423）。Python 的 `__init__` 慣例可被繞過，但繞過在 diff 裡**一眼可見** |
| 型別化錯誤、`Result` 必須處理 | [語言保證] | 迫使命名「不確定提交」（PoC `AppendError::Indeterminate`）。Python 可以用例外型別做到，不強制 |
| `#![forbid(unsafe_code)]` | [語言保證] | 對新寫的 Rust 有效。殼目前沒有，且有 4 處 unsafe |

### C.2 Rust 不保證什麼（對 Sai 的全部已確認缺陷）

| 缺陷 | 性質 | 編譯器擋得住？ | 什麼才擋得住 |
|---|---|---|---|
| E1 二次寫入放大 | 邏輯 | 否 | 冪等鍵（Track A A1）、DB 唯一約束 |
| E2 撕裂尾列 | I/O 協定 | 否 | 尾列檢查 + 單次寫入（D1 seam）、或 DB 日誌 |
| E3 並行 reinforce | 一半 | 程序內是；跨程序否 | 鎖（A5）、DB 交易 |
| E4a 重試重複候選 | 邏輯 | 否 | 冪等鍵、DB 唯一約束 |
| E4b 遺失 placement | 邏輯 | 否 | 交易、DB 外鍵 |
| E4c 部分成長視為完成 | 邏輯 | 否 | 收據完整性檢查、DB 觸發器 |
| E4d formation 假成功 | 邏輯 | 否 | 錯誤傳播紀律（A4） |
| E4e 重複計算證據 | 邏輯 | 否 | `independence_key`（v2.6） |
| SAI-AUDIT-001 模型標籤變確認事實 | 政策 | 否 | 來源型別化 + 政策旗標 ON（B1） |
| Host header DNS rebinding | 安全邏輯 | 否 | 檢查 Host |
| vite `/__sai/restart` 無守衛 | 安全邏輯 | 否 | 守衛 |
| D1 不確定提交（OQ-032） | 物理 | 否（PoC 證明） | 框架（長度/CRC 與 `\n` 同一寫入）或 DB 日誌 |
| W1 未過濾讀取 | API 形狀 | 部分：若讀取 API 只接受 handle，省略過濾無法編譯 | handle 型別 + 禁止未帶 handle 的讀取方法（lint） |

**計分**：13 項裡，編譯器完整擋下 0 項，部分擋下 2 項（E3 程序內、W1 API 形狀）。[程式碼證明 + 隔離測試證明]

### C.3 什麼是「未來 AI 程式碼繞不過」的機制

按強度排序：

1. **OS 層隔離**：資料目錄只有 store 程序的 OS 帳號能讀寫。Python 連路徑都開不了，與語言無關。
2. **資料庫層約束**：唯一鍵、外鍵、CHECK、觸發器。任何拿到檔案的寫入者都受約束，不分語言，不分程序。ADR-059 v2.6 已設計 55+63 個負向測試。[隔離測試證明：先前 ADR 審查]
3. **CI 機械門**：lint 禁止 seam 以外的原生 append；lint 要求 store 讀取方法帶 handle；mypy strict 在 store 層。繞過需要改 CI，那在 diff 裡可見。[未驗證假設：門的誤報率]
4. **語言型別**：Rust 私有欄位（crate 內強）；Python 慣例（弱，但可見）。
5. **程式碼審查**：最弱，也是 Owner 想減少的。

Rust 只落在第 4 層，而 Sai 缺的是第 1 到第 3 層。

---

## D. 候選模組評估

票上列的五個候選子系統，逐一回答 Phase 2 的六個問題。

| 子系統 | 1. 編譯期可防 | 2. 仍需執行期檢查 | 3. 可令不可表示 | 4. Python 可繞過？ | 5. 強化 Python 可等效？ | 6. 對 review 負擔 |
|---|---|---|---|---|---|---|
| Workspace 授權／資源 handle | 以字串冒充 handle（crate 內） | 檔案是否屬於該 workspace；舊列歸屬 | 未帶 handle 的讀取簽章可以不存在 | **是**，直接開檔；或 PyO3 邊界上傳字串 | 大部分：Python `WorkspaceHandle` 類別 + mypy strict 在 store 層 + lint | 中：減少「漏過濾」類 finding |
| 權限／同意／行動閘道 | 無（政策） | 全部 | 行動類型可為 enum；同意收據可為不可偽造型別 | **是**，同程序 | 是：`PermissionLayer` 需要重寫，與語言無關 | 低 |
| 追加式持久化 | 短寫入必須處理 | 尾列、fsync、多程序 | 無 `Ok` 的不確定狀態可命名 | **是**，`open("a")` | 是：D1 seam 已做；缺的是 lint 禁止原生 append | 中：lint 比 Rust 有效 |
| 來源權威與出處 | 來源可為型別參數 | 模型是否說謊；引文是否逐字 | 「模型標籤的 DECLARED」可以不可建構 | **是** | 是：Python 泛型 + strict；或 DB CHECK（`origin`/`admission` 組合） | 中 |
| 狀態轉換 | 非法轉換在 Rust typestate 不可表示 | 併發轉換、崩潰中斷 | 是 | **是** | 是：轉換表在 store 層（`candidates.py` 已有一個）；DB 觸發器更強 | 中 |

**共同結論**：五個候選在「Python 可繞過」一欄全是「是」，原因相同：同一 OS 使用者、同一批檔案。沒有一個候選的安全性來自 Rust，而是來自隔離與約束。

---

## E. 架構 A／B／C／D 比較

| | A. 強化 Python | B. Python + Rust 函式庫（PyO3） | C. Python + 隔離 Rust 可信服務 | D. 較大規模 Rust 遷移 |
|---|---|---|---|---|
| 權限邊界是否真實 | 否（但有 DB 約束 + CI 門） | **否**：同程序、同檔案，是安全的錯覺 | **只有在資料對 Python 不可達時才是**（另一 OS 帳號 + ACL，或 Python 沒有 DB 路徑）。此時邊界來自 OS，服務用什麼語言寫都一樣 | 同 C；且把 LLM 編排一起搬，沒有額外邊界收益 |
| 擋下的缺陷類別 | DB：E1、E4a/b/c/e、狀態轉換；lint：D1 原生 append、W1 漏過濾 | 函式庫內部的型別紀律；對 13 項缺陷 0 新增 | 同 A 的 DB 部分，加上「Python 無法直接寫檔」 | 同 C |
| 新增複雜度 | mypy strict 清單、兩個 lint、handle 類別 | Rust 工具鏈、FFI、GIL 互動、wheel 建置、Windows 連結、雙語言除錯 | 第二個程序、IPC 契約與版本、部署、監控、OS 帳號管理 | 全部 + 36k 行重寫 + 1,539 測試重寫 |
| 契約演進 | 無新契約 | FFI 簽章變更需同步重建 | 版本化 IPC schema；向後相容測試 | 全部重來 |
| 對 Claude 實作錯誤 | 錯誤不變，但三道門把兩類錯誤變成 CI 失敗 | Rust 端錯誤率上升（代理寫 Rust 修正輪數較多）；Python 端不變 | 同 B，加 IPC 錯誤 | 全面上升一段期間 |
| 對獨立 review 負擔 | 下降：review 問題縮成四個（§G） | 上升：兩種語言、一個 FFI 面 | 上升：契約 + 兩邊 | 大幅上升數月 |
| 成本估計 | 2 到 4 週（門 + handle）；ADR-059 不另計 | 每模組 2 到 4 週 + 持續 FFI 維護 | 6 到 10 週 + 營運 | 12 到 18 人月；代理並行 3 到 5 個月 + 驗證 |
| 回退 | 關掉 lint | 移除 wheel、恢復 Python 實作 | 關服務、恢復直寫（若保留） | 幾乎不可回退 |
| 判定 | **採用** | **否決**：邊界是錯覺，成本不低 | **延後**：有條件才有意義（§I 觸發條件） | **否決** |

**B 與 C 的明確比較**：B 永遠不是邊界。C 可以是，但讓它成為邊界的是 OS 隔離，不是 Rust。一個以 Python 寫、跑在另一 OS 帳號、獨占 SQLite 檔案的服務，給 Python 主程序的保證**完全相同**。Rust 對 C 的邊際價值是：一個面向 loopback 的單使用者服務的記憶體安全。這個價值存在，但小。[語言保證 + 隔離測試證明（bypass）]

---

## F. D1／W1 具體介面設計（含負向案例）

PoC 位置 `rustspike/poc/`，結果 `F_poc_results.md`。5 個測試通過，負向編譯案例如預期失敗。

### F.1 W1：不可偽造的 Workspace handle

**Rust（PoC 實際程式碼）**

```rust
pub mod authority {
    pub struct WorkspaceHandle(String);          // 私有欄位，無 From<&str>、無 new
    impl WorkspaceHandle { pub fn as_str(&self) -> &str { &self.0 } }
    pub struct Runtime { ws: WorkspaceHandle }
    impl Runtime {
        pub fn bind(server_side_identity: &str) -> Runtime { /* 唯一建構點 */ }
        pub fn workspace(&self) -> &WorkspaceHandle { &self.ws }
    }
}
pub mod store {
    impl OutcomeStore {
        pub fn list_recent(&self, ws: &WorkspaceHandle, limit: usize) -> Vec<&Outcome> // 先過濾再 limit
        pub fn get(&self, ws: &WorkspaceHandle, id: &str) -> Option<&Outcome>         // 外部 id == 不存在
    }
}
```

**負向案例 1（編譯失敗，E0423）**：`WorkspaceHandle("workspace.b".to_string())`。[隔離測試證明]

**負向案例 2（編譯通過，是弱點）**：後來加的 `pub fn all_rows_unscoped(&self) -> &[Outcome]`。型別系統不阻止，要靠 lint「store 模組不得有不帶 `&WorkspaceHandle` 的 `pub fn`」。[隔離測試證明：`w1_negative_*`]

**負向案例 3（邊界外）**：`std::fs::read("data/outcomes.jsonl")` 與 Python `open()` 都讀到同一批位元組。[隔離測試證明]

**Python 等效（建議的 A 版本）**

```python
class WorkspaceHandle:
    __slots__ = ("_id",)
    def __init__(self, _token: "_Bind", workspace_id: str) -> None: ...   # _Bind 只在 SaiCore.__init__ 建
    @property
    def id(self) -> str: ...

class OutcomeStore:
    def list_recent(self, ws: WorkspaceHandle, limit: int) -> list[OutcomeRecord]: ...
    def get(self, ws: WorkspaceHandle, outcome_id: str) -> OutcomeRecord | None: ...
```

mypy strict 下，傳 `str` 進 `ws` 是錯誤。偽造 `_Bind` 可以做到，但 diff 裡出現 `_Bind(` 就是 review 的紅旗，可用 lint 禁止在 `sai/runtime/core.py` 以外出現。**差距**：Rust 是語言保證，Python 是 CI 保證。對「AI 犯錯」這個威脅模型，兩者等效；對「AI 惡意」，兩者都不夠，要靠 OS 隔離。

### F.2 D1：追加寫入 seam

**Rust（PoC 實際程式碼）**

```rust
pub enum AppendError { Io(io::Error), Indeterminate(io::Error) }  // 位元組可能已落地
pub struct Committed { pub offset: u64, pub fsynced: bool }       // 只有 append 能回傳
impl Appender {
    pub fn open(path: &Path) -> io::Result<Appender>   // 尾列檢查：補一個 '\n'，舊位元組不動
    pub fn append(&mut self, line: &[u8], fsync: bool) -> Result<Committed, AppendError>  // 單次 write(line+'\n')
}
```

**負向案例 1（撕裂中段）**：子程序寫一半後 `abort()`。下一次 append 後：`good=[A, C]`，`damaged=1`，舊位元組逐位元相同。[隔離測試證明]

**負向案例 2（不確定提交，OQ-032）**：子程序寫完整個 JSON 但沒寫 `\n` 就 `abort()`。下一次 append 補了 `\n`，B 變成**合法紀錄**，`damaged=0`，而 B 的寫入者從未收到確認。Rust 與 Python 行為相同。要消除，需要「長度或 CRC 與 `\n` 在同一次 write」的框架，或資料庫日誌。[隔離測試證明]

**負向案例 3（型別不等於持久）**：`Committed.fsynced=true` 只是資料，`sync_data()` 可以在位元組已進頁快取後失敗。[語言保證（反向）]

**Python 等效**：整合分支的 `append_jsonl_line` 已經是 F.2 的 Python 版本，行為一致。缺的只有：把 `bool` 回傳改成 `Committed` 類別、把「短寫入」從例外改成 `IndeterminateAppend` 型別、以及 lint 禁止 `sai/jsonl_store.py` 以外出現 `open(..., "a")`／`"ab"`。

### F.3 不要寫進契約的事

- 「Rust 保證資料不會遺失」：錯。沒有 fsync 與框架，Rust 與 Python 的遺失視窗一樣。
- 「Rust 函式接受 `workspace_id: &str` 所以安全」：錯。那只是把 Python 的字串換個地方放。
- 「PyO3 讓 Python 無法繞過」：錯。同程序、同使用者。

---

## G. AI 程式碼審查可靠度策略

目標：讓 Owner 不必逐行看，而是看**四個問題**的答案，其餘交給機器。

### G.1 三道機械門（CI 失敗即擋，語言無關）

| 門 | 規則 | 擋下的錯誤類別 | 成本 |
|---|---|---|---|
| G1 原生 append 禁令 | `sai/` 內除 `sai/jsonl_store.py` 外，不得出現 `open(` 搭配 `"a"`、`"ab"`、`"a+"`；不得對 JSONL 路徑直接 `.write(` | D1 整類 | 一個 20 行的 pytest 或 ruff 自訂規則 |
| G2 讀取必帶 handle | `sai/runtime/*store*.py`、`sai/cognition/*.py` 裡的公開讀取方法（`list_*`、`get_*`、`recent*`）第一個參數必須是 `WorkspaceHandle` | W1 整類 | AST 檢查，約 40 行 |
| G3 strict 型別清單 | `mypy --strict` 對一份逐步擴大的模組清單：先 `sai/jsonl_store.py`、各 store、`sai/runtime/schema.py`、`sai/cognition/capabilities.py`；禁止在這些檔案新增 `Any` | 省略欄位、錯誤型別、`dict[str, Any]` 蔓延 | 目前 strict 275 錯，store 層占少數；清單制可在 2 到 4 週內把 store 層清零 |

加上**資料庫門**（ADR-059 切換後自動存在）：唯一鍵、外鍵、觸發器、63 個負向測試作為 CI 必跑。

### G.2 審查時 Owner 只回答四個問題

1. 這個 diff 新增了寫入路徑嗎？（G1 綠 = 沒有原生 append；看 diff 裡的 seam 呼叫數）
2. 新增了不帶 handle 的讀取嗎？（G2 綠 = 沒有）
3. 新增了任何進入 CONFIRMED／DECLARED／ACTIVE 的路徑，或改了預設 OFF 的旗標嗎？（grep `CONFIRMED`、`DECLARED`、`require_`；DB 觸發器 ON 後由 DB 擋）
4. 新增了子程序、網路目的地或 `data/` 以外的寫入嗎？（grep `subprocess`、`httpx`、`open(`）

這四題是審計 13 項缺陷的全部入口，其他一切由測試與型別處理。

### G.3 測試套件整理（量測依據 `B_typing_and_tests.md`）

- 1,539 個測試函式，106 檔，31,873 行，票證形狀占 70% 到 87%。
- 高重疊只有 18 對檔案（Jaccard ≥ 0.6，涉及 26 檔 = 25%），跨檔同名測試只有 3 個。重複在**設定碼**不在斷言：23 個檔案自建 core（`persist=False` 136 次）、16 個自建 HTTPServer（15 個未用 `tests/http_raw.py`）。
- 可辯護的縮減：**測試數 10% 到 20%**（合併高重疊與續集票）；**測試行數 20% 到 30%**（共享 core／server fixture）。治理類 392 個（25.5%）不應縮。
- 這是靜態推估，未跑覆蓋率。

### G.4 對 Rust 殼的審查政策（§H.3）

殼的 4 處 `unsafe`（locale、GDI、WebView2 ×2）應集中到一個 `platform::win` 模組並加 `// SAFETY:` 註解，其餘 crate 設 `#![forbid(unsafe_code)]`。加 `capabilities/default.json` 明列允許的 plugin 指令（目前為空集合，等於沒有 JS 可達的指令，這是對的，但應明寫）。

---

## H. 遷移成本與風險；Rust 工程標準

### H.1 成本

| 情境 | 工時 | 主要風險 |
|---|---|---|
| A 強化 Python | 2 到 4 週（三道門 + handle 類別 + store 層 strict） | 門的誤報；逐步擴大 strict 時的雜訊 |
| B PyO3 | 每模組 2 到 4 週；FFI 維護持續 | Windows 建置鏈；GIL 下的執行緒語意；雙語言除錯；**沒有邊界收益** |
| C 隔離服務 | 6 到 10 週 + OS 帳號與部署 | IPC 契約版本化；啟動順序；單使用者機器上另一個 OS 帳號的可用性；殼與 runtime 的連線模型要改 |
| D 大規模遷移 | 12 到 18 人月；代理並行 3 到 5 個月，驗證為瓶頸 | 1,539 個測試是規格，重寫等於重新證明；期間認知底層停滯；ADR-059 同時在動 |

### H.2 遷移與回退風險

- **雙真相期**：任何 B／C／D 都會有一段 Python 與 Rust 各持一份語意的時間。W1 的 OQ-030 舊列歸屬就是一個會在兩邊各實作一次的政策。
- **契約未定**：W1 仍為 Review/PARTIAL，D1 為條件通過，OQ-032 未決。在移動目標上定 Rust 介面會重做。
- **回退**：A 可一鍵關門；C 需保留 Python 直寫路徑（那又削弱邊界）；D 無回退。

### H.3 Rust 工程標準（Phase 4；現在適用於殼，未來適用於任何 pilot）

| 面向 | 政策 |
|---|---|
| unsafe | 全 crate `#![forbid(unsafe_code)]`；唯一例外模組 `platform/`，每處 `// SAFETY:`，獨立審查；CI 以 `cargo geiger` 或 grep 計數不得上升 |
| panic／unwrap／expect | 生產碼 `clippy::unwrap_used`、`expect_used`、`panic` 設為 `deny`；允許於 `#[cfg(test)]`；啟動期致命錯誤用 `main` 回傳 `Result` |
| 型別化錯誤與狀態機 | 每個公開函式回傳具名錯誤 enum；狀態以 enum + typestate 或轉換表；禁止以 `String` 表示狀態 |
| 資源授權 | 任何觸及 workspace 資料的 API 以不可偽造 handle 為第一參數；不接受 `&str` id |
| Send／Sync 與併發 | 禁止 `Rc`、`RefCell` 於跨執行緒結構；`Mutex` 持鎖區不做 I/O；明確文件化鎖順序 |
| 序列化與 schema 版本 | `serde` 結構加 `#[serde(deny_unknown_fields)]` 與 `schema_version` 欄位；向後相容由 golden 檔測試 |
| 故障注入與性質測試 | `proptest` 對 appender 與狀態機；子程序 abort 測試（PoC 已示範）；短寫入注入 |
| 相依與供應鏈 | `cargo deny`（授權、重複、來源）與 `cargo audit` 於 CI；`Cargo.lock` 提交；禁止 git 相依 |
| 跨語言契約測試 | 同一組 golden JSON fixture 由 pytest 與 `cargo test` 各自讀取驗證；IPC 或 FFI 的每個訊息型別都有正反例 |
| 獨立安全審查 | 每個 unsafe 變更、每個新 IPC 訊息、每個 capability 變更需獨立審查者簽核 |

註：`cargo clippy`、`cargo deny`、`cargo audit` 在本機未安裝，本次未執行。

---

## I. 建議架構

**選項：不做 Rust 遷移（對應票上的「NO MIGRATION」），採架構 A，並保留「延後重新評估」的客觀條件。**

### I.1 架構 A 的內容

1. 三道機械門 G1、G2、G3 進 CI。
2. `WorkspaceHandle` 類別，store 讀取 API 改為接受 handle（W1 最終契約定案後做，避免雙真相）。
3. `append_jsonl_line` 回傳 `Committed`，短寫入拋 `IndeterminateAppend`，語意對齊 OQ-032。
4. ADR-059 切換照既有排程，切換後 D1 的整類問題由資料庫日誌接手，G1 變成防止繞過 DB 的門。
5. Rust 留在殼，殼套用 H.3 標準。

### I.2 相依圖

```
W1 最終契約 ─┐
D1 條件通過 ─┼─→ G1/G2/G3 進 CI ─→ WorkspaceHandle 與 Committed 落地 ─→ ADR-059 切換 ─→ 重新評估 Rust pilot
OQ-030/031 ─┘                                                          （觸發條件 I.3）
```

### I.3 Rust pilot 的 go／no-go 觸發條件（全部成立才 go）

| # | 條件 | 現況 |
|---|---|---|
| T1 | 出現第二個信任主體：另一 OS 帳號、遠端客戶端，或多 Workspace 同機部署成為產品需求 | 否：單使用者、單 Workspace |
| T2 | ADR-059 切換完成，治理狀態在一個 SQLite 檔案 | 否：19 個 JSONL |
| T3 | 量測顯示 store 層錯誤主導 review 時數（以 G1/G2 觸發次數與 review finding 分類為準） | 否：語意類主導 |
| T4 | W1／D1／OQ-030/031/032 契約定案並合併 | 否：Review/PARTIAL |
| T5 | OS 層隔離實驗（I.4）證明在 Owner 機器上可操作 | 未做 |

### I.4 能區分選項的最小實驗（兩週，可回退）

- **實驗 1（區分 A 與 C）**：只做 G1 與 G2 兩個 lint，不改其他程式碼，跑一個 sprint。記錄 review finding 裡「漏過濾」與「原生 append」兩類的數量。若降到 0，C 的邊界對這兩類問題沒有額外價值。
- **實驗 2（C 的前提）**：在 Owner 機器上建立第二個 OS 帳號，`data/` 目錄 ACL 只給該帳號，以該帳號跑現有 Python runtime，主帳號跑 UI 與殼。若使用上可接受，OS 隔離成立，C 才有意義，此時服務語言仍可是 Python。

---

## J. 最小 pilot 與驗收標準（僅在 Owner 仍要 Rust 時）

唯一有意義的 Rust pilot 不是權限，是**在 OS 隔離成立之後**，由 Rust 服務獨占治理資料庫：

- 範圍：`sai-store` 服務，獨占 ADR-059 的 SQLite 檔案，以另一 OS 帳號執行，對 Python 提供 loopback IPC（JSON over local socket 或 named pipe），訊息型別版本化。
- 不在範圍：LLM 編排、prompt、研究、Read-Now、UI。
- 驗收：
  1. 負向：Python 程序以主帳號 `open()` DB 檔案失敗（ACL 拒絕）。
  2. 負向：IPC 訊息帶 `workspace_id` 字串時被拒，只有服務端綁定的 handle 有效。
  3. 負向：撕裂與 abort 測試下，服務回報 `Indeterminate` 而非 `Ok`，重啟後無重複、無遺失（DB 日誌）。
  4. 正向：63 個 schema 負向測試透過 IPC 全數成立。
  5. 跨語言契約：同一組 golden fixture 在 pytest 與 cargo test 通過。
  6. 工程標準：`forbid(unsafe_code)`、clippy deny 清單、`cargo deny`、`cargo audit` 綠。
  7. 獨立審查者在最終 SHA 上簽核。
- 回退：服務停用，Python 以 ADR-059 的 Python store 直接開 DB（ACL 放回）。

即使如此，報告的判定仍是：此 pilot 的安全收益大部分來自 ACL 與 SQLite，不是 Rust。Owner 若選它，理由應是「想要一個 Rust 服務」而非「需要」。

---

## K. FOR CHIEF ARCHITECT REVIEW

**判決**：NO RUST MIGRATION，採架構 A，Rust 留在殼，重新評估以 I.3 五個觸發條件為準。

**已證明（程式碼或隔離測試）**
- Sai 的所有程序同一 OS 使用者、直接開檔、無 ACL（`A_trust_boundaries.md` §7）。
- 同意閘門全部在 `SaiCore` 呼叫路徑內，`PermissionLayer` runtime 呼叫者 0（§B.2）。
- main 上 22 個原生 append、0 fsync，整合分支 seam 為建議性（§B.3）。
- 模型標籤在預設 OFF 旗標後進入信任決策（§B.4）。
- 只有一個 store 檢查前一狀態（§B.5）。
- Rust PoC：偽造 handle 不可編譯；未過濾存取器可編譯；Rust 與 Python 都能直接讀檔；撕裂尾列與不確定提交在 Rust 原樣重現（`F_poc_results.md`）。
- 型別：99% 註解、strict 275 錯、698 `Any`；測試：1,539 函式、重疊 18 對、可降 10% 到 20%（`B_typing_and_tests.md`）。
- Tauri 殼無權限、4 unsafe、無 capability 檔（`C_tauri_inventory.md`）。

**語言保證**
- safe Rust 的記憶體與資料競爭保證，私有欄位不可建構。Python 本身記憶體安全。

**未驗證假設**
- 三道門的誤報率與對 review 時數的實際影響（實驗 1 可驗）。
- OS 層隔離在 Owner 單機上的可操作性（實驗 2 可驗）。
- 工時數字為經驗估計。
- `usage.py` 撕裂尾列會在 router 建構時拋例外：由讀碼推得，未執行。

**移動目標聲明**
- 整合分支於盤點時為 `61c71c5`，票上驗證碼為 `5e501af`。W1 的 OQ-030/031 已獲 Owner 政策核准但尚未實作完成。本報告關於 D1/W1 的介面建議必須在最終核准契約上重新對齊後，才可作為任何實作決策依據。

**本報告沒有做的事**
- 沒有改任何程式碼、分支、Living Docs、D1/W1 票。
- 沒有建 PyO3 或 sidecar，bypass 結果使兩者對權限問題無關。
- 沒有跑覆蓋率，也沒有跑 clippy／deny／audit。
- 沒有安裝 Rust crate，但安裝了 mypy 2.4.0 以量測（Owner 口頭授權）。

**建議 Chief 的下一步**
1. 接受「NO MIGRATION + 架構 A」或要求補實驗 1／2 的結果再決。
2. 若接受，開三張窄票：G1/G2 lint、store 層 strict 清單、`WorkspaceHandle` 與 `Committed`（後者等 W1/D1 契約定案）。
3. 殼套用 H.3，補 `capabilities/default.json`，unsafe 集中。
4. 本票 Status 設 Review，Result 由 Chief／Owner 定。

FOR CHIEF ARCHITECT REVIEW
