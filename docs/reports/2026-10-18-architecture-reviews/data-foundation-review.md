# SAI — Architecture Decision Review: Data Foundation

**第一性原理資料架構、知識完整性、持久化與演進**

- 審查日期：2026-10-18
- 倉庫：`C:\Users\Wade_TPE\Documents\Sai`，分支 `main`，HEAD `53f9e640b5af162fd790a4c38ca1d5b50141ce53`，工作樹乾淨（僅兩個未追蹤檔）
- 執行環境：Python 3.10.9、Node v22.23.3、Windows 11 Pro（NTFS）
- 前次審計：`SAI_AUDIT_REPORT_zh-TW.md`（同一 scratchpad，已完整讀取；本報告視其結論為待驗證假說）
- 性質：嚴格唯讀。未修改任何檔案、未建票、未呼叫付費供應商。所有實驗在 `SAI_ROOT` 指向 scratchpad 的隔離根目錄下以合成資料執行；未讀取任何真實對話或知識內容，對真實檔只統計列數、位元組與 id 重複次數。

證據等級：**V** 已驗證（親自追完路徑或實測）、**M** 實測數字、**C** 程式碼支持、**H** 假說、**P** 預測（未量測）。

---

## 1. 執行架構判決

**Sai 現在就應該採用的資料基礎：「治理核心交易化、附錄保持檔案」的混合方案（Hybrid C），並分兩階段進入。**

- **第一階段（無條件、立即）**：一組有界的正確性修正（B1 子集）。它們與最終儲存技術無關，每一項都對應一個本報告實測重現的缺陷。
- **第二階段（決策點）**：把「受治理的狀態」（Self item、Knowledge Candidate、Domain Candidate／Placement／Signal、Memory Record、Outcome、Cognition Job、Growth 收據、人類決策、同意紀錄）移入一個 SQLite 檔（WAL），以 strangler 方式逐儲存替換，保留現有類別介面與 HTTP 契約。Runtime Events、Integrity、對話 transcript、附件 blob／快照、Read-Now 文字、連接器快取、Workspace Knowledge YAML 維持檔案。

**為什麼不是前次審計建議的「先 B（通用 AppendStore）、資料量到 10 萬列再 C」：**

1. **跨儲存原子性在今天的規模就是正確性問題，與效能無關。** 本審查以合成資料重現四個缺陷：(a) 候選已寫、GrowthEvent 未寫 → 重試產生重複候選（實測 2 筆變 4 筆）；(b) GrowthEvent 已寫、job 檢查點未寫 → 第三階段看到 0 個新候選，placement 永久遺失；(c) 成長階段中途磁碟滿 → 仍寫出 GrowthEvent 收據，重試被跳過，部分成長被永久視為完成；(d) 四個執行緒同時強化同一 label → 1112 行中 68 行撕裂、同一 label 產生 4 個重複 DomainCandidate。這些都是「一個邏輯操作需要多次追加」的問題。真實資料目前 10,091 列、0 壞列，是因為單 worker 低併發，不是因為設計安全。
2. **10 萬列門檻在技術上沒有意義。** 實測 100 萬列 JSONL 全量載入 2.2 秒、SQLite 批次寫入 2.2 秒、點查 0.15 ms。資料量不是分水嶺；**原子性與寫入放大**才是。而 SQLite 每列交易（WAL、`synchronous=NORMAL`）實測 0.028 ms，比目前的 `open("a")`+`write` 0.14 ms 更快，比加 `fsync` 的 0.69 ms 快 24 倍。
3. **B2 的「通用 AppendStore + 日誌 + 壓縮 + 鎖」是在自己重新發明 SQLite 已提供的四樣東西**，而且會成為所有儲存的單點失敗來源。對獨力維護者來說，維護一個自製日誌層比維護一組 SQL schema 更貴。
4. **但不是「全部進資料庫」。** 不可變 blob、日分片事件、YAML bundle 用檔案是對的；它們沒有跨列原子性需求，且檔案可讀性是真實價值。

**前次審計哪些地方被本審查推翻或修正：**
- 「`origin ∈ {USER, EXTERNAL_SOURCE, MODEL}` + `verified` 旗標」會把歸屬、接地、治理、認知狀態四個維度壓成兩個。本報告改為七個明確維度與允許轉換矩陣（第 4 節）。
- 「刪除 `GrowthEvent.candidate_ids/delta`」是錯的。它們是成長階段的**交易收據**，是目前唯一能偵測「部分成長」的證據；問題是沒有人讀它，不是它不該存在。
- 「觀察列化 DomainCandidate」方向正確，但在 JSONL 下會把重置／還原、graph 投影、所有權判定全部改寫；在 SQLite 下它只是一張表加一個 `GROUP BY`。這是選擇儲存引擎的理由之一。
- 「一個通用 assertion 儲存」會把驗證推進條件邏輯。本報告改為「共用治理核心 + 分型 payload」（class-table inheritance）。

**不確定之處（誠實標示）：** 遷移成本是預測（P）不是實測；SQLite 在 OneDrive／防毒掃描下的 WAL 行為未在此機器驗證；Hybrid C 對 `world_reset` 的語意（整組替換）需要重新設計為交易。

---

## 2. 現有資料架構

### 2.1 儲存清單與語意分類

每個儲存的「更新語意」不同，這是前次審計「一個 AppendStore 統一所有儲存」最大的盲點。

| 儲存（`data/…`） | 程式位置 | 格式／更新語意 | 正典 or 衍生 | 權威寫入者 | 其他寫入者 | 去重規則 | 鎖 | 崩潰恢復 | schema 版本 | 工作區範圍 | 備份 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `context/items.jsonl` | `personal_context.py:225-250, 362-420` | 追加；**同 id 最後一列為準**（編輯／封存／確認都追加） | 正典 | PersonalContextStore（HTTP + worker 的 world_router） | world_reset 整檔替換 | 無（同 id 重播） | dict 鎖；檔案寫入在鎖外 | 壞列跳過 | 無；`lifecycle` 缺失時讀取回填 | 列上 `workspace_id` | world_reset 快照 |
| `cognition/candidates.jsonl` | `candidates.py:294-420` | 追加；同 id 最後一列（revise／set_status） | 正典 | KnowledgeCandidateStore（worker 的 CognitivePlane；HTTP confirm/reject/revise/propose） | world_reset 讀不改 | 無；壞 CLAIM 列跳過 | dict 鎖 + 治理寫入 RLock（**`append` 不在 RLock 內**） | 壞列跳過 | `schema_version` 僅 CLAIM 驗證 | owner 三元組 | 無 |
| `cognition/growth.jsonl` | `growth.py:98-189` | 追加；**事件累積，無去重** | 收據（半正典） | GrowthEventStore（CognitivePlane.record_growth） | — | 無（重複列雙重計數 `totals()`） | dict 鎖 | 壞列跳過 | 無 | owner | 無 |
| `world/domain_signals.jsonl` | `domain_signal.py:120-184` | 追加；同 label 最後一列 | 正典 | DomainSignalStore（world_router） | world_reset | label | dict 鎖 | 壞列跳過 | 無 | 列上 | 快照 |
| `world/domain_candidates.jsonl` | `domain_candidate.py:168-430` | 追加；同 id 最後一列；**每次強化重寫整筆** | 正典 + 嵌入的衍生清單 | DomainCandidateStore（formation；HTTP confirm/reject/rename） | world_reset | normalized_label（**先查後寫，無鎖**） | dict 鎖 | 壞列跳過 | 無 | 列上 | 快照 |
| `world/domain_placements.jsonl` | `domain_placement.py:128-250` | 追加；同 (ws, knowledge, domain) 最後一列 | 正典 + 嵌入衍生 | DomainPlacementStore（formation；HTTP attach/detach） | world_reset | 三元組 | dict 鎖 | 壞列跳過 | 無 | 列上 | 快照 |
| `cognition_jobs/jobs.jsonl` | `cognition_job.py:167-400` | 追加；同 id 最後一列；**每次狀態變更重寫全文** | 正典（狀態）+ 複本（文字） | CognitionJobStore（HTTP enqueue；worker 狀態） | — | id | dict 鎖 + enqueue 鎖 | 壞列跳過；stale RUNNING→PENDING | 無 | 列上 | 無 |
| `events/runtime/YYYY-MM-DD.jsonl` | `stream.py:117-144`、`history.py` | 追加；**不可變事實；首個 event_id 為準** | 正典 | RuntimeEventStore | — | event_id | dict 鎖 | 壞列跳過；寫入失敗計數不拋 | 無 | 僅 safe_metadata | 無 |
| `events/runtime-integrity/*.jsonl` | `integrity.py:109-150` | 追加；同 run_id 最後一列 | 正典 | RunIntegrityStore | — | run_id | dict 鎖 | 不拋；失敗 = 非 durable | `schema_version="1"`（不分支） | **無** | 無 |
| `conversations/threads.jsonl` | `conversation.py:198-310` | 追加；同 id 最後一列 | 正典 | ConversationStore | purge 腳本 | id | dict 鎖；檔案寫入在鎖外 | 壞列跳過 | 無 | 列上 | purge 備份 |
| `conversations/messages.jsonl` | `conversation.py:214-222, 311-345` | 追加；**不可變；首列為準（冪等重載）** | 正典 | ConversationStore | purge | message id；`_by_turn` 索引 | 同上 | 同上 | 無 | 列上 | 同上 |
| `outcomes/outcomes.jsonl` | `outcome.py:110-175` | 追加；**全部保留，`get_latest_for_run` 取最後** | 正典 | OutcomeStore | purge | 無 | dict 鎖 | 壞列跳過 | 無 | 列上 | 同上 |
| `memory/records/records.jsonl` | `memory.py:108-185` | 追加；同 id 最後一列 | 正典 | MemoryStore（learning；HTTP PATCH） | purge | id | dict 鎖 | 壞列跳過 | 無 | 列上 | 同上 |
| `knowledge/workspace/<scope>/*.yaml` + `.segments.jsonl` | `workspace_store.py:76-225, 258-296` | **整檔替換**（stage → `.bak` → rename，含回滾） | 正典 | `promote_bundle` | — | scope+bundle id | 無 | 兩個 rename 間崩潰需手動復原 `.bak` | bundle `version` | scope 目錄 | `.bak`（暫時） |
| `connectors/read_now/sources.jsonl` + `text/*.md` | `read_now.py:253-340` | 追加；**1 MB 時就地截斷重寫**；文字 blob 整檔寫 | 來源登記 + 不可變文字 | ReadNowStore | — | content hash | dict 鎖 | 截斷非原子 | 無 | 列上 | 無 |
| `attachments/blobs/`、`registry/attachments.jsonl`、`snapshots/` | `attachments/store.py`、`extract.py` | **內容定址不可變 blob**（tmp+replace）；registry 追加 + compact 重寫 | 正典 | AttachmentStore | lifecycle GC | sha256 | RLock | blob 原子；registry **整檔 `read_text` 無撕裂防護** | `VISION_VERSION` 等快取鍵 | 列上 | compact |
| `research/runs.jsonl` | `research.py:277-346` | 追加；同 run id 最後一列 | 正典 | ResearchStore | — | id | 鎖跨寫入+索引（唯一做對的） | 未完成 run 啟動時標 FAILED | 無 | 列上 | 無 |
| `research/search_budget.jsonl` | `search.py:207-227` | 追加；**RAM 先於檔案**；**裸 `json.loads`** | 正典（預算） | SearchBudget | — | reservation id | 鎖 | **撕裂列 → 建構崩潰（實測）** | 無 | 無 | 無 |
| `reviews/`、`proposals/` | `review.py:109-152`、`proposal.py:125-168` | 追加；同 id 最後一列 | 正典 | SelfReview／ProposalStore | — | id | dict 鎖 | 壞列跳過 | 無 | 列上 | 無 |
| `settings/providers.json`、`route_health.json` | `provider_settings.py`、`route_health.py` | **整檔替換**（tmp+replace） | 正典（設定） | HTTP settings | — | — | save 鎖 | 原子 | llama4→groq 讀取遷移 | 全域 | 無 |
| `usage/observed.jsonl` | `usage.py` | 追加 | 正典（帳） | UsageLedger | — | 無 | **無** | 靜默吞錯 | 無 | 無 | 無 |
| `.env.local`（repo 根） | `secrets.py:101-138` | **整檔非原子重寫** | 正典（秘密） | `upsert_env_local` | 人 | — | 無 | **崩潰 = 全部金鑰遺失** | — | — | 無 |
| `world_snapshots/<id>/` | `world_reset.py:353-401, 440-555` | 快照 = 純複製；還原 = 四檔各自原子替換 | 備份 | PersonalWorldResetService | — | snapshot id | 服務私有鎖 | 四檔間非原子（文件承認） | manifest | manifest | 它自己就是備份 |

**七種更新語意同時存在（V）：** 最後一列為準（9 個儲存）、首列為準（messages、runtime events）、事件累積（growth、outcomes、usage）、不可變事實（events、messages）、嵌入式衍生清單（domain candidate／placement 的 `supporting_*`）、整檔替換（YAML、settings、`.env.local`、read_now 截斷、world reset）、內容定址 blob（attachments、read_now text）。

### 2.2 關鍵相依
- 一輪對話觸及 3 個同步儲存（messages、threads、jobs）與 1 個事件儲存；背景 job 再觸及 5 個（candidates、growth、context、signals、domain_candidates、placements）。沒有任何機制把這 9 次追加綁成一個操作。
- `SaiCore.__init__`（`core.py:117-379`）持有 19 個持久儲存，worker 與 HTTP 執行緒共用同一組 Python 物件；跨行程完全無保護（`turns.py:40` 的 striped lock 是行程內的）。
- `world_reset` 依賴四個儲存的 `raw_rows()` 與 `reload_from_disk()`（`domain_signal.py:142-147` 清空再載入兩步無鎖）。

---

## 3. 基礎資料原語

### 3.1 資訊需求重建（13 問摘要）

| 類別 | 代表什麼 | 起源 | 可建立者 | 可修改者 | 可被矛盾 | 會過時 | 需人類接受 | 需獨立證據 | 需歷史 | 可重建 | 需獨立身份 | 需持久 | 換表示法會壞什麼 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 使用者宣告（偏好、目標、限制） | 使用者對自己說的話 | USER | 人；模型只能**提議** | 人（supersede） | 是（新宣告） | 是 | **不需**（已是本人）但需**歸屬驗證** | 否 | 是 | 否 | 是 | 是 | 若無歸屬驗證，模型可冒充使用者 |
| 模型對使用者的推論 | Sai 的猜測 | MODEL | 模型 | 人（confirm/reject） | 是 | 是 | **需** | 否 | 是 | 部分（可重跑，但結果不同） | 是 | 是 | 若與宣告同表示，會被當成宣告回憶 |
| 外部知識（概念、關係、主張） | 世界的陳述 | SOURCE/MODEL | 模型提議 | 人 | 是 | 是 | 需（CONFIRMED） | 主張需 | 是 | 否 | 是 | 是 | 無接地欄位 = 捏造證據可入庫 |
| 來源材料 | 取得的原文 | SOURCE | 取得管線 | 不可 | 否（它就是它） | 可被重新取得 | 否 | 否 | 是（它是證據） | 否 | 是（content hash） | 是 | 若可變，引文驗證失效 |
| 證據 | 來源對主張的支持／挑戰 | SOURCE | 模型提議（需引文） | 人 | 是 | 隨來源 | 否（它是關係） | 它本身就是 | 是 | 否 | 是 | 是 | 若無 stance，矛盾不可表達 |
| 矛盾 | 兩陳述互斥 | 推導 | 系統 | — | — | — | 解決需人 | — | 是 | **是**（由證據與關係推導） | 否 | 否（投影） | 持久化會與來源脫節 |
| 關係 | 陳述間的邊 | MODEL/人 | 模型提議 | 人 | 是 | 是 | 需 | 否 | 是 | 否 | 是 | 是 | — |
| 經驗（CASE） | 一次 run 的結果摘要 | 系統 | 系統（由 outcome 觸發） | 不可 | 否 | 否 | 否 | 否 | 是 | **是**（由 run_summary + outcome） | 是 | 可（快照） | 若從現狀重建，會喪失「當時看到什麼」 |
| 結果（Outcome） | 人對一次 run 的評價 | USER | 人 | 人（再評） | 是 | 否 | 它本身就是 | 否 | 是 | 否 | 是 | 是 | 它是**決策**不是事件 |
| 學到的模式（PATTERN） | 多個 CASE 的歸納 | 系統 | 系統 | 人（confirm/reject） | 是 | 是 | 需 | 需（≥2 CASE） | 是 | 是 | 是 | 是 | — |
| 提議的變更（Proposal） | Sai 對自己的建議 | MODEL/系統 | 系統 | 人 | 否 | 是 | 需 | 需 | 是 | 否 | 是 | 是 | — |
| 人類決策 | confirm/reject/consent/reset/outcome | USER | 人 | **不可** | 否 | 可被後續決策取代 | 它本身就是 | 否 | **必須** | 否 | 是 | 是 | 若只存在目標的 status 欄位，無法稽核「誰、何時、為何」 |
| 執行事件 | 發生了什麼 | 系統 | 系統 | 不可 | 否 | 否 | 否 | 否 | 是 | 否 | 是 | 是（可輪替） | — |
| 任務與結果（Job） | 背景工作的進度 | 系統 | 系統 | 系統 | 否 | 是（完成後） | 否 | 否 | 部分 | 部分（階段摘要不可重建） | 是 | 是 | — |
| 同意／授權 | 人允許一次外送 | USER | 人 | 不可 | 否 | 是（一次性） | 它本身 | 否 | **必須** | 否 | 是 | 是 | 若只在 request metadata，事後無法稽核 |

**結論：** 需要獨立身份且需持久的「東西」有三類根本不同的語意：(1) **陳述**（宣告、推論、知識、關係、模式、提議：有生命週期、可被矛盾、需治理）；(2) **不可變紀錄**（來源材料、事件、訊息、經驗快照：寫後不改，只追加）；(3) **決策**（確認、拒絕、同意、結果：由人做、不可改、必須可稽核）。矛盾與「認知狀態」是**投影**。

### 3.2 兩個真正不同的最小模型

**模型 I —「三類帳本」（Typed ledgers）**
- `statement`（陳述核心：id、kind、workspace、attribution、grounding、lifecycle、created_run、supersedes）+ 每 kind 一張 payload 表（`self_item`、`concept`、`claim`、`domain`、`placement`、`pattern`、`proposal`）。
- `record`（不可變：`source`、`event`、`message`、`case_snapshot`、`observation`）。
- `decision`（人類：action、target、actor、at、reason、consent_scope）。
- 認知狀態、矛盾、universe、graph、recall 區塊都是查詢。

**模型 II —「通用斷言」（Universal assertion）**
- 一張 `assertion`（id、kind、payload JSON、origin、verified、lifecycle）+ `relation` + `decision` + `event`。
- 所有分型驗證在應用層以 `if kind == …` 實作。

**反例測試（同一個工作流：使用者說「我不做大改版」→ Sai 答 → 背景抽取 → 形成 Domain → 使用者確認 Domain → 兩週後使用者改口）：**

| 步驟 | 模型 I | 模型 II |
|---|---|---|
| 宣告寫入 | `statement(kind=SELF, attribution=USER, grounding=QUOTE_CHECKED)` + `self_item(category=CONSTRAINT)`；schema 強制 `category ∈ enum` | `assertion(kind=SELF, payload={category:…})`；category 合法性靠程式碼 |
| 推論寫入 | `attribution=MODEL` → 觸發器／應用層拒絕 ACCEPTED | 同，但 `verified=false` 無法表達「歸屬未驗證」與「引文未驗證」的差別 |
| Domain 形成 | `statement(kind=DOMAIN)` + `observation(statement_id, run_id, ref)` 一列一觀察 | `assertion(kind=DOMAIN, payload.supporting_refs=[…])` → 又回到整筆重寫 |
| 使用者確認 | `decision(CONFIRM, target)` 與 `statement.governance` 在同一交易 | 同 |
| 改口 | 新 `statement(supersedes=舊 id)` + `decision(SUPERSEDE)`；舊列 lifecycle=SUPERSEDED 保留 | 同 |
| 查「哪些 Domain 的支持來自已拒絕的 Self item」 | `JOIN observation ON …` | 掃 payload JSON |

**判斷：** 模型 II 不會丟語意，但會把語意搬進條件邏輯與 JSON 欄位，正是前次審計警告「減少程式碼不等於減少複雜度」的情況。模型 I 多幾張表，換來 schema 層驗證與可查詢的觀察。**選模型 I。**「Projection 是否持久化」的答案：不持久化，但允許**快取**（有 `computed_at`、可丟棄、不可被寫入路徑讀取）。Event 與 Observation 不同：Event 是「系統做了什麼」，Observation 是「一個陳述得到了什麼支持」；後者有外鍵、前者沒有。Outcome 是 Decision。Message 與 Job 不是基礎原語：Message 是 record 的一種，Job 是可重建性有限的工作狀態，獨立成表是務實選擇而非原語。

---

## 4. 信任與治理模型

### 4.1 七個不可合併的維度（反駁「origin + verified」）

| 維度 | 問題 | 值域 | 誰能設定 | 為何不能合併 |
|---|---|---|---|---|
| D1 歸屬（attribution） | 誰說的 | `USER` / `MODEL` / `SOURCE:<id>` | 確定性程式碼（USER 需逐字命中 `user_text`；SOURCE 需 content hash） | 「使用者說的」與「來源說的」是不同的信任契約 |
| D2 來源權威（authority） | 來源怎麼取得的 | `USER_SUPPLIED` / `PLATFORM_VERIFIED` / `MODEL_DERIVED` / `UNOFFICIAL` / `UNKNOWN`（既有 `TranscriptAuthority`） | 取得管線（已正確實作） | 只屬於 Source，不屬於陳述 |
| D3 接地（grounding） | 表示法是否忠於來源 | `QUOTE_CHECKED` / `UNVERIFIED` / `NOT_APPLICABLE` | 確定性檢查（`grounding.check_support`） | 逐字引文正確 ≠ 內容為真 |
| D4 認知狀態（epistemic） | 被支持／被挑戰／未知 | `SUPPORTED` / `CONTESTED` / `UNSUPPORTED` / `UNKNOWN` | **只能推導**（由 evidence stance 聚合） | 持久化會與證據脫節 |
| D5 治理（governance） | 人接受了嗎 | `PENDING` / `ACCEPTED` / `REJECTED` | **只有 decision 列**能改 | 接受 ≠ 真；拒絕 ≠ 假 |
| D6 生命週期（lifecycle） | 還算數嗎 | `ACTIVE` / `SUPERSEDED` / `ARCHIVED` | 人（supersede）或系統（過期規則，需 decision） | 一個 ACCEPTED 的宣告可以過時 |
| D7 信心（confidence） | 模型多不確定 | 0–1 或空 | 模型；**對 USER 歸屬永遠為空** | 信心不是授權 |

前次審計的 `origin+verified` 把 D1 與 D3 壓成 `verified`，把 D5 與 D6 壓成 `lifecycle`，並丟掉 D4 與 D7。現況 Sai 則是反過來：D1/D2/D3/D5/D6 散在四套詞彙（`Authority`、`ProvenanceOrigin`、`PersonalContextOrigin`+`Provenance`、`status`/`lifecycle`）裡，且 D1 由模型自標（`world_router.py:357-385`、`growth_engine.py:482-489`）。

三個指定的例子：「我喜歡簡約設計」→ D1=USER（逐字命中）、D5=ACCEPTED（本人宣告即接受）、D6=ACTIVE 但可 SUPERSEDED。網頁逐字句子 → D3=QUOTE_CHECKED、D2=UNKNOWN、D4 由其他證據決定，**不因引文正確而 SUPPORTED**。模型信心 0.95 → D7=0.95、D5 仍 PENDING。

### 4.2 允許轉換矩陣

| 轉換 | 允許的行為者／機制 | 目前實作 | 違反處 |
|---|---|---|---|
| D1 → `USER` | 逐字子字串檢查（NFKC、casefold）命中 `user_text` | **無**；模型標籤直接採信 | `world_router.py:362-378`（V） |
| D1 → `SOURCE:<id>` | content hash 存在且 D3 檢查通過 | 對話路徑有（`growth_engine.py:502-511`）；啟用來源路徑無（:485-489） | V |
| D1 → `MODEL` | 預設 | 是 | — |
| D3 → `QUOTE_CHECKED` | `check_support` 通過 | 是（對話路徑） | 啟用來源路徑缺 |
| D5 `PENDING→ACCEPTED` | 人（HTTP）+ decision 列 | HTTP 端點 → `set_status`/`confirm`；**無獨立 decision 列**，`approved_by` 是客戶端字串（`server.py:1385`） | 可稽核性弱 |
| D5 `PENDING→REJECTED` | 人 | 同上 | 同上 |
| D5 `ACCEPTED→PENDING` | **禁止**（重開是治理變更） | `ALLOWED_TRANSITIONS` 終態（`candidates.py:109-114`） | 正確 |
| D5 自動 ACCEPTED | **只允許 D1=USER 且逐字驗證通過的 SELF** | `_default_lifecycle`（`personal_context.py:85-91`）對任何 DECLARED 自動 CONFIRMED | V |
| D6 `ACTIVE→SUPERSEDED` | 人的新宣告 / revise | `update_supersede`、`revise` | 正確 |
| D6 `ACTIVE→ARCHIVED` | 人（刪除）或 reset | tombstone 列 | 正確 |
| D4 任何 | 只能由查詢推導 | 無持久化 | 正確（現況沒做，但也沒做錯） |
| D7 | 模型；USER 歸屬為空 | `confidence` 欄位存在，無約束 | 弱 |

---

## 5. 資料不變量矩陣

| # | 不變量 | 影響型別 | 目前強制路徑 | 已知違反 | schema 可強制 | 需應用邏輯 | 證偽測試 | 範圍 |
|---|---|---|---|---|---|---|---|---|
| I1 | 模型輸出不能給自己 USER 歸屬 | SELF、CONCEPT、CLAIM | 無（Self）；對話路徑的 SOURCE_GROUNDED 有 | **V**：`world_router.py:362-378`；`growth_engine.py:482-489` | 部分（CHECK `attribution='USER' ⇒ grounding='QUOTE_CHECKED'`） | 是（子字串檢查） | 假模型標 USER_STATEMENT 一句 user_text 沒有的話 → 斷言 D1≠USER | 通用 |
| I2 | 接地引文必須指向真實支持它的材料 | EVIDENCE、CLAIM | `check_support`（對話路徑） | **V**：啟用來源路徑無檢查；相關性不檢查 | 否 | 是 | 啟用來源 + 無引文的 SOURCE_GROUNDED → 斷言降級 | Knowledge |
| I3 | 已確認的決策必須可歸屬到合法行為者 | 全部受治理型別 | `approved_by` 由請求體提供 | C：任何字串皆可 | 是（decision 表 NOT NULL actor + FK） | 是（HTTP 層身份） | 送 `by=""` → 斷言拒絕 | 通用 |
| I4 | 主張可被接受而不必為真 | CLAIM、CONCEPT | 提示詞區塊文字「acceptance, not verification」 | 無 | 是（D4 不持久化即不可能寫成 TRUE） | 是 | — | Knowledge |
| I5 | 矛盾證據不得靜默覆寫既有知識 | EVIDENCE | `stance=CHALLENGES` 追加 | 無；但無矛盾偵測 | 是（relation 唯一鍵 + stance） | 是（解決流程） | 寫入 CHALLENGES → 斷言原主張 lifecycle 不變 | Knowledge |
| I6 | 修正保留歷史來源 | 全部 | append-only + `supersedes`/`revisions` | 無 | 是 | 否 | revise → 斷言舊列仍在 | 通用 |
| I7 | 重試不得產生重複的持久副作用 | 候選、signal、domain、placement、CASE | job 階段跳過；`for_run`；domain 去重 | **M**：E4a 重複候選；E3 重複 domain | 是（唯一鍵 `(workspace, run_id, kind, norm_title)`、`(ws, norm_label)`） | 是 | E4a、E3（已寫） | 通用 |
| I8 | 不完整寫入可偵測或可恢復 | 全部 | `read_jsonl_safe` 跳過 + 計數 | **M**：E4c 部分成長被收據「完成」；`search_budget` 撕裂崩潰 | 是（交易） | 是 | E4c、E2（已寫） | 通用 |
| I9 | 完成的 job 必須有持久可恢復的結果 | Job | 階段檢查點 | **M**：E4b placement 遺失 | 部分 | 是（第三階段讀事件） | E4b（已寫） | Runtime |
| I10 | 每個權威事實只有一個真相來源 | 全部 | 無 | V：job 文字 vs transcript；growth 收據 vs 候選；domain 嵌入清單 vs 觀察 | 是（正規化） | — | 比對兩處 → 斷言相等 | 通用 |
| I11 | 衍生檢視不得靜默成為權威 | universe、graph、recall | 無持久化（正確） | 無；但 `/v1/universe` 的 limit 截斷讓檢視**錯** | — | 是 | 300 筆含 150 REJECTED → 斷言 150 可見 | 通用 |
| I12 | 使用者行動不得由模型預測推斷 | Outcome、Decision | Outcome 只由 HTTP 寫 | 無 | 是（decision.actor） | 是 | — | Experience |
| I13 | 刪除與恢復必須尊重範圍 | world_reset、purge | 所有權由最早原始列決定 | C：reset 期間 worker 追加遺失 | 是（交易） | 是（暫停 worker） | reset 中併發追加 → 斷言不遺失 | Domain/Self |
| I14 | 外送行動需獨立有效的授權 | 搜尋、視覺、未來工具 | `_search_gate` + typed consent（`core.py:825-849`） | 無；但同意只在 run 的 metadata | 是（decision 表 consent_scope） | 是 | 無同意 → 斷言無 HTTP 呼叫 | Runtime |
| I15 | 一個邏輯操作的多次寫入要麼全部要麼全無 | 成長階段、turn commit、reset、outcome+CASE | **無** | **M**：E4a/b/c、E3；`record_outcome`（`core.py:1829-1841`）；`core.py:1656 vs 2042` | 是（交易） | 否 | 在第二筆寫入注入 crash → 斷言第一筆不可見或可重放 | 通用 |

**通用 vs 專屬：** I1–I3、I6–I8、I10、I11、I15 通用；I2、I4、I5 專屬 Knowledge；I9、I14 專屬 Runtime；I12 專屬 Experience；I13 專屬 Self/Domain。

---

## 6. 正典資料所有權

### 6.1 重複表示的分類

| 重複 | 位置 | 分類 | 理由 |
|---|---|---|---|
| Transcript vs CognitionJob `user_text`/`assistant_text` | `cognition_job.py:1-46`（docstring 自述）、`:224` | **REDUNDANT AUTHORITATIVE STATE**（寫入時）→ 若改為只在 enqueue 列帶文字則為 **NECESSARY HISTORICAL SNAPSHOT** | 理由是「user 訊息沒有 run_id，配對脆弱」。這是 transcript schema 的缺陷（user 訊息應帶 `turn_id`，而 `turns.py` 其實已在 user 訊息 metadata 放了 `turn_id`）。但「job 看到的文字」確實應凍結：若 transcript 被 purge 或還原，job 重跑應用原始輸入。結論：**保留一份快照（enqueue 列），刪除其後 9 次重複**。 |
| KnowledgeCandidate vs GrowthEvent `candidate_ids`/`delta` | `capabilities.py:536-550`、`growth_engine.py:338-341` | **NECESSARY TRANSACTION RECEIPT** | 它是「這一 pass 實際寫了什麼」的收據，包含部分失敗。E4c 證明它是唯一能偵測部分成長的證據。前次審計建議刪除是錯的；應**加讀者**（第三階段、對帳），並加 `partial: bool`。 |
| DomainCandidate 嵌入清單 vs 支持觀察 | `domain_candidate.py:329-368` | **DERIVED CACHE 被當成正典持久化** | 清單可由觀察列 `GROUP BY` 重建且不失真（觀察有 ref 與 kind）。這是放大的根源。 |
| Runtime Event vs Integrity Record | `stream.py:242-254`、`integrity.py` | **JUSTIFIED DENORMALIZATION** | 完整性紀錄是「預期計數」的獨立見證，ADR-030 的理由成立：沒有它無法分辨「沒事件」與「事件遺失」。 |
| 人類決策 vs 嵌入 status + `approved_by` metadata | `candidates.py:583-607`、`personal_context.py:362-385` | **REDUNDANT AUTHORITATIVE STATE（缺一半）** | 目前只有 status 欄位，沒有決策列；稽核資訊（誰、何時、為何）散在 metadata。第 13 節 D 回答「兩處誰為準」。 |
| Personal Context vs Self Model | SPEC `four_models.self_model: planned`；ADR-034 | **UNRESOLVED（設計層）** | Self Model 尚不存在；Personal Context 是它的前身。不是儲存層問題。 |
| Knowledge Concept vs `galaxy_id` vs DomainPlacement | `candidates.py:262`、`projection.py:203-225`、`domain_placement.py` | **ACCIDENTAL DUPLICATION**（galaxy）+ 正典（placement） | `galaxy_id` 從未被設定；刪除。Placement 是真正的關係。 |
| Source metadata 複製進衍生紀錄（provenance.source_refs、title、authority） | `capabilities.py:94-126`、`knowledge_basis` | **NECESSARY HISTORICAL SNAPSHOT** | 「模型當時看到的來源長什麼樣」必須凍結；來源之後可被重新取得或刪除。保留，但以 `source_id`+`content_hash` 為主鍵，複製的 title/authority 標為快照。 |
| Growth `totals()` vs 候選計數 | `growth.py:160-165` vs `candidates.list` | **DERIVED CACHE** | 重複事件列會雙重計數；改為查詢。 |
| `knowledge_basis` 存在 assistant message metadata（`post_turn_basis`）與 job | `core.py:2063-2065`、`:2087` | **JUSTIFIED DENORMALIZATION** | 重試時重建 job 需要；但同一份出現兩次是因為 job 不以 message 為來源。單一化：job 引用 message id。 |

### 6.2 提議的正典所有權地圖

| 事實 | 唯一權威紀錄 | 其他出現處的身份 |
|---|---|---|
| 使用者在某輪說了什麼 | `message(role=USER)` | job 的 enqueue 快照 = 歷史快照 |
| 某輪 Sai 答了什麼、引用了什麼 | `message(role=ASSISTANT)` + `citations` metadata | run_summary = 衍生 |
| 某 run 發生了什麼 | `event` 列 | integrity = 獨立見證；run_summary = 衍生 |
| 某陳述存在、內容、歸屬、接地 | `statement` + payload 表 | recall 區塊 = 投影 |
| 某陳述被誰接受／拒絕／取代 | `decision` 列 | `statement.governance` = 由最新 decision 推導的快取欄位（同一交易更新） |
| 某陳述得到哪些支持 | `observation` 列 | domain candidate 的計數 = 聚合 |
| 某 pass 寫了什麼 | `growth_receipt`（含 partial） | `totals()` = 聚合 |
| 某 job 進到哪 | `job` 列 | — |
| 某來源的原文 | 內容定址 blob | 任何 excerpt = 快照 |
| 使用者同意了什麼 | `decision(action=CONSENT)` | request metadata = 傳遞載體 |

---

## 7. 交易與恢復分析

### 7.1 十二個關鍵寫入工作流

符號：W = 持久寫入、M = 模型呼叫、ACK = 客戶端收到回應、✗ = 崩潰窗口的後果。

**WF1 送出訊息並得到答案**（`core.py:1993-2106`、`server.py:1181-1297`）
`W1 threads(create, 若新)` → `W2 messages(USER, 含 client_turn_id/turn_id/fingerprint)` → `W3 attachments.mark_referenced` → `W4..Wn events(request.received … context.assembled, routing)` → `M1 答案` → `W events(response.completed, run.completed)` → `W integrity(run finalized)` → `W messages(ASSISTANT)` → `W threads(touch, 失敗吞掉)` → `W jobs(enqueue)` → ACK
- 崩潰於 W2 後 M1 前：重試（同 `client_turn_id`）→ resume，不重複 user 列（`turns.find_turn` + `_run_turn(resume=)`）。✓
- 崩潰於 M1 後、`messages(ASSISTANT)` 前：**run 已 COMPLETE、integrity 已寫、答案不存在**；重試再呼叫模型（雙重花費、可能不同答案）（`core.py:1656` 早於 `:2042`）。✗ 假完成。
- 崩潰於 ASSISTANT 後、jobs 前：重放時 `_replay_turn` 以 `post_turn_basis` 補 enqueue。✓（設計過）
- 無 `client_turn_id` 的重試：全部重做。（CLI 路徑）
- 併發：兩執行緒不同 thread → `_sync_session_to_thread` 重綁 `self.session`（`core.py:1933`），`handle()` 在 `:475` 用 `self.session` 組裝 → 可能用錯歷史（C）。
- 磁碟滿：核心儲存拋 `PersistenceError` → 500 `durable:false`；但 `read_now.record`（`read_now.py:283-287`）拋原始 OSError 進回合。

**WF2 Runtime 完成與 transcript**：見 WF1 第二個窗口。修正：把 `core.run.completed` 與 integrity finalize 移到 ASSISTANT 落盤之後，或在 integrity 加 `transcript_message_id`。

**WF3 抽取並持久化 Knowledge Candidates**（`growth_engine.py:299-341`、`capabilities.py:321-351`）
`M 抽取` → `W cand_1` → `W cand_2` … → `W cand_n` → `W growth_event(delta, candidate_ids)`（在 `finally`，delta 非空才寫）→ 回傳 outcome
- 崩潰於 cand_k 後、event 前：**M（E4a）**重試 `for_run` 找不到 → 再抽取 → 候選 2→4，重複 2。
- cand_k 寫入拋例外（磁碟滿）：**M（E4c）**`grow()` 吞成 `ok=False`，`finally` 仍寫 event（delta=已寫數）→ 重試 `already_grown=True` → 部分成長永久「完成」。worker 看到 `ok=False` 會把階段標 FAILED 並重試 job，但 `from_conversation` 直接回傳 already_grown → 階段「成功」→ 缺的候選永遠不補。
- 併發：`candidates.append` 不在 `_write` RLock 內（`candidates.py:343-360`）。

**WF4 記錄 GrowthEvent**：如上；無去重（`growth.py:124`），重複列雙重計數。

**WF5 更新 CognitionJob 檢查點**（`cognition_worker.py:130-145`、`cognition_job.py:351-369`）
`W job(RUNNING)` → 階段 1 寫入 → `W job(phase growth=SUCCEEDED, summary)` → 階段 2 → `W job` → 階段 3 → `W job` → `W job(SUCCEEDED)`
- 崩潰於階段 1 的儲存寫入後、檢查點前：**M（E4b）**重跑 → `from_conversation` 回傳 `created=[]` → 檢查點摘要 `created_ids=[]` → 階段 3 讀摘要 → 0 個概念 → placement 不建。事件裡有 `candidate_ids`（E4b：1 個可用），但沒人讀。
- 每次檢查點重寫全文：70 個 job 450 列 3.65 MB（實測真實檔）。

**WF6 Domain 形成與 placement**（`domain_formation.py:108-166, 360-395`）
每個 signal × 每個匹配的 self item / knowledge ref → `W domain_candidate(整筆)`；每個 (concept, domain) → `W placement(整筆)`
- 重複處理同 run：`observation_ref` 去重 → 清單不長，但**仍追加一列**（E1：no-op 仍 +1 列、+12 KB）。
- 併發：**M（E3）**4 執行緒 × 300 → 68 行撕裂（6%）、同 label 4 個 id（`_find_by_normalized_label` 與 `_append_and_index` 之間無鎖，`domain_candidate.py:264-312`）。真實執行期是 1 worker + N HTTP 執行緒，HTTP 的 confirm/rename 與 worker 的 reinforce 可重疊，但真實資料目前 0 撕裂、0 重複 label（實測），表示窗口小但存在。
- 放大：**M（E1）**N=100/200/400/800 → 163 KB / 469 KB / 1.50 MB / 5.24 MB；N 加倍、位元組 ×3.2–3.5；末列 2.3 KB→12.1 KB。平方確認。

**WF7 強化 Personal Context**（`personal_context.py:446-480`）
`find_similar_active`（鎖內）→ `reinforce` → `W item(整筆)`；先查後寫在鎖外 → 同 WF6 的重複風險（C，未實測）。

**WF8 確認／拒絕 Knowledge**（`candidates.py:390-419`）
`W cand(status + approved_by 同一列)` → ACK。單列承載狀態與歸屬（docstring 明示理由）。✓ 崩潰於寫入前 = 未確認；寫入後 = 已確認。**沒有獨立 decision 列**，但沒有兩處不一致的問題。

**WF9 修訂／取代**：`revise`（`candidates.py:421-496`）與 `update_supersede` 皆單列追加，舊列保留。✓

**WF10 重置與還原 Personal World**（`world_reset.py:440-555`）
`快照四檔 + manifest` → `audit` → `raw_rows()×4` → `_atomic_replace×4` → `reload_from_disk×4`
- 四個 replace 之間崩潰：混合世代（文件承認）。
- worker 在 `raw_rows()` 與 replace 之間追加：遺失（C）。
- `reload_from_disk` 清空→載入無鎖：讀者短暫看到空。
- 無 fsync：斷電後 rename 過的檔可能為空（H，NTFS 通常保 metadata 順序但不保資料）。

**WF11 匯入並啟用來源**（`pipeline.py`、`workspace_store.py:135-225`）
staging 寫入（非原子，多檔）→ 人按 activate → `tmp 寫 bundle+segments` → `live→.bak`×2 → `tmp→live`×2 → 刪 `.bak` → `knowledge.reload()` → 成長（M + WF3）
- 兩個 rename 間崩潰：需手動復原 `.bak`（程式碼自註）。
- 重複啟用同 run：F15 已處理。

**WF12 記錄同意與結果**
- 同意：只在 `request.metadata["_search_consent"]` 與 research run 的 `search.consent` 欄位（`core.py:847`）；沒有獨立紀錄。崩潰於搜尋後、run 儲存前：已花錢、無紀錄（預算 `reserve` 先寫，`settle` 後寫，所以預算側有紀錄）。
- 結果：`W outcome` → 學習 → `W CASE`（`core.py:1829-1841`、`learning.py:232`）。崩潰於兩者之間：outcome 無 CASE，無人重試。✗

### 7.2 現實的耐久性保證

| 層級 | 保證 | 不保證 | Sai 現況 | 實測成本（本機 NTFS） |
|---|---|---|---|---|
| 記憶體確認 | 同行程可見 | 任何崩潰 | `SearchBudget._write` RAM 先（`search.py:222-227`） | 0 |
| Python 緩衝寫入完成 | — | 行程崩潰（緩衝未 flush） | 所有 `with open("a")` 區塊結束時 flush（CPython 關檔即 flush） | — |
| 檔案關閉 | 行程崩潰後資料在 OS 快取 | OS 崩潰、斷電 | **全部 JSONL 儲存在此層** | 0.14 ms／列 |
| 原子 rename | 單檔要麼新要麼舊 | 跨檔；rename 前內容未 fsync 則可能空檔 | settings、blobs、promote、reset | — |
| fsync | 斷電後資料在碟上 | 多檔順序 | **零處** | 0.69 ms／列（4.9×） |
| 行程崩潰恢復 | 最後一列可能撕裂 | — | `read_jsonl_safe` 跳過 ✓；`search_budget`、attachments registry ✗（E2） | — |
| OS 崩潰／斷電 | 取決於 fsync | — | 最後數列至數十列可能遺失，**可觀測**（計數） | — |
| 多行程寫入安全 | 需檔案鎖或 DB | — | 無；`threading.Lock` 只保護行程內 | — |
| 應用層交易一致性 | 多筆寫入全有全無 | — | 無 | SQLite 每列交易 0.028 ms（WAL、NORMAL）；批次 0.0014 ms |

**結論：** 檔案關閉層對「事件、訊息」夠用（遺失最後幾列可觀測且可接受）。對「成長階段、治理決策、同意、job 檢查點」不夠，因為問題不是耐久性而是**原子性**——這些操作需要多筆寫入同時可見或同時不可見，而 fsync 不解決這件事。

**提議的耐久性分級：**

| 級 | 操作 | 需求 | 機制 | 預期成本 |
|---|---|---|---|---|
| T0 | 事件、usage、route_health、heartbeat | 最後幾列可遺失，可觀測 | 現況（追加、不 fsync、撕裂安全讀） | 0.14 ms |
| T1 | 訊息、Read-Now 登記、attachments registry | 行程崩潰不遺失已 ACK 的列；撕裂安全 | 追加 + 鎖內寫入 + 撕裂安全讀（補兩個裸 `json.loads`） | 0.14 ms |
| T2 | 受治理狀態：陳述、觀察、決策、同意、job、growth 收據、outcome+CASE | **多筆寫入原子**；崩潰後無半套；重試冪等 | SQLite WAL 交易（`synchronous=NORMAL`：行程崩潰安全；斷電可能回滾到最後 checkpoint，但不會損壞） | 0.03 ms／交易 |
| T3 | 秘密（`.env.local`）、settings | 單檔原子 + 不丟 | tmp + fsync + rename | 一次性 |
| T4 | 不可變 blob、YAML bundle | 內容定址／世代替換 | 現況 | — |

---

## 8. 架構替代方案

### 8.1 四個選項的具體形態

**OPTION A — 現況**：第 2 節。控制組。

**OPTION B1 — 最小修正 JSONL**（不改 schema、不改儲存邊界）
1. Self item 歸屬驗證：`_apply_self_items` 對 `USER_STATEMENT` 做正規化子字串檢查，未命中 → INFERRED/CANDIDATE。
2. 啟用來源路徑走 `check_support`。
3. 候選冪等鍵：`KnowledgeCandidateStore.append` 以 `(owner, run_id, kind, claim_text_key(title))` 查既有，有則回傳既有列不追加。
4. 階段 3 讀 `GrowthEvent.candidate_ids`；`GrowthEvent` 加 `partial` 欄位；`from_conversation` 遇 `partial=True` 不短路。
5. 鎖範圍：`form_or_reinforce`、`record_or_reinforce`、`create_or_reinforce` 整段在 RLock 內；所有 `_append_and_index` 的檔案寫入移入鎖。
6. `_merge` 無新 ref 時不追加（no-op 消除）。
7. 兩個裸 `json.loads` 改 `read_jsonl_safe`；`.env.local` tmp+replace。
8. `core.run.completed` 移到 ASSISTANT 落盤後。
9. `record_outcome`：CASE 生成失敗時在 outcome metadata 標 `learning_pending`，啟動時補跑。
10. reset 期間 `worker.stop()`。
- 解決：I1、I2、I7（大部分）、I8（部分）、I9、I15 的 WF2/WF12。
- 不解決：放大（no-op 消除把 880 列降到約 61，但仍 O(N²)）；多筆寫入原子性（E4c 類：部分失敗後的「補齊」靠重跑模型，花錢）；跨行程；決策稽核。
- 成本：約 300–500 行；全套件守護；無遷移。

**OPTION B2 — 共用持久化基礎設施（仍是檔案）**
- `AppendLog`（組合式工具，不是基底類別）：`append(line) → offset`，鎖內寫，可選 fsync，撕裂安全讀，`compact(keep_fn)`。
- `Journal`：一個邏輯操作先寫 `journal/<op_id>.json`（意圖 + 目標檔 + 列），再逐檔追加，最後刪 journal；啟動時掃描未完成 journal 重放或回滾。
- 每個儲存保留自己的去重策略（參數），只共用寫入與讀取。
- 觀察列化（domain）、job 去全文。
- 解決：B1 全部 + 原子性（透過 journal）+ 放大 + 壓縮。
- 引入：一個自製的 WAL（journal 的冪等重放、崩潰於 journal 刪除前的雙重套用、journal 與目標檔的 fsync 順序）。這正是 SQLite 的核心，且需要自己測。
- 成本：約 1,500–2,500 行 + 大量崩潰測試；觀察列化需改 graph/reset；無資料遷移但有格式轉換（domain）。

**OPTION C — 交易基礎（混合）**
- 一個 `data/sai.db`（SQLite，WAL，`synchronous=NORMAL`，`foreign_keys=ON`）承載 T2 級資料（第 9 節 schema）。
- 檔案保留：events、integrity、messages/threads、attachments、read_now、connectors、knowledge YAML、settings、`.env.local`。
- 每個現有儲存類別保留公開介面（`append/get/list/set_status/...`），內部改 SQL；`persist_dir` 參數改 `db_path`（測試已用 `persist_dir` 注入，替換點集中）。
- 解決：B2 全部，且原子性、索引、觀察聚合、唯一鍵、跨行程由引擎提供。
- 引入：SQL schema 與遷移腳本（`PRAGMA user_version`）、一次性匯入、備份方式改變（`VACUUM INTO`）、人工檢視需 `sqlite3` CLI 或匯出器。
- 成本：約 2,000–3,000 行（大部分是替換儲存內部與匯入器）；**有資料遷移**。

**Hybrid 變體（選定）**：C 的範圍限定於受治理狀態；不把事件、訊息、blob 搬進 DB。

### 8.2 同一工作負載與失敗情境下的比較

| 情境 | A | B1 | B2 | Hybrid C |
|---|---|---|---|---|
| E4a 候選→事件間崩潰 | 重複（M） | 冪等鍵擋下 | journal 回滾 | 交易回滾 |
| E4b 事件→檢查點間崩潰 | placement 遺失（M） | 讀 candidate_ids | 同 | 同一交易，不存在此窗口 |
| E4c 部分失敗 | 永久部分（M） | `partial` 旗標 + 重跑（再花一次模型） | journal 回滾 → 重跑 | 回滾 → 重跑 |
| E3 併發同 label | 撕裂 6% + 4 重複（M） | 鎖修正 → 0 | 0 | 唯一鍵 → 0 |
| E1 放大 | O(N²)（M） | O(N) 列數但列長仍長 | 觀察列 O(N) | 觀察表 O(N) |
| WF2 假完成 | ✗ | 重排序 | 重排序 | 同一交易（message + event terminal） |
| WF12 outcome 無 CASE | ✗ | 補跑旗標 | journal | 交易 |
| 撕裂列啟動崩潰 | ✗（M） | 修 | 修 | 不存在 |
| 跨行程 | ✗ | ✗ | 檔案鎖（需加） | WAL |
| 人工可讀 | ✓ | ✓ | ✓ | 需工具／匯出 |
| 1M 列載入 | 2.2 s（M） | 同 | 同（壓縮後較小） | 不載入；點查 0.15 ms（M） |
| 解決方案自身的測試負擔 | — | 小 | **大**（journal 正確性） | 中（schema + 匯入） |
| 回滾 | — | 刪程式碼 | 刪程式碼 + 格式回轉 | 保留原 JSONL 唯讀 + 匯出器 |

**評估判斷：** B1 是任何路徑的第一步，且單獨就能關閉本審查實測的大部分缺陷。B2 與 Hybrid C 解決同一組剩餘問題（原子性、放大、跨行程），但 B2 要自己寫並驗證一個 journal。對獨力維護者，自製 journal 的生命週期維護成本高於 SQLite schema。**選 B1 → Hybrid C。**

---

## 9. 兩個最強設計的細部

### 9.1 設計甲 — B2「分層檔案帳本」（候補）

**邏輯模型：** 第 3.2 節模型 I 的三類（statement / record / decision），每類一個目錄；觀察獨立檔。

**實體儲存：**
```
data/ledger/
  statements/<kind>.jsonl        # 同 id 最後一列；kind ∈ self,concept,claim,domain,placement,pattern,proposal
  observations.jsonl             # 不可變；(statement_id, run_id, ref, support_kind, at)
  decisions.jsonl                # 不可變；(id, actor, action, target_kind, target_id, at, reason, consent_scope)
  receipts.jsonl                 # growth 收據；(run_id, candidate_ids, delta, partial)
  journal/<op_id>.json           # 進行中的多檔操作
  snapshots/<kind>.snapshot.jsonl + .offset   # compact 產物
```
**關鍵讀寫：** 讀 = snapshot + tail；寫 = journal → 逐檔 append → 刪 journal。
**失敗恢復：** 啟動掃 `journal/`：目標檔含 op_id 的列已全部存在 → 刪 journal；否則補寫缺的列（append 冪等以 op_id 判斷）。
**併發：** 每檔一個行程內鎖 + 一個 `ledger.lock` 檔案鎖（msvcrt/fcntl）供跨行程。
**查詢：** 全在記憶體 dict；觀察聚合在啟動時建索引。
**歷史來源：** 全保留（append-only）。
**人類決策：** `decisions.jsonl` 為權威；`statements` 的 governance 欄位由 journal 同一操作更新。
**複雜度引入：** journal 重放的冪等、compact 與 tail 的一致性、檔案鎖在 Windows 的行為。
**合成紀錄範例（節錄）：**
```json
{"id":"st_01","kind":"self","ws":"ws1","attribution":"USER","grounding":"QUOTE_CHECKED","governance":"ACCEPTED","lifecycle":"ACTIVE","payload":{"category":"CONSTRAINT","content":"不做大改版"},"created_run":"run_a1"}
{"id":"st_02","kind":"concept","attribution":"MODEL","grounding":"NOT_APPLICABLE","governance":"PENDING","confidence":0.6,"payload":{"title":"漸進式交付"},"created_run":"run_a1"}
{"id":"ob_01","statement_id":"st_dom_1","run_id":"run_a1","ref":"st_01","support_kind":"DURABLE_SELF_SUPPORT","at":"2026-10-18T10:00:00+08:00"}
{"id":"dc_01","actor":"user","action":"CONFIRM","target_kind":"concept","target_id":"st_02","at":"…","reason":""}
{"id":"rc_run_a1","run_id":"run_a1","candidate_ids":["st_02"],"delta":{"concepts_added":1},"partial":false}
```

### 9.2 設計乙 — Hybrid C「治理核心 SQLite + 檔案附錄」（**推薦**）

**邏輯模型：** 同模型 I；差別只在引擎。

**實體 schema（`data/sai.db`）：**
```sql
PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON; PRAGMA user_version=1;

CREATE TABLE statement (
  id            TEXT PRIMARY KEY,
  kind          TEXT NOT NULL CHECK (kind IN ('SELF','CONCEPT','RELATION','EVIDENCE','CLAIM','DOMAIN','PLACEMENT','PATTERN','PROCEDURE','PROPOSAL')),
  workspace_id  TEXT NOT NULL,
  attribution   TEXT NOT NULL CHECK (attribution IN ('USER','MODEL') OR attribution LIKE 'SOURCE:%'),
  grounding     TEXT NOT NULL CHECK (grounding IN ('QUOTE_CHECKED','UNVERIFIED','NOT_APPLICABLE')),
  governance    TEXT NOT NULL DEFAULT 'PENDING' CHECK (governance IN ('PENDING','ACCEPTED','REJECTED')),
  lifecycle     TEXT NOT NULL DEFAULT 'ACTIVE'  CHECK (lifecycle IN ('ACTIVE','SUPERSEDED','ARCHIVED')),
  confidence    REAL CHECK (confidence IS NULL OR (confidence BETWEEN 0 AND 1)),
  title         TEXT NOT NULL,
  created_run   TEXT,
  created_at    TEXT NOT NULL,
  supersedes_id TEXT REFERENCES statement(id),
  idem_key      TEXT,                                   -- (workspace, run, kind, normalized title)
  CHECK (attribution <> 'USER' OR grounding = 'QUOTE_CHECKED'),          -- I1
  CHECK (attribution <> 'USER' OR confidence IS NULL),                   -- D7
  CHECK (attribution <> 'MODEL' OR governance <> 'ACCEPTED' OR kind = 'SELF' OR 1=1) -- 由 trigger 強制：ACCEPTED 需 decision
);
CREATE UNIQUE INDEX ux_statement_idem ON statement(idem_key) WHERE idem_key IS NOT NULL;   -- I7
CREATE UNIQUE INDEX ux_domain_label ON statement(workspace_id, title) WHERE kind='DOMAIN' AND lifecycle='ACTIVE';

CREATE TABLE self_item   (statement_id TEXT PRIMARY KEY REFERENCES statement(id), category TEXT NOT NULL CHECK (category IN ('PROFILE','PREFERENCE','VALUE','GOAL','PROJECT','CONSTRAINT','LANGUAGE','INTEREST')), content TEXT NOT NULL);
CREATE TABLE concept     (statement_id TEXT PRIMARY KEY REFERENCES statement(id), description TEXT, aliases TEXT /*json*/);
CREATE TABLE claim       (statement_id TEXT PRIMARY KEY REFERENCES statement(id), statement_text TEXT NOT NULL, research_run_id TEXT NOT NULL, support_quote TEXT, evidence_status TEXT NOT NULL);
CREATE TABLE placement   (statement_id TEXT PRIMARY KEY REFERENCES statement(id), knowledge_id TEXT NOT NULL REFERENCES statement(id), domain_id TEXT NOT NULL REFERENCES statement(id), UNIQUE(knowledge_id, domain_id));
CREATE TABLE memory_rec  (statement_id TEXT PRIMARY KEY REFERENCES statement(id), content TEXT NOT NULL, source_run_ids TEXT /*json*/);

CREATE TABLE source (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, authority TEXT NOT NULL,
  content_hash TEXT NOT NULL, locator TEXT, acquired_at TEXT NOT NULL, workspace_id TEXT NOT NULL, blob_path TEXT
);
CREATE TABLE relation (
  id TEXT PRIMARY KEY, from_id TEXT NOT NULL REFERENCES statement(id), to_id TEXT NOT NULL,   -- to_id 可為 statement 或 source
  type TEXT NOT NULL CHECK (type IN ('SUPPORTS','CHALLENGES','RELATED_TO','DERIVED_FROM','MENTIONS')),
  quote TEXT, created_run TEXT, created_at TEXT NOT NULL, UNIQUE(from_id, to_id, type, created_run)
);
CREATE TABLE observation (
  id INTEGER PRIMARY KEY, statement_id TEXT NOT NULL REFERENCES statement(id),
  run_id TEXT, ref TEXT NOT NULL, support_kind TEXT NOT NULL, at TEXT NOT NULL,
  UNIQUE(statement_id, ref)                                               -- 重複觀察不增列
);
CREATE INDEX ix_obs_stmt ON observation(statement_id);
CREATE TABLE decision (
  id TEXT PRIMARY KEY, actor TEXT NOT NULL CHECK (length(actor) > 0),
  action TEXT NOT NULL CHECK (action IN ('CONFIRM','REJECT','SUPERSEDE','ARCHIVE','CONSENT','OUTCOME','RESET','RESTORE','ATTACH','DETACH','RENAME')),
  target_kind TEXT NOT NULL, target_id TEXT NOT NULL, at TEXT NOT NULL, reason TEXT,
  consent_scope TEXT /*json: provider, egress_host, max_calls, run_id*/, payload TEXT /*json: outcome fields*/
);
CREATE INDEX ix_decision_target ON decision(target_kind, target_id, at);
CREATE TABLE growth_receipt (
  run_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, origin TEXT NOT NULL, reference TEXT,
  candidate_ids TEXT NOT NULL /*json*/, delta TEXT NOT NULL /*json*/, partial INTEGER NOT NULL DEFAULT 0, recorded_at TEXT NOT NULL
);
CREATE TABLE job (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL UNIQUE, thread_id TEXT NOT NULL, workspace_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('PENDING','RUNNING','SUCCEEDED','FAILED')),
  attempt INTEGER NOT NULL DEFAULT 0, phases TEXT NOT NULL /*json*/, input_snapshot TEXT NOT NULL /*json: user/assistant/basis，一次*/,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, error TEXT
);
CREATE INDEX ix_job_pending ON job(workspace_id, status, created_at);

-- I3/I5：ACCEPTED 必須有 decision；由 trigger 強制
CREATE TRIGGER trg_accept_needs_decision BEFORE UPDATE OF governance ON statement
WHEN NEW.governance = 'ACCEPTED' AND NEW.kind <> 'SELF'
BEGIN
  SELECT RAISE(ABORT, 'ACCEPTED requires a CONFIRM decision in the same transaction')
  WHERE NOT EXISTS (SELECT 1 FROM decision WHERE target_id = NEW.id AND action = 'CONFIRM');
END;
```
（`statement` 的第三個 CHECK 以 trigger 取代，表中僅示意。）

**保留在檔案的附錄：** `events/runtime/*.jsonl`（T0）、`events/runtime-integrity/*.jsonl`（T0，但 finalize 改在 ASSISTANT 落盤後）、`conversations/*.jsonl`（T1）、`attachments/`、`connectors/`、`knowledge/workspace/*.yaml`、`settings/*.json`、`.env.local`（T3）。

**合成紀錄（示範 11 種情境）：**
```
-- 使用者宣告（逐字命中）
statement(st_s1, SELF, ws1, USER, QUOTE_CHECKED, ACCEPTED, ACTIVE, NULL, '不做大改版', run_a1)
self_item(st_s1, CONSTRAINT, '這個專案不做大改版，只做漸進式')
-- 模型推論（未命中 → MODEL, PENDING）
statement(st_s2, SELF, ws1, MODEL, NOT_APPLICABLE, PENDING, ACTIVE, 0.6, '偏好深色介面', run_a1)
-- 外部來源主張（有引文）
source(src_1, web, UNKNOWN, sha256:…, https://example.test/p, …, ws1, blob/…)
statement(st_c1, CLAIM, ws1, 'SOURCE:src_1', QUOTE_CHECKED, PENDING, ACTIVE, NULL, '範例主張', run_b1)
relation(rl_1, st_c1, src_1, SUPPORTS, quote='原文逐字句', run_b1)
-- 引文正確但內容可被挑戰
relation(rl_2, st_c1, src_2, CHALLENGES, quote='另一來源逐字句', run_b2)   -- D4 查詢結果 = CONTESTED
-- 人類確認
decision(dc_1, 'user', CONFIRM, CLAIM, st_c1, …, reason='我讀過原文')   + UPDATE statement SET governance='ACCEPTED' WHERE id='st_c1'   -- 同一交易
-- 取代
statement(st_s3, SELF, …, USER, QUOTE_CHECKED, ACCEPTED, ACTIVE, …, supersedes_id='st_s1')
UPDATE statement SET lifecycle='SUPERSEDED' WHERE id='st_s1';  decision(dc_2, 'user', SUPERSEDE, SELF, st_s1)
-- 成長收據
growth_receipt(run_b1, ws1, CONVERSATION, thread_1, '["st_c1"]', '{"concepts_added":0,"claims":1}', 0)
-- 恢復的 job（階段 growth 已成功，world 重跑）
job(job_1, run_b1, thread_1, ws1, PENDING, 1, '{"growth":{"status":"SUCCEEDED"},"world":{"status":"FAILED"}}', '{"user":"…","assistant":"…","basis":[…]}')
-- 學到的經驗
statement(st_p1, PATTERN, ws1, MODEL, NOT_APPLICABLE, PENDING, ACTIVE, 0.55, '拒絕 broad、擁抱 incremental')
observation(…, st_p1, run_x, 'case:st_case1', DURABLE_SELF_SUPPORT) ; observation(…, st_p1, run_y, 'case:st_case2', …)
-- 授權的未來工具行動
decision(dc_9, 'user', CONSENT, TOOL, 'tool:calendar.write', …, consent_scope='{"run_id":"run_z","scope":"one_event","expires":"…"}')
```

**關鍵工作流在設計乙中的樣子：**
- 知識採納：`BEGIN; INSERT statement(idem_key=…) ON CONFLICT DO NOTHING; INSERT concept; INSERT relation…; INSERT growth_receipt; COMMIT`。崩潰任一點 = 全無；重試從頭，模型再呼叫一次（可接受；或先寫 `job.phases.growth.proposal` 快取模型輸出，重試不再呼叫）。
- 重複觀察：`INSERT observation … ON CONFLICT(statement_id, ref) DO NOTHING` → 0 列、0 位元組。
- 人類確認：一個交易寫 decision + 更新 governance；trigger 保證不可能只有一邊。
- 修正：新 statement + `supersedes_id` + decision，同交易。
- 崩潰恢復：WAL 自動；job 以 `status='RUNNING' AND updated_at < process_start` 回 PENDING（既有邏輯）。
- 併發寫入：SQLite 序列化寫入；HTTP 與 worker 各自連線；`busy_timeout=5000`。
- 背景重試：job 階段 = 交易；`growth_receipt.partial` 不再可能（交易內要麼全有）。
- 跨實體更新（reset）：`BEGIN; DELETE/UPDATE lifecycle='ARCHIVED' … WHERE created_after=…; INSERT decision(RESET); COMMIT`；快照 = `VACUUM INTO 'world_snapshots/<id>.db'`。

**相容性對應（現有型別 → 設計乙）：**

| 現有型別 | 對應 | 等級 |
|---|---|---|
| PersonalContextItem | `statement(kind=SELF)` + `self_item`；`origin=DECLARED` → `attribution=USER` **但 grounding 未知** | **需額外中繼資料**：歷史列無法回填 QUOTE_CHECKED；匯入時標 `UNVERIFIED` 並保留 `governance=ACCEPTED`（不回溯懲罰），UI 顯示「未核驗」 |
| KnowledgeCandidate（CONCEPT/RELATION/EVIDENCE/REINFORCEMENT） | statement + concept / relation | 無損（REINFORCEMENT → observation） |
| KnowledgeCandidate（CLAIM） | statement + claim + relation(quote) | 無損 |
| KnowledgeCandidate（GALAXY_PROMOTION） | 不遷移 | **不可安全遷移**（死型別；保留原檔） |
| GrowthEvent | growth_receipt | 無損（`partial` 回填 0） |
| DomainSignal | observation（ref=`signal:<label>`）+ 計數衍生 | 衍生對應 |
| DomainCandidate | statement(kind=DOMAIN) + 展開 `observation_refs` 為 observation 列 | 衍生對應（**歷史的 880 列折疊為 1 + 61**；中間狀態不保留，但 `supporting_*` 清單的最終內容無損） |
| DomainPlacement | statement(PLACEMENT) + placement + observation | 衍生對應 |
| MemoryRecord CASE | statement(kind=CASE?)：CASE 是快照 → 建議 `memory_rec` 但 `governance` 固定 ACCEPTED、不可改 | 無損 |
| MemoryRecord PATTERN/PROCEDURE | statement(PATTERN/PROCEDURE) + memory_rec | 無損 |
| OutcomeRecord | decision(action=OUTCOME, payload) | 無損 |
| CognitionJob | job（文字只留 enqueue 時的 input_snapshot） | 無損（中間 9 列丟棄，是重複） |
| SelfReview / Proposal | statement(PROPOSAL) + decision | 無損 |
| ResearchRun | 保留 JSONL（run 是事件性的）；CLAIM 已在 statement | 不遷移 |
| 嵌入的 `approved_by/at`、`rejected_by/at`、`confirmed_by` | decision 列回填 | **模糊對應**：歷史的 `by` 是客戶端字串，匯入為 `actor='legacy:<value>'` |
| `galaxy_id`、`OBSERVED` 狀態、`Concept.domains` | 丟棄 | 死欄位 |

### 9.3 兩設計的比較結論
設計甲把 SQLite 的四個核心功能（原子性、唯一鍵、索引、跨行程）各寫一次自製版本；設計乙把它們交給一個 30 年的引擎，代價是人工可讀性與一次遷移。對獨力維護者，設計乙的**長期**維護面積較小；設計甲的**短期**風險較小。本審查選乙，但要求以 strangler 進入（第 11 節）。

---

## 10. 證據與證偽

### 10.1 實測（M）與預測（P）分開列

| 實驗 | 問題 | 夾具與隔離 | 自變數 | 實測結果 | 對各假說的影響 |
|---|---|---|---|---|---|
| E1 重複強化 | 寫入是否平方成長 | `DomainCandidateStore(persist_dir=scratch)`，合成觀察，`SAI_ROOT=scratchpad` | N=100/200/400/800 | 163 KB / 469 KB / 1.50 MB / 5.24 MB；末列 2.3→12.1 KB；no-op 觀察仍 +1 列 +12 KB；載入 0.06 s@800 | 推翻「A 可接受」；支持「觀察列化」或「交易內 UPSERT」 |
| E2 撕裂列 | 重啟是否安全 | 在合成 JSONL 末尾寫半個多位元組字元 | 儲存種類 | `DomainCandidateStore`：1 列載入、1 列跳過、計數正確；`SearchBudget`：**`JSONDecodeError` 於建構** | 支持 B1 第 7 項；證明「共用讀取器」並未共用到所有儲存 |
| E3 併發寫入 | 同 label 四執行緒 | 4 執行緒 × 300 次 `form_or_reinforce` | 執行緒數 | 1112 行、68 撕裂（6.1%）、同 label **4 個 id**、重載後單一 id 的觀察數 300（其他三個 id 各自 ~300） | 推翻「dict 鎖足夠」；支持 B1 第 5 項或唯一鍵 |
| E4a 候選→事件崩潰 | 重試是否重複 | `GrowthService` + FakeRouter（固定 JSON 提案）；`GrowthEventStore.append` 拋 BaseException 一次 | 崩潰點 | 崩潰後 2 筆；重試 `ran=True, already_grown=False`；最終 4 列、2 個標題、**重複 2**；模型呼叫 2 次 | 證實 SAI-AUDIT-003a |
| E4b 事件→檢查點崩潰 | 第三階段看到什麼 | 同一 run_id 連續兩次 `from_conversation` | — | 第一次 created=1；第二次 `created=[]`、`already_grown=True`；事件 `candidate_ids`=1 可用 | 證實 SAI-AUDIT-003b；證明資料在、讀者缺 |
| E4c 部分套用失敗 | 收據語意 | 第二筆 `candidates.append` 拋 OSError | — | `ok=False`、寫入 1 筆、**事件已寫 delta=1**、重試 `already_grown=True, ran=False` | **新發現**：收據讓冪等成立、完整性失敗；推翻「刪收據」，支持「收據加 partial」 |
| E5 耐久成本 | 各層代價 | 2000 次追加 / 300 次 fsync / SQLite 2000 交易 | 機制 | 追加 0.143 ms；鎖+追加 0.140 ms；fsync 0.687 ms；SQLite 每列交易 0.028 ms；批次 0.0014 ms | 推翻「SQLite 慢」；推翻「fsync 免費」 |
| E5 讀取延遲 | 規模門檻 | 1k/10k/100k/1M 合成列 | N | JSONL 全載 0.008/0.029/0.202/2.237 s；SQLite 批次寫 0.003/0.014/0.202/2.169 s；點查 0.05–0.15 ms；全掃 0.156 s@1M | 推翻「10 萬列門檻」：1M 列 JSONL 仍 2 s；**資料量不是決策變數** |
| 真實資料統計（唯讀） | 現況 | 列數／位元組／id 計數 | — | 10,091 列、0 壞列；domain 1592 列／4 id；jobs 450 列／70 id；0 個重複 label | 把 E3 的撕裂與重複定性為「窗口存在、尚未發生」 |

未執行（P）：遷移時間（預估 1 萬列 < 1 秒，依 E5）、OneDrive／防毒下 WAL 行為、Windows 檔案鎖（msvcrt）在 B2 的行為、斷電恢復。

### 10.2 對前次審計九項建議的逐項挑戰

**A. 一個通用 AppendStore** — 部分推翻。七種更新語意（2.1）不能用一個基底統一去重；若做，應為**組合式** `AppendLog`（只負責寫、讀、壓縮），去重策略留在各儲存。但即使如此，它只解決撕裂與鎖，不解決原子性與放大。單點失敗風險真實：一個 compact 的 bug 會同時影響所有儲存。→ 改為「B1 的局部鎖修正」或「C 的引擎」，不做通用基底。

**B. 一個通用生命週期** — 部分支持、需拆分。把 CANDIDATE/CONFIRMED/REJECTED/SUPERSEDED 放在一個欄位，混了 D5（治理）與 D6（生命週期）：一個 CONFIRMED 的宣告可以 SUPERSEDED；一個 REJECTED 的候選不會 SUPERSEDED。→ 兩個欄位，各自小 enum。

**C. origin + verified** — 推翻（第 4 節）。至少需要 D1、D3、D5、D6 四個持久欄位；D2 在 source；D4 推導；D7 選填。

**D. 獨立決策帳本的兩處不一致** — 在 JSONL 下是真問題：決策列寫了、目標 status 列寫失敗 → 誰為準？答案必須是**決策列**（它是人類行為的紀錄），status 是快取，啟動時由最新決策重算。這需要「重算」程式碼，等於又一個 journal。在 SQLite 下兩者在同一交易，問題消失。→ 決策帳本在 B2 需要重算邏輯；在 C 是免費的。這是選 C 的第二個理由。

**E. 觀察列化** — 支持方向，修正成本估計。在 JSONL 下要改：`world_graph` 聚合、`world_reset` 的 `raw_rows()` 所有權邏輯、`_merge`、`DomainCandidate` 的 `observation_count` 讀取者、UI 的 `supporting_*` 顯示。「no-op 消除 + 壓縮」能把真實檔從 1592 列降到約 61+4 列、放大從 740× 降到約 25×，但仍是 O(N²)（每列仍含全部清單）。→ B1 做 no-op 消除（便宜、立即）；真正的線性化留給 C 的 `observation` 表。

**F. 刪除 GrowthEvent 欄位** — 推翻（E4c）。`candidate_ids` 與 `delta` 是交易收據。缺的是 `partial` 旗標與讀者。

**G. Job 去全文** — 修正。前次審計說「文字從 transcript 讀」忽略了 purge／restore 會改變 transcript。正確做法：**enqueue 時凍結一份**（job 的輸入快照），之後的狀態列不再重複。這把 10× 降為 1×，又不依賴 transcript 不變。

**H. 統一斷言儲存** — 修正為「共用核心 + 分型 payload」（3.2）。純通用 JSON payload 會把 `category ∈ enum`、CLAIM 必備欄位、PLACEMENT 的雙外鍵全部推進 `if kind` 程式碼。

**I. 10 萬列門檻** — 推翻（E5）。門檻應是：「是否存在需要多筆寫入原子的邏輯操作」。Sai 在 10 列時就有（WF3）。反過來，runtime events 到 100 萬列也不需要資料庫。

### 10.3 會改變建議的證據
- 若 Owner 決定**凍結或移除 Personal World**（OQ-012），則 E1/E3/WF6 消失，Hybrid C 的必要性降到「只為 WF3 與決策稽核」，B1 + 「成長階段寫提案快取再套用」可能足夠。
- 若未來明確需要**多行程**（獨立 worker 行程、第二個工作區），B2 的檔案鎖在 Windows 上會是痛點，C 的優勢擴大。
- 若 SQLite 在 Owner 的同步資料夾／防毒環境下出現 `SQLITE_BUSY`/損壞（需實測），則退回 B2。
- 若對 82 列 Self item 的唯讀檢查顯示 100% 逐字命中 user_text，SAI-AUDIT-001 的實際影響為零，但機制修正仍應做。

### 10.4 仍為假說
- `SaiCore.handle` 的 session 重綁競態（未以併發測試重現）。
- WF7 Personal Context 的 check-then-append 重複（未實測，結構與 WF6 相同）。
- 斷電下 rename-before-fsync 的空檔（NTFS 行為依賴）。
- Hybrid C 的實際遷移與測試改動量（估 2,000–3,000 行）。

---

## 11. 安全演進策略

### 11.1 原則
- 原始 JSONL **永不刪除**；遷移後標為唯讀歸檔（`data/_archive/<date>/`）。
- 不做雙寫。切換以儲存為單位，一次一個，讀寫同時切。
- 每次切換前後做**計數與信任狀態對帳**（不讀內容）：列數、唯一 id 數、各 governance/lifecycle 計數、每 id 最新列的雜湊。
- 切換可逆：切回 = 把該儲存的 `db_path` 改回 `persist_dir`，並以匯出器把 DB 中該表的新列追加回 JSONL（匯出器是遷移的一部分，先於匯入器寫）。

### 11.2 階段

**階段 0 — 緊急正確性（B1 子集，無遷移，1–2 週）**
1. Self item 歸屬驗證（I1）。
2. 啟用來源路徑引文檢查（I2）。
3. 候選冪等鍵 + `GrowthEvent.partial` + 第三階段讀 `candidate_ids`（I7、I8、I9）。
4. `form_or_reinforce`／`record_or_reinforce`／`create_or_reinforce` 整段入鎖；檔案寫入入鎖；`_merge` no-op 不追加。
5. 兩個裸 `json.loads` → 安全讀；`.env.local` 原子寫。
6. `core.run.completed`／integrity 移到 ASSISTANT 落盤後。
7. reset 期間停 worker。
8. 崩潰注入測試（E4a/b/c、E3）進入套件。
驗收：E1 no-op 列 = 0；E3 撕裂 = 0 且 id = 1；E4a 重複 = 0；E4b placement 建立；E4c 重試補齊。

**階段 1 — 遷移基礎（不切換，2 週）**
1. 寫 `sai/ledger/schema.sql` + `migrate.py`（`user_version`）。
2. 寫匯出器（DB → 各 JSONL 格式）與匯入器（JSONL → DB），**先匯出器**。
3. 對真實資料做**影子匯入**到 scratch DB，對帳計數（唯讀）；結果只報計數。
4. 把現有儲存測試參數化：同一測試以 `persist_dir` 與 `db_path` 各跑一次。

**階段 2 — Strangler 切換（每儲存 2–4 天，共 4–6 週）**
順序由「原子性需求最高、讀者最少」開始：
1. `growth_receipt`（1 個寫者、2 個讀者）。
2. `job`（worker + HTTP enqueue）。
3. `decision`（新表；先只寫，不改既有 status 路徑）。
4. `statement/SELF`（Personal Context）：切換時 `_default_lifecycle` 改為走 I1 驗證。
5. `statement/CONCEPT,RELATION,EVIDENCE,CLAIM`（candidates）。
6. `statement/DOMAIN,PLACEMENT` + `observation`（含 reset/restore 改為交易 + `VACUUM INTO`）。
7. `memory_rec`、`decision(OUTCOME)`。
每一步：凍結寫入（停 worker、HTTP 回 503 `migrating` 數秒）→ 匯入 → 對帳 → 切 flag → 解凍。失敗 → 切回 flag，DB 表清空，原檔未動。

**階段 3 — 清理**
刪除 JSONL 版儲存類別、`persist_*` 旗標合一、`world_reset` 改為 DB 快照、刪 galaxy/死狀態。

### 11.3 可接受切換的條件
- 影子匯入對帳：列數、唯一 id、各狀態計數 100% 相符；每 id 最新內容雜湊相符。
- 階段 0 的崩潰注入測試在 DB 版全綠。
- 匯出器往返（JSONL → DB → JSONL）對真實資料產生相同的「最新列集合」（以雜湊比對）。
- Owner 授權（觸及 Personal World 與 Self item 真實資料）。
- 回滾演練一次成功。

### 11.4 與 UI／執行期契約的相容
HTTP 回應形狀不變（儲存類別介面不變）。新增欄位（`grounding`、`governance` 與 `lifecycle` 分離）以**附加**方式進入回應；UI 的 `lifecycle` 讀取者需對應表（CANDIDATE → PENDING+ACTIVE 等）。

---

## 12. 架構決策建議（DRAFT ADR，不寫入 DECISIONS.json）

**ADR-DRAFT-059 — Sai 資料基礎：治理核心交易化（Hybrid C），附錄維持檔案；先行 B1 正確性修正**

- **決策陳述：** Sai 的受治理狀態（陳述及其分型 payload、觀察、人類決策與同意、成長收據、背景 job、結果）遷入單一 SQLite 檔（WAL）；事件、整合性見證、對話 transcript、附件、Read-Now 文字、連接器快取、Workspace Knowledge YAML、設定與秘密維持檔案。遷移前先完成一組與引擎無關的正確性修正。
- **脈絡：** 本審查以合成資料重現四類缺陷（重複候選、遺失 placement、部分成長被視為完成、併發撕裂與重複 domain），全部源於「一個邏輯操作需要多筆追加而無原子性」。實測顯示資料量不是門檻（1M 列 JSONL 2.2 s），SQLite 交易成本低於現有檔案追加。ADR-010 明列 SQLite 為允許介面；`sai/memory` 已曾使用。
- **選定架構：** 第 9.2 節設計乙。七維信任模型（第 4 節）；三類原語 statement／record／decision，分型 payload 表；D4 認知狀態與投影不持久化。
- **否決的替代：** A（缺陷已實測）；B1 單獨（不解決原子性、放大、跨行程、決策稽核）；B2（自製 journal 與壓縮 = 重造引擎，單點風險，測試負擔最大）；全量 SQLite（blob、事件、YAML 無此需求，且喪失可讀性）。
- **理由：** 原子性是結構問題，應由引擎解決；唯一鍵與觸發器能把 I1、I3、I7 變成 schema 約束；觀察表線性化放大；跨行程安全免費；對獨力維護者，SQL schema 的維護面積小於自製 journal。
- **取捨：** 失去 `cat`/`grep` 直接可讀（需匯出器或 `sqlite3` CLI）；一次遷移與測試參數化成本；WAL 在同步資料夾的行為需驗證；`world_reset` 語意需重設計。
- **必要防護：** 原檔永久歸檔；匯出器先於匯入器；逐儲存切換與對帳；崩潰注入測試進入 CI；`PRAGMA user_version` 遷移；每日 `VACUUM INTO` 備份；`busy_timeout`。
- **資料遷移影響：** 歷史 Self item 的 D3 無法回填（標 UNVERIFIED、保留 ACCEPTED）；DomainCandidate 中間 880 列折疊；歷史 `approved_by` 字串匯為 `actor='legacy:<v>'`；GALAXY_PROMOTION 不遷移。
- **預期效益：** 已證：關閉 E1–E4 四類缺陷、放大 O(N²)→O(N)、啟動不載入全部狀態。推理未測：決策可稽核、矛盾可查詢、新能力 = 新 kind 而非新儲存。推測：Reflex／agent 的授權以 `decision(CONSENT)` 表達。
- **風險：** 遷移執行錯誤（緩解：影子匯入 + 對帳 + 回滾演練）；SQLite 環境問題（緩解：階段 1 實測）；schema 過早固化（緩解：payload 表可加欄位，`user_version` 遷移）。
- **逆轉條件：** 階段 1 影子匯入在真實資料上無法 100% 對帳；SQLite 在 Owner 環境出現損壞或鎖死；Owner 決定凍結 Personal World 且不需決策稽核（則停在 B1 + 提案快取）。
- **重新考慮條件：** 需要多工作區或遠端同步（可能改 Postgres/libSQL）；需要語意檢索（FTS5 先於外部向量庫）。
- **需要的 Owner 核准：** SPEC `persistence.current` 變更；ADR-010 修訂；觸及真實 Self/Domain 資料的遷移；階段 0 第 1 項對既有 CONFIRMED Self item 的讀取時標記。

---

## 五個必答問題

**Q1 能否用更少的基礎概念表示全部知識、記憶、經驗而不失語意？**
能。三類原語（陳述／不可變紀錄／決策）+ 分型 payload 表 + 七個信任維度，涵蓋現有 11 種型別（9.2 的對應表只有 GALAXY_PROMOTION 與死欄位無法對應，而它們本來就是死的）。「更少」是指**儲存機制與詞彙**更少，不是型別更少：SELF 與 CLAIM 仍是不同的 kind、不同的 payload 表、不同的治理預設（SELF 可因逐字驗證而自動 ACCEPTED；CLAIM 永遠需 decision）。最小充分模型 = 第 9.2 節 schema；再少（通用 JSON payload）會把語意搬進 `if kind`。

**Q2 Sai 需要 25 個獨立儲存，還是需要分明的領域介面共用少數可靠機制？**
後者。證明：25 個儲存裡有 9 個使用完全相同的「同 id 最後一列」語意與完全相同的 `_append_and_index` 程式碼（2.1 表）；它們之間唯一的差異是 dataclass 欄位與去重鍵。另一方面，七種更新語意確實不同，所以**不是**「一個機制」而是**四個**：T2 交易引擎（受治理狀態）、T0/T1 追加日誌（事件、訊息、登記）、T4 內容定址 blob、T3 原子單檔。領域介面（PersonalContextStore、KnowledgeCandidateStore…）保留，因為它們承載領域規則（`ALLOWED_TRANSITIONS`、`REJECTED` 不復活、CLAIM 驗證）；改變的是它們底下的機制。

**Q3 JSONL 缺乏跨儲存原子交易，在 Sai 現在的規模就已是正確性問題嗎？**
是，且與效能無關。具體交易需求：(1) 成長階段：N 筆候選 + 關係 + 收據；(2) turn 完成：ASSISTANT 訊息 + run 終止事件 + job 入列；(3) 人類確認：decision + governance；(4) outcome + CASE；(5) reset：四個儲存 + 審計；(6) Domain 強化：先查後寫。本審查在 10,091 列的規模下，以合成夾具重現 (1)(6) 的失敗（E3、E4a/b/c）；(2)(4) 由程式碼順序證明（`core.py:1656 vs 2042`；`:1829-1841`）。真實資料尚無損壞，是因為單 worker 與低流量，不是因為設計。

**Q4 遷到 SQLite 會降低長期複雜度，還是製造昂貴的新抽象層與遷移風險？**
部分遷移（Hybrid C）會降低長期複雜度：它刪除 9 份 `_append_and_index`、刪除嵌入式衍生清單、刪除 `for_run` 線性掃描、刪除「status 與決策兩處」問題、刪除自製的 stale-RUNNING 與去重邏輯中的一半，換來一個 schema 檔與一個遷移腳本。它確實新增遷移風險（有界、可對帳、可回滾）與一個工具需求（匯出器）。全量遷移則會增加複雜度（blob、事件、YAML 不需要它）。不以資料量判斷的理由見 E5：1M 列 JSONL 仍 2 秒；10 列的成長階段就需要交易。

**Q5 若我負責三年，保留、簡化、合併、替換什麼，順序為何；明確拒絕改什麼？**
- **保留（拒絕改）：** 候選／確認分離與「人類是唯一確認者」；逐字引文接地；Runtime History 與 integrity 分離；`client_turn_id` 冪等；搜尋同意閉合失敗；測試沙箱；檔案格式用於事件、訊息、blob、YAML；`Authority` 由取得方式決定。
- **第一（週 1–2，簡化）：** 階段 0 的八項正確性修正。零遷移。
- **第二（週 3–4，合併）：** 信任維度拆成 D1/D3/D5/D6 四欄（先在現有 dataclass 上加欄位、讀取回填），決策表上線（先只寫）。
- **第三（週 5–10，替換）：** Strangler 切換受治理狀態到 SQLite，順序如 11.2。
- **第四（週 11–12，刪除）：** 舊儲存類別、`persist_*` 旗標、galaxy／死狀態、job 中間列。
- **明確拒絕：** 把事件或 blob 放進 DB；引入向量庫、圖資料庫、ORM、訊息佇列；為 Reflex／agent 建新儲存（它們是新 `job.kind` 與新 `decision.action`）；在階段 0 完成前新增任何儲存或生命週期狀態。

---

## 附錄 A — 實驗腳本與原始結果
- `scratchpad/exp_store_experiments.py`（E1、E2、E3、E5）→ `scratchpad/exp_results_store.json`
- `scratchpad/exp_crash_injection.py`（E4a/b/c）→ `scratchpad/exp_results_crash.json`
- 執行方式：`SAI_ROOT=<scratchpad>/exp_root PYTHONPATH=<repo> python <script>`；全部合成資料；無網路；未觸及 `data/`。

## 附錄 B — 本報告引用的主要程式位置
`sai/runtime/world_router.py:357-385`；`sai/runtime/personal_context.py:85-91, 225-250, 362-420, 446-480`；`sai/cognition/growth_engine.py:299-341, 482-521`；`sai/cognition/capabilities.py:321-351, 536-550`；`sai/cognition/candidates.py:109-114, 294-420, 583-625`；`sai/cognition/growth.py:98-189`；`sai/runtime/cognition_worker.py:120-205`；`sai/runtime/cognition_job.py:1-46, 221-240, 300-400`；`sai/runtime/domain_candidate.py:168-430`；`sai/runtime/domain_placement.py:200-250`；`sai/runtime/domain_formation.py:108-166, 360-427`；`sai/runtime/core.py:117-379, 1656, 1800-1845, 1993-2160`；`sai/runtime/conversation.py:198-345`；`sai/runtime/stream.py:117-144, 242-254`；`sai/runtime/integrity.py:109-150`；`sai/runtime/world_reset.py:155-172, 353-555`；`sai/runtime/search.py:207-227`；`sai/runtime/read_now.py:253-340`；`sai/knowledge/workspace_store.py:76-225`；`sai/attachments/service.py:128-165`；`sai/attachments/store.py:133`；`sai/models/secrets.py:101-138`；`sai/jsonl_store.py`；`tests/test_world_001a.py:81`。

---

*嚴格唯讀審查結束。未修改程式碼、SPEC、ADR、票證或任何使用者資料。等候 Owner / Chief Architect 審閱。*
