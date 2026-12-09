# SAI-540：2026-11-22 MUST KILL 清單核對

這份清單由 `docs/reports/2026-12-09-sai-540-must-kill-check/check_list.py` 產生，不是手填的。在 repo 根目錄跑 `python docs/reports/2026-12-09-sai-540-must-kill-check/check_list.py` 會重寫這個檔案。

腳本先從 [2026-11-22 報告](2026-11-22-no-comments-run.md) 和 [notes.md](2026-11-22-no-comments-run/notes.md) 取出每一條，再讀同一個資料夾的 `entries.tsv`。每一列對到一條，寫著要搜尋的名稱和路徑。有一條沒有列，或一列對不到任何一條，腳本就 exit 1。

怎麼算一條：

- 報告「需要優先處理」和「其餘 MUST KILL」底下的每個項目符號是一條，「不一致與限制」底下指名檔案的項目符號也是一條，報告共 48 條。報告的 HOLD 一節不算，那裡是沒有查證的外部規則，原文保留，不是要刪的東西。
- notes.md 第 1 波優先清單和最後一段 blind except 的每個項目符號是一條。其他項目符號依「；」和「。」切開，從 MUST KILL 或 CHECK 起的每一句是一條，前面標了 REAL BUG、finding、lint check、risk 或 Inconsistency 的句子也是一條。記錄當時做了什麼修改的句子不算。HOLD 是保留的外部規則，不在 MUST KILL 清單裡，不算。notes.md 共 250 條。
- 同一條提到好幾個檔案或名稱時，分成好幾列，說明欄寫這一列核對哪一個。

狀態的意思：

- 已修：本工單刪除、在標出的 commit 修過，或名稱在原檔和全樹都搜尋不到，或沒有可搜尋名稱、人工核對後原因寫在說明欄。
- 還在：搜尋得到，問題還在。名稱搬到別的檔案也算還在，目前位置寫新的檔案。
- 不成立：核對後原本的說法不對，原因寫在說明欄。

搜尋只看名稱在不在，不看行為有沒有改。沒有可搜尋名稱的條目由人工核對，狀態和原因寫在說明欄。目前位置欄的 `@檔名` 指這個資料夾裡存下來的檢查輸出，例如 `npm run lint` 的 exhaustive-deps 警告。

原報告說「全部加起來大約 400 條」，那個數字包含各批回報裡逐條列出的項目。那些批次回報沒有進 repo，能核對的是報告和 notes.md 裡的 298 條，共 318 列。

統計：knip 已修 24、knip 還在 83、vulture 已修 1、vulture 還在 1、不成立 4、已修 57、還在 257。

## 清單

| ID | 來源 | 類別 | 狀態 | 目前位置 | 原條目 | 說明 |
|---|---|---|---|---|---|---|
| R01 | report:36#1 | bug | 已修 | `ui/src/features/v84/library/model.ts:219` | `ui/src/features/v84/library/model.ts:227 needs`：衝突用區域「名稱」去重，但 essence 是用區域 id 存的。兩個同名的區域，其中一個的衝突會被藏起來。 | commit b62c8e4c |
| R02 | report:37#1 | bug | 已修 | `sai/models/secrets.py:192`、`sai/models/secrets.py:196` | `sai/models/secrets.py:162 key_line`：python-dotenv 也接受 `'NAME'=value` 這種寫法，這個 regex 比對不到。刪除一把已撤銷的金鑰時，這種寫法的那一行會留下，下次載入時金鑰又回來了。 | commit b62c8e4c |
| R03 | report:38#1 | bug | 不成立 | `sai/models/errors.py:25` | `sai/models/errors.py`：DashScope 舊版的免費額度用完代碼 `Throttling.AllocationQuota` 會先命中 `throttl`，被歸類成 RATE_LIMITED。 | classify() 先比 allocationquota 再比 throttl，2026-11-22 的版本已經是這個順序；實測 `from sai.models.errors import classify; print(classify(429, 'Throttling.AllocationQuota', ''))` 輸出 `ProviderErrorCode.QUOTA_EXHAUSTED` |
| R04 | report:39#1 | bug | 已修 | — | `ui/src/features/runtime/runtimeCircuit.css`：`margin-top: -var(--sai-space-52)` 不是有效的 CSS，負號要寫成 `calc(-1 * var(...))`。 | commit b62c8e4c |
| R05 | report:40#1 | bug | 已修 | `sai/runtime/world_router.py:197` | `sai/runtime/world_router.py build_routing_prompt`：截斷 `[:MAX_INPUT_CHARS]` 在對話本身超過 4,000 字時會把對話截掉。原本的註解說「絕不截到對話」，與程式不符。 | commit b62c8e4c 把註解改成實情；對話超過 4,000 字仍會被截斷，這是設計上的上限 |
| R06 | report:41#1 | bug | 還在 | `sai/runtime/conversation.py:46`、`sai/runtime/conversation.py:269`、`sai/runtime/conversation.py:362` | `sai/runtime/conversation.py:46 ThreadStatus.DELETED`：被刪的 thread 仍會被 `all_messages` 讀到，core、library、world_links 都會用到。原註解說「nothing can reach them」，與程式不符。 | all_messages 的 docstring 現在寫明「deleted threads included」，是否該排除要產品決定 |
| R07 | report:42#1 | bug | 還在 | `sai/runtime/domain_candidate.py:424` | `sai/runtime/DomainCandidateStore.confirm`：只憑 id 確認，不檢查 workspace，跨 workspace 的隔離只在 graph 讀取時才過濾。`tests/test_world_001d.py` 的測試名稱卻寫「mutation blocked」。 |  |
| A01 | report:46#1 | assert | 已修 | — | `tests/test_living_002c.py:344`：`assert "獨" not in "" or True`。 | commit b62c8e4c |
| A02 | report:47#1 | assert | 已修 | `tests/test_living_002c.py:54`、`tests/test_living_002c.py:339`、`tests/test_living_002c.py:343` 等 5 處 | `tests/test_living_002c.py:959`：斷言一個輸入裡根本沒有的 token。 | commit b62c8e4c |
| A03 | report:48#1 | assert | 已修 | — | `tests/test_foundation_corr002.py:198`：`... != "unknown" or True`。 | commit b62c8e4c |
| A04 | report:49#1 | assert | 已修 | — | `tests/test_living_003.py:317`、`tests/test_living_004b.py:352`：結尾是 `or True`。（本列核對：test_living_003.py:317） | commit b62c8e4c |
| A05 | report:49#1 | assert | 已修 | — | `tests/test_living_003.py:317`、`tests/test_living_004b.py:352`：結尾是 `or True`。（本列核對：test_living_004b.py:352） | commit b62c8e4c |
| A06 | report:50#1 | assert | 已修 | — | `tests/test_mvp002.py:96`：條件式 assert 永遠成立；`:298` 有一段 `if False` 死碼。（本列核對：:96 條件式 assert） | commit b62c8e4c |
| A06b | report:50#1 | assert | 已修 | — | `tests/test_mvp002.py:96`：條件式 assert 永遠成立；`:298` 有一段 `if False` 死碼。（本列核對：:298 if False 死碼） | commit b62c8e4c |
| A07 | report:51#1 | assert | 已修 | `tests/test_runtime_settings_002_1.py:67`、`tests/test_runtime_settings_002_1.py:69` | `tests/test_runtime_settings_002_1.py:67`：or 的右邊在上一行已經 assert 過。 | commit b62c8e4c |
| A08 | report:52#1 | assert | 已修 | — | `tests/test_audit_corr_001.py:302`：`except Exception: return`，任何錯誤都會讓測試通過。 | commit b62c8e4c |
| S01 | report:56#1 | safety | 還在 | `sai/attachments/extract.py:275` | `sai/attachments/extract.py:274 run_pdf_worker`：在 `ThreadingHTTPServer` 行程裡用 `preexec_fn`。Python 文件說明這在多執行緒程式裡可能讓子行程在 exec 之前死結。原本被 `noqa: PLW1509` 遮住。 |  |
| S02 | report:57#1 | safety | 還在 | `sai/connectors/web/fetch.py:186` | `sai/connectors/web/fetch.py:169 SafeFetcher(backend=...)`：注入 backend 會跳過 `_GuardedBackend` 的位址檢查。 |  |
| S03 | report:58#1 | safety | 還在 | `sai/jsonl_store.py:81` | `sai/jsonl_store.py:94 read_jsonl_safe`：`read_bytes` 失敗時回傳零列、零錯誤，正好是 F05 要避免的「沒有資料」假象。 |  |
| S04 | report:59#1 | safety | 還在 | `sai/models/route_health.py:148` | `sai/models/route_health.py:130 _save`：`except Exception: pass`，寫入失敗沒有任何紀錄。 |  |
| S05 | report:60#1 | safety | 還在 | `sai/runtime/core.py:1464`、`sai/runtime/core.py:1470`、`sai/runtime/core.py:1739` 等 7 處 | `sai/runtime/core.py:1746`：`update_thread` 的 `PersistenceError` 被吞掉。 |  |
| S06 | report:61#1 | safety | 還在 | `@lint-exhaustive-deps.txt:9` | `ui/src/features/v84/SaiWorkspace.tsx:591`、`ui/src/components/Listbox.tsx:76`、`ui/src/features/sai-home/collection/ActivateConsent.tsx:62`、`ui/src/features/v84/library/LibraryScreens.tsx:1252`：effect 漏了依賴，會用到過期的 closure。原本被 `exhaustive-deps` 的抑制註解遮住，現在 lint 會出 warning。（本列核對：SaiWorkspace.tsx） |  |
| S07 | report:61#1 | safety | 還在 | `@lint-exhaustive-deps.txt:2` | `ui/src/features/v84/SaiWorkspace.tsx:591`、`ui/src/components/Listbox.tsx:76`、`ui/src/features/sai-home/collection/ActivateConsent.tsx:62`、`ui/src/features/v84/library/LibraryScreens.tsx:1252`：effect 漏了依賴，會用到過期的 closure。原本被 `exhaustive-deps` 的抑制註解遮住，現在 lint 會出 warning。（本列核對：Listbox.tsx） |  |
| S08 | report:61#1 | safety | 已修 | — | `ui/src/features/v84/SaiWorkspace.tsx:591`、`ui/src/components/Listbox.tsx:76`、`ui/src/features/sai-home/collection/ActivateConsent.tsx:62`、`ui/src/features/v84/library/LibraryScreens.tsx:1252`：effect 漏了依賴，會用到過期的 closure。原本被 `exhaustive-deps` 的抑制註解遮住，現在 lint 會出 warning。（本列核對：ActivateConsent.tsx） | 檔案已不存在，全樹也搜尋不到 |
| S09 | report:61#1 | safety | 還在 | `@lint-exhaustive-deps.txt:8` | `ui/src/features/v84/SaiWorkspace.tsx:591`、`ui/src/components/Listbox.tsx:76`、`ui/src/features/sai-home/collection/ActivateConsent.tsx:62`、`ui/src/features/v84/library/LibraryScreens.tsx:1252`：effect 漏了依賴，會用到過期的 closure。原本被 `exhaustive-deps` 的抑制註解遮住，現在 lint 會出 warning。（本列核對：LibraryScreens.tsx 的 ReorgScreen，已拆成 ReorgScreen.tsx） |  |
| S10 | report:62#1 | safety | 還在 | `@lint-exhaustive-deps.txt:1` | `ui/src/features/home/Toast.tsx:92`：`useEffect(..., [])` 透過 `sync` 讀 prop `duration`，會拿到過期的值。 |  |
| D01 | report:67#1 | dead | 已修 | — | `sai/runtime/understand.py:378 _numbers_agree`。 | 本工單刪除 |
| D02 | report:68#1 | dead | 已修 | — | `sai/runtime/context.py:349 _format_knowledge`。 | 本工單刪除 |
| D03 | report:69#1 | dead | 已修 | — | `sai/knowledge/ingestion/extract.py:11 ExtractionProvider`。 | 本工單刪除 |
| D04 | report:70#1 | dead | 已修 | — | `sai/runtime/domain_formation.py NEEDS_SHELF_REASON`。 | 本工單刪除 |
| D05 | report:71#1 | dead | 已修 | — | `sai/models/providers/openai.py DEFAULT_HIGH_MODEL`。 | 本工單刪除 |
| D06 | report:72#1 | dead | 已修 | — | `sai/models/schema.py FALLBACKABLE_ERRORS`。 | 本工單刪除 |
| D07 | report:73#1 | dead | 已修 | — | `ui/src/features/sai-home/knowledge/model.ts` 的 `claim`／`claimsOf`／`looseClaims`，永遠是空的。 | 本工單刪除 |
| D08 | report:74#1 | dead | 已修 | — | `ui/src/features/home/SaiCore.tsx`，沒有任何地方 import。 | 檔案已不存在，全樹也搜尋不到 |
| D09 | report:75#1 | dead | 已修 | — | `sai-home-next.css` 的 `.sn-spin`。 | 本工單刪除 |
| D10 | report:76#1 | dead | 已修 | — | `scripts/_backfill_history.py`，已標 DEPRECATED。 | 本工單刪除 |
| U01 | report:78#1 | dup | 還在 | `ui/src/features/home/citationText.ts:94`、`ui/src/features/home/citationText.ts:103`、`ui/src/features/home/citationText.ts:320` | `sai/runtime/citations.py code_spans` 與 `ui/src/features/home/citationText.ts`。 |  |
| U02 | report:79#1 | dup | 還在 | `sai/knowledge/library.py:662`、`sai/knowledge/library.py:829`、`sai/knowledge/library.py:834` 等 4 處 | `sai/knowledge/library.py _staging_visible` 與 `core.py staging_run_visible`。 |  |
| U03 | report:80#1 | dup | 還在 | `sai/runtime/understand.py:54`、`sai/runtime/understand.py:308`、`sai/runtime/understand.py:856` | `understand.py _HEDGE` 與 `support.py _HEDGE`，而且兩份內容已經不一致。 |  |
| U04 | report:81#1 | dup | 還在 | `sai/runtime/world_router.py:52` | `world_router.normalize` 與 `grounding.normalize`。 |  |
| U05 | report:82#1 | dup | 還在 | `ui/src/features/home/phases.ts:16`、`ui/src/features/home/phases.ts:19`、`ui/src/features/home/phases.ts:48` 等 4 處 | `ui/src/features/home/phases.ts EVENT_TO_STATE` 與 `sai/runtime/events.py`。 |  |
| U06 | report:83#1 | dup | 已修 | — | `ui/src/lib/runtimeConnection.ts deriveConnectionState` 與 `noteRuntimeUnreachable`，兩份也已經不一致。 | 本工單刪除 |
| U07 | report:84#1 | dup | 還在 | `scripts/build_docs_bundle.py:71` | `scripts/build_docs_bundle.py markdown_headings` 與 `ui/src/features/docs/headingIds.ts`。 |  |
| G01 | report:90#1 | aggregate | 還在 | `sai/attachments/extract.py:138`、`sai/attachments/extract.py:252`、`sai/attachments/extract.py:294` 等 251 處 | **blind `except Exception`。**約 100 處，應收窄成實際會丟的例外。另有 23 處是最後統一刪除 suppression 時才露出來的，位置列在 notes.md 最後一段。 |  |
| G02 | report:91#1 | aggregate | 還在 | — | **只寫在註解裡的狀態值。**例如 `status: str`，應改成 `Literal` 或 Enum。 | 原清單只寫了類別，逐條的檔案和名稱在各批回報裡，那些回報沒有進 repo |
| G03 | report:92#1 | aggregate | 還在 | — | **匿名 tuple。**應改成 NamedTuple、dataclass 或 TypedDict。 | 原清單只寫了類別，逐條的檔案和名稱在各批回報裡，那些回報沒有進 repo |
| G04 | report:93#1 | aggregate | 還在 | `sai/knowledge/archive_export.py:50`、`sai/retrieval_server.py:132`、`tests/knowledge/test_archive_export.py:335` 等 7 處 | **魔術數字。**例如 `0x00100000`、`259`、`600_000`、`10010`。 |  |
| G05 | report:94#1 | aggregate | 還在 | `sai/knowledge/auto_growth.py:175`、`sai/knowledge/library_reorg.py:377`、`sai/models/provider_settings.py:167` 等 13 處 | **名稱沒說出用途。**例如 `_write`、`_forced`、`stopSai`。 |  |
| G06 | report:95#1 | aggregate | 還在 | — | **建構後才由 SaiCore 塞進來的 `Optional[Any]` 欄位。**應改成建構參數。 | 原清單只寫了類別，逐條的檔案和名稱在各批回報裡，那些回報沒有進 repo |
| G07 | report:96#1 | aggregate | 還在 | — | **測試直接改寫私有方法或全域狀態。** | 原清單只寫了類別，逐條的檔案和名稱在各批回報裡，那些回報沒有進 repo |
| N9.1 | notes:9#1 | safety | 還在 | `sai/attachments/extract.py:275` | sai/attachments/extract.py:274 run_pdf_worker preexec_fn in a ThreadingHTTPServer process (subprocess docs: unsafe with threads, possible deadlock); was hidden by noqa PLW1509 |  |
| N10.1 | notes:10#1 | safety | 還在 | `sai/connectors/web/fetch.py:186` | sai/connectors/web/fetch.py:169 SafeFetcher(backend=...) injection skips _GuardedBackend address check |  |
| N11.1 | notes:11#1 | safety | 還在 | `sai/jsonl_store.py:81` | sai/jsonl_store.py:94 read_jsonl_safe returns zero rows on read_bytes failure (the F05 "no data" illusion) |  |
| N12.1 | notes:12#1 | shape | 還在 | `sai/docs_source.py:516` | sai/docs_source.py:531 retire_spec_section appends assuming `retired` is the last key |  |
| N13.1 | notes:13#1 | bug | 還在 | `sai/connectors/youtube/transcript.py:379` | sai/connectors/youtube/transcript.py:379 _language_hint returns zh for Japanese with kanji |  |
| N14.1 | notes:14#1 | shape | 還在 | `sai/connectors/youtube/transcript.py:587` | sai/connectors/youtube/transcript.py:640 YtDlpTranscriptProvider has no real download path |  |
| N15.1 | notes:15#1 | dup | 還在 | `sai/cognition/grounding.py:20`、`sai/cognition/grounding.py:192`、`sai/cognition/grounding.py:207` | sai/cognition/grounding.py:20 MATERIAL_BUDGET_CHARS copies read_now PROMPT_CHARS |  |
| N16.1a | notes:16#1 | except | 還在 | `sai/cognition/candidates.py:231`、`sai/cognition/candidates.py:275`、`sai/cognition/candidates.py:291` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：candidates _load_existing） |  |
| N16.1b | notes:16#1 | except | 還在 | `sai/cognition/collection.py:149`、`sai/cognition/collection.py:166` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：collection _load_existing） |  |
| N16.1c | notes:16#1 | except | 還在 | `sai/knowledge/claims.py:335` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：claims._load） |  |
| N16.1d | notes:16#1 | except | 還在 | `sai/cognition/growth.py:113`、`sai/cognition/growth.py:126` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：growth.py） |  |
| N16.1e | notes:16#1 | except | 還在 | `sai/cognition/growth_engine.py:280`、`sai/cognition/growth_engine.py:681`、`sai/cognition/growth_engine.py:739` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：growth_engine 3x） |  |
| N16.1f | notes:16#1 | except | 還在 | `sai/connectors/cache.py:155` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：cache._read_json） |  |
| N16.1g | notes:16#1 | except | 還在 | `sai/connectors/notion/client.py:356`、`sai/connectors/notion/client.py:378` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：notion client 2x） |  |
| N16.1h | notes:16#1 | except | 還在 | `sai/connectors/web/extract.py:310` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：web extract _parse） |  |
| N16.1i | notes:16#1 | except | 還在 | `sai/connectors/youtube/client.py:179`、`sai/connectors/youtube/client.py:190` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：youtube client 2x） |  |
| N16.1j | notes:16#1 | except | 還在 | `sai/connectors/youtube/gemini.py:143`、`sai/connectors/youtube/gemini.py:265` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：gemini 2x） |  |
| N16.1k | notes:16#1 | except | 還在 | `sai/connectors/youtube/transcript.py:613` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：transcript available） |  |
| N16.1l | notes:16#1 | except | 還在 | `sai/core/memory_manager/__init__.py:54` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：memory_manager.status） |  |
| N16.1m | notes:16#1 | except | 還在 | `sai/jsonl_store.py:94`、`sai/jsonl_store.py:109` | many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)（本列核對：jsonl_store:109） |  |
| N17.1 | notes:17#1 | aggregate | 還在 | — | Shape MUST KILL: ~60 renames / extract-named-predicate / Literal-or-Enum for string fields (see batch reports) | 原清單只寫了類別，逐條的檔案和名稱在各批回報裡，那些回報沒有進 repo |
| N30.1 | notes:30#1 | safety | 還在 | `sai/models/route_health.py:148` | priority MUST KILL route_health.py:130 _save swallows write failures |  |
| N30.2 | notes:30#2 | shape | 還在 | `sai/models/provider_chain.py:167` | provider_chain next_round_wait_s ignores `code`, TIMEOUT wait mismatch with route_health |  |
| N30.3 | notes:30#3 | shape | 還在 | `sai/models/providers/hermes.py:14` | hermes provider is a stub |  |
| N30.4 | notes:30#4 | dead | 已修 | — | openai DEFAULT_HIGH_MODEL dead | 本工單刪除 |
| N30.5 | notes:30#5 | except | 還在 | `sai/models/providers/anthropic.py:164`、`sai/models/providers/codex_cli.py:52`、`sai/models/providers/codex_cli.py:174` 等 7 處 | many broad excepts |  |
| N31.1 | notes:31#1 | bug | 還在 | `sai/runtime/conversation.py:46`、`sai/runtime/conversation.py:269`、`sai/runtime/conversation.py:362` | priority MUST KILL conversation.py:46 DELETED threads still read by all_messages (old comment claimed unreachable) | all_messages 的 docstring 現在寫明「deleted threads included」，是否該排除要產品決定 |
| N31.2 | notes:31#2 | dead | 已修 | — | context.py:349 _format_knowledge dead | 本工單刪除 |
| N31.3 | notes:31#3 | except | 還在 | `sai/runtime/context.py:363` | context.py:371 swallow |  |
| N31.4 | notes:31#4 | shape | 還在 | `sai/runtime/context.py:244`、`sai/runtime/context.py:455` | context.py:244 HYBRID_CATALOG_LIFT mixes score scales |  |
| N31.5 | notes:31#5 | shape | 還在 | `sai/runtime/conversation.py:270`、`sai/runtime/conversation.py:363` | conversation.py:363 same-second ordering relies on stable sort |  |
| N32.1 | notes:32#1 | safety | 還在 | `sai/runtime/core.py:1464`、`sai/runtime/core.py:1470`、`sai/runtime/core.py:1739` 等 7 處 | MUST KILL core.py:1746 PersistenceError swallowed on update_thread |  |
| N32.2 | notes:32#2 | shape | 還在 | `sai/runtime/core.py:215`、`sai/runtime/core.py:1601` | :1599 session rebind invariant |  |
| N32.3 | notes:32#3 | shape | 還在 | `sai/runtime/core.py:543` | :544 same-second ordering |  |
| N32.4 | notes:32#4 | shape | 還在 | `sai/runtime/core.py:1856` | :1854 reads private _persist |  |
| N32.5 | notes:32#5 | shape | 還在 | — | :2042 None trick to bypass early return | 沒有可搜尋的名稱：原文只寫舊行號 2042 和「None 技巧」，沒有函式名 |
| N32.6 | notes:32#6 | check | 還在 | — | Agent flags deleted no-ID safety notes near old lines 1594, 1606, 2343: check, offer encode | 沒有可搜尋的名稱：說的是當時刪掉的 no-ID 安全註記，要逐行比對 git 歷史 |
| N33.1 | notes:33#1 | bug | 已修 | `sai/models/secrets.py:192`、`sai/models/secrets.py:196` | priority MUST KILL secrets.py:162 key_line misses python-dotenv quoted key 'NAME'=v, so a revoked key line survives and the key comes back | commit b62c8e4c |
| N33.2 | notes:33#2 | dead | 已修 | — | schema FALLBACKABLE_ERRORS dead alias | 本工單刪除 |
| N33.3 | notes:33#3 | shape | 還在 | `sai/models/schema.py:55` | TRANSIENT_ERRORS unused by routing |  |
| N33.4 | notes:33#4 | dup | 還在 | `sai/models/routing.py:559` | routing _fallback_chain duplicates _seed_with_subscription |  |
| N34.1 | notes:34#1 | dup | 還在 | `sai/knowledge/library.py:662`、`sai/knowledge/library.py:829`、`sai/knowledge/library.py:834` 等 4 處 | MUST KILL library.py:815 _staging_visible duplicated in core.py:1664 |  |
| N34.2 | notes:34#2 | shape | 還在 | `sai/knowledge/library.py:149`、`sai/knowledge/library.py:815`、`sai/knowledge/library.py:816` 等 4 處 | library.py:800 owner None cached only for one case |  |
| N34.3 | notes:34#3 | shape | 還在 | `sai/knowledge/library_jobs.py:455`、`sai/knowledge/library_jobs.py:473`、`sai/knowledge/library_jobs.py:474` 等 9 處 | library_jobs.py:628 _save re-merges cancel_requested_at |  |
| N34.4 | notes:34#4 | except | 還在 | `sai/knowledge/library_jobs.py:654`、`sai/knowledge/library_jobs.py:730`、`sai/knowledge/library_jobs.py:815` | :853/:937 broad excepts |  |
| N34.5 | notes:34#5 | shape | 還在 | — | :790 stop policy table | 沒有可搜尋的名稱：原文只寫舊行號 790 和「stop policy table」，沒有名稱 |
| N34.6 | notes:34#6 | shape | 還在 | `sai/knowledge/library_reorg.py:102`、`sai/knowledge/library_reorg.py:361` | library_reorg REORG_PROMPT_HEAD exists for tests |  |
| N35.1 | notes:35#1 | dead | 已修 | — | MUST KILL ingestion/extract.py:11 ExtractionProvider unused Protocol | 本工單刪除 |
| N35.2 | notes:35#2 | except | 還在 | `sai/knowledge/ingestion/pipeline.py:260` | pipeline.py:259 broad except hides programming errors |  |
| N35.3 | notes:35#3 | shape | 已修 | — | domain_report.py:651 re-raise loses traceback | commit ac7608ad |
| N35.4 | notes:35#4 | shape | 還在 | `sai/knowledge/ingestion/collection.py:214`、`sai/knowledge/ingestion/collection.py:242`、`sai/knowledge/ingestion/collection.py:248` 等 4 處 | collection.py:235 shared cached dict mutable |  |
| N35.5 | notes:35#5 | shape | 還在 | `sai/knowledge/ingestion/collection.py:526`、`sai/knowledge/ingestion/collection.py:529`、`sai/knowledge/ingestion/collection.py:551` 等 37 處 | collection run_id positional |  |
| N36.1 | notes:36#1 | bug | 不成立 | `sai/models/errors.py:25` | finding models/errors.py: old DashScope 429 Throttling.AllocationQuota (free quota out) matches `throttl` first and is classified RATE_LIMITED (possible real bug, no code touched) | 同 R03：classify() 先比 allocationquota 再比 throttl |
| N36.2 | notes:36#2 | shape | 還在 | `sai/knowledge/validator.py:76`、`sai/knowledge/validator.py:157`、`sai/knowledge/validator.py:173` | MUST KILL validator.py dead pass branches 75/118/156/172 |  |
| N36.3 | notes:36#3 | except | 還在 | `sai/knowledge/workspace_store.py:162`、`sai/knowledge/workspace_store.py:187`、`sai/knowledge/workspace_store.py:296` 等 4 處 | workspace_store broad excepts 287/302 and duplicated atomic write |  |
| N36.4 | notes:36#4 | shape | 還在 | `sai/knowledge/research_claims.py:3`、`sai/knowledge/research_claims.py:29`、`sai/knowledge/research_claims.py:105` 等 4 處 | research_claims "candidate" compat field |  |
| N37.1 | notes:37#1 | dup | 還在 | `sai/runtime/citations.py:40` | MUST KILL citations.py:40 code_spans duplicated parser with ui citationText.ts |  |
| N37.2 | notes:37#2 | dup | 還在 | `sai/runtime/context.py:13`、`sai/runtime/context.py:551`、`sai/runtime/read_now.py:46` 等 4 處 | citations nonce fence repeated in context.py and read_now.py |  |
| N37.3 | notes:37#3 | shape | 還在 | `sai/runtime/citations.py:528` | :566 order-dependent rewrite（本列核對：舊行號 566 落在 finalize_citations 裡） |  |
| N37.4 | notes:37#4 | shape | 還在 | `sai/runtime/about_you.py:268` | about_you.py:262 prompt-injection order（本列核對：舊行號 262 的 prompt 區塊組法） |  |
| N37.5 | notes:37#5 | shape | 還在 | `sai/retrieval_server.py:45` | retrieval_server as_probability guesses logits |  |
| N37.6 | notes:37#6 | shape | 還在 | `sai/runtime/cognition_job.py:283` | cognition_job stale check via timestamp strings |  |
| N38.1 | notes:38#1 | suppression | 已修 | — | Inconsistency: b7 doctor, b12 routing, b15 core kept `# noqa: BLE001` | 全樹已搜尋不到 |
| N41.1 | notes:41#1 | dup | 還在 | `sai/runtime/self_review.py:284` | MUST KILL _create_or_update_proposal observation/text_fields computed separately, must stay in sync |  |
| N42.1 | notes:42#1 | dead | 已修 | — | MUST KILL domain_formation NEEDS_SHELF_REASON unused export | 本工單刪除 |
| N42.2 | notes:42#2 | shape | 還在 | `sai/runtime/daily.py:229` | daily RLock reentrancy unclear |  |
| N42.3 | notes:42#3 | except | 還在 | `sai/runtime/daily.py:221`、`sai/runtime/daily.py:273`、`sai/runtime/daily.py:371` 等 14 處 | ~14 blind excepts |  |
| N43.1 | notes:43#1 | shape | 還在 | `sai/runtime/essence.py:917`、`sai/runtime/essence.py:936`、`sai/runtime/essence.py:945` | MUST KILL essence.py:735 PIPELINE_VERSION manual bump (stale results if forgotten) |  |
| N43.2 | notes:43#2 | shape | 還在 | `sai/runtime/essence.py:337`、`sai/runtime/essence.py:509` | essence parse smuggles _raw |  |
| N43.3 | notes:43#3 | shape | 還在 | `sai/runtime/excerpts.py:63`、`sai/runtime/excerpts.py:76` | excerpts _LINK_RE ReDoS rationale |  |
| N43.4 | notes:43#4 | except | 還在 | `sai/runtime/essence.py:464`、`sai/runtime/essence.py:486`、`sai/runtime/essence.py:730` 等 12 處 | 10 blind excepts |  |
| N44.1 | notes:44#1 | shape | 還在 | `sai/runtime/read_now.py:585` | MUST KILL read_now.py:586 matches "503"/"429" in exception text |  |
| N44.2 | notes:44#2 | dup | 還在 | `sai/runtime/personal_context.py:353` | personal_context supersede order (create then archive) duplicated in correct/update_supersede |  |
| N44.3 | notes:44#3 | shape | 還在 | `sai/runtime/read_now.py:77`、`sai/runtime/read_now.py:139` | read_now _PASTE_INTRO fixed intro list treats unmarked pastes as the person's own words |  |
| N44.4 | notes:44#4 | shape | 還在 | `sai/runtime/read_now.py:399` | read_now _write_text eviction excludes new file by p != path |  |
| N45.1 | notes:45#1 | risk | 還在 | `sai/runtime/refine.py:830`、`sai/runtime/refine.py:1080` | risk noted: _figures_by_runs, _results, _keep_clear_sources docstrings were the only written spec |  |
| N45.2 | notes:45#2 | except | 還在 | `sai/runtime/research.py:927` | MUST KILL research.py:926 catches BaseException |  |
| N45.3 | notes:45#3 | shape | 還在 | `sai/runtime/research.py:629` | :628 matches reason-string prefix |  |
| N45.4 | notes:45#4 | shape | 還在 | `sai/runtime/research.py:932` | :931 abandoned daemon threads |  |
| N45.5 | notes:45#5 | shape | 還在 | `sai/runtime/reflex.py:287`、`sai/runtime/reflex.py:452`、`sai/runtime/reflex.py:454` | reflex _dir_ready after workspace reset |  |
| N45.6 | notes:45#6 | shape | 還在 | `sai/runtime/research.py:219`、`sai/runtime/research.py:228` | research _TWO_LABEL_SUFFIXES hand public-suffix list |  |
| N46.1 | notes:46#1 | shape | 還在 | `sai/runtime/letter.py:248` | MUST KILL letter.py:248 privacy rule (answers only in content, title goes to model) by convention |  |
| N46.2 | notes:46#2 | shape | 還在 | `sai/runtime/letter.py:257` | letter today_letter only confirmed PC changes reach prompt |  |
| N46.3 | notes:46#3 | shape | 還在 | `sai/runtime/hybrid_retriever.py:43`、`sai/runtime/hybrid_retriever.py:93` | hybrid_retriever PASSAGE_CHARS judges long passages by first 1200 chars |  |
| N46.4 | notes:46#4 | shape | 還在 | `sai/runtime/hybrid_retriever.py:126`、`sai/runtime/hybrid_retriever.py:159`、`sai/runtime/hybrid_retriever.py:228` 等 5 處 | permit(0)/permit(n) dual meaning |  |
| N46.5 | notes:46#5 | shape | 還在 | `sai/runtime/librarian.py:21`、`sai/runtime/librarian.py:57`、`sai/knowledge/library_reorg.py:102` 等 4 處 | librarian/library_reorg PROMPT_HEAD markers for tests |  |
| N47.1 | notes:47#1 | shape | 還在 | `sai/runtime/server.py:356`、`sai/runtime/server.py:652`、`sai/runtime/server.py:657` | MUST KILL :352 _LINGER_MAX_BYTES hardcoded instead of from json_body_bytes |  |
| N47.2 | notes:47#2 | shape | 還在 | `sai/runtime/server.py:716`、`sai/runtime/server.py:741` | :712 JOB_STREAM_PING_S must be < handler timeout |  |
| N47.3 | notes:47#3 | shape | 還在 | `sai/runtime/server.py:724` | :720 watch_jobs subscribe-before-replay order |  |
| N47.4 | notes:47#4 | shape | 還在 | `sai/runtime/server.py:394`、`sai/runtime/server.py:395`、`sai/runtime/server.py:404` 等 7 處 | :1790 _capture_cors smuggles flag via instance attr |  |
| N47.5 | notes:47#5 | shape | 還在 | `sai/runtime/server.py:2737`、`sai/runtime/server.py:2765` | :2752 external pokes at router._availability_cache |  |
| N47.6 | notes:47#6 | check | 還在 | `sai/runtime/server.py:262` | Check: _store_state docstring (OFF/DEGRADED values) deleted, maybe UI contract |  |
| N48.1 | notes:48#1 | shape | 還在 | `sai/runtime/core.py:621`、`sai/runtime/core.py:624`、`sai/runtime/core.py:649` 等 6 處 | MUST KILL research_service holds whole SaiCore, core calls its private _research_* steps |  |
| N48.2 | notes:48#2 | shape | 還在 | `sai/runtime/research_service.py:235`、`sai/runtime/research_service.py:253`、`sai/runtime/research_service.py:262` | _stored_receipt getter writes and swallows OSError |  |
| N48.3 | notes:48#3 | shape | 還在 | `sai/runtime/search.py:191` | search SearchBudget thread lock only (two runtimes double-reserve) |  |
| N48.4 | notes:48#4 | shape | 還在 | `sai/runtime/search.py:63`、`sai/runtime/search.py:97`、`sai/runtime/search.py:293` 等 5 處 | Brave adapter ignores time_range（本列核對：Brave adapter；全 sai/ 沒有 time_range 參數） |  |
| N48.5 | notes:48#5 | shape | 還在 | `sai/runtime/self_portrait/service.py:420` | portrait _commit ':more' digest sentinel |  |
| N52.1 | notes:52#1 | test | 還在 | `tests/knowledge/test_region_naming.py:10`、`tests/knowledge/test_region_naming.py:19`、`tests/knowledge/test_sai394_region_formation_accuracy.py:58` 等 28 處 | MUST KILL test magic numbers (sleep 1.1 for second-precision timestamps, SimQwen 9.0s, QWEN_TIMEOUT 900 x3) |  |
| N53.1 | notes:53#1 | except | 還在 | `scripts/purge_records.py:69` | MUST KILL purge_records read_rows blind except |  |
| N53.2 | notes:53#2 | test | 還在 | `scripts/ui_fixtures.py:113`、`scripts/ui_fixtures.py:115` | ui_fixtures monkeypatches clock/ids/private methods |  |
| N53.3 | notes:53#3 | shape | 還在 | `scripts/prose_check.py:31`、`scripts/prose_check.py:39`、`scripts/prose_check.py:40` 等 9 處 | prose_check regexes to split into named parts |  |
| N54.1 | notes:54#1 | test | 還在 | `tests/knowledge/test_archive_export.py:36`、`tests/knowledge/test_archive_export.py:38`、`tests/knowledge/test_archive_export.py:44` 等 359 處 | MUST KILL tests rely on side effects (list_sources warm cache), monkeypatch loaders/private resolvers, magic thresholds (0.2 measured 0.147) |  |
| N55.1 | notes:55#1 | shape | 還在 | `scripts/import_sai_domain.py:134`、`scripts/library_benchmark.py:558` | MUST KILL scripts forge UI Origin header (import_sai_domain, library_benchmark) |  |
| N55.2 | notes:55#2 | shape | 還在 | `scripts/eval_cross_region_links.py:578`、`scripts/eval_cross_region_links.py:580` | eval_cross_region pokes store._lock/_by_id |  |
| N55.3 | notes:55#3 | shape | 還在 | `scripts/eval_cross_region_links.py:699`、`scripts/eval_cross_region_links.py:710` | REJECTION_REASONS parses production error text |  |
| N55.4 | notes:55#4 | shape | 還在 | `scripts/library_benchmark.py:589` | library_benchmark exhausted() wrong when quota+cooldown mix |  |
| N55.5 | notes:55#5 | shape | 還在 | — | Pre-existing joined line library_benchmark.py:778 | 沒有可搜尋的名稱：原文只寫行號 778，現在的 778 行是不同的程式 |
| N56.1 | notes:56#1 | dead | 已修 | — | MUST KILL understand.py:378 _numbers_agree dead | 本工單刪除 |
| N56.2 | notes:56#2 | dup | 還在 | `sai/runtime/understand.py:54`、`sai/runtime/understand.py:308`、`sai/runtime/understand.py:856` 等 6 處 | understand _HEDGE duplicates support _HEDGE and disagrees |  |
| N56.3 | notes:56#3 | dup | 還在 | `sai/runtime/understand.py:563` | _content duplicated |  |
| N56.4 | notes:56#4 | shape | 還在 | `sai/runtime/turns.py:55` | turns.turn_lock stripes (different keys block each other) |  |
| N56.5 | notes:56#5 | shape | 還在 | `sai/runtime/stream.py:57`、`sai/runtime/stream.py:81`、`sai/runtime/stream.py:122` 等 5 處 | stream _job_runs unbounded |  |
| N56.6 | notes:56#6 | shape | 還在 | `sai/runtime/understand.py:758`、`sai/runtime/understand.py:759`、`sai/runtime/understand.py:773` 等 7 處 | understand _RUNNING single-process guard |  |
| N56.7 | notes:56#7 | shape | 還在 | `sai/runtime/stream.py:197` | stream emit swallows listener errors |  |
| N56.8 | notes:56#8 | risk | 還在 | `sai/runtime/support.py:42`、`sai/runtime/support.py:121` | Risk: support _NOT_NEGATION rule comments shortened, rules now only in regex |  |
| N57.1 | notes:57#1 | except | 還在 | `scripts/validate_docs.py:65`、`scripts/validate_docs.py:320`、`scripts/validate_docs.py:338` 等 8 處 | MUST KILL validate_docs 8 blind excepts |  |
| N57.2 | notes:57#2 | shape | 還在 | `sai/runtime/server.py:2259` | world_history GET /v1/world/history writes a snapshot |  |
| N57.3 | notes:57#3 | test | 還在 | `tests/conftest.py:128` | conftest env order dependency |  |
| N57.4 | notes:57#4 | test | 還在 | `tests/knowledge/test_archive_export.py:582`、`tests/knowledge/test_archive_export.py:625`、`tests/knowledge/test_archive_export.py:638` | test_archive_export _CRASH_CASES comment claimed 3 fields |  |
| N57.5 | notes:57#5 | test | 還在 | `tests/knowledge/test_archive_export.py:694` | dead branch return {} |  |
| N58.1 | notes:58#1 | except | 還在 | `scripts/diag_runtime_net_001.py:94`、`scripts/diag_runtime_net_001.py:111`、`scripts/diag_runtime_net_001.py:232` 等 11 處 | MUST KILL diag_runtime_net ::1 dead branches + BaseException catches |  |
| N58.2 | notes:58#2 | dup | 還在 | `scripts/build_docs_bundle.py:71` | build_docs_bundle markdown_headings duplicates UI headingIds.ts |  |
| N58.3 | notes:58#3 | shape | 還在 | `scripts/cleanup_test_data.py:313` | cleanup_test_data copies reset service wiring and calls store private method |  |
| N58.4 | notes:58#4 | dead | 已修 | — | _backfill_history.py deprecated script to delete | 本工單刪除 |
| N59.1 | notes:59#1 | bug | 已修 | `sai/runtime/world_router.py:197` | MUST KILL world_router build_routing_prompt truncation can cut the conversation (old comment said never) | commit b62c8e4c 把註解改成實情；對話超過 4,000 字仍會被截斷，這是設計上的上限 |
| N59.2 | notes:59#2 | dup | 還在 | `sai/runtime/world_router.py:52` | world_router.normalize duplicates grounding.normalize |  |
| N59.3 | notes:59#3 | shape | 還在 | `sai/runtime/world_reset.py:13`、`sai/runtime/world_reset.py:14`、`sai/runtime/world_reset.py:17` 等 4 處 | world_reset ownership inferred from first raw row lifecycle key |  |
| N59.4 | notes:59#4 | shape | 還在 | `sai/runtime/versions.py:24`、`sai/runtime/weekly.py:42` | versions/weekly process-only locks |  |
| N62.1 | notes:62#1 | shape | 還在 | `sai/models/providers/openai_compatible.py:80` | MUST KILL openai-compatible available() touches network once configured |  |
| N62.2 | notes:62#2 | test | 還在 | — | fake relies on call order | 沒有可搜尋的名稱：原文沒寫是哪個 fake，範圍是 tests/test_knowledge_trust* 和 test_lib_* |
| N62.3 | notes:62#3 | test | 還在 | `tests/test_lib_library_timeout_001.py:104`、`tests/test_lib_library_timeout_001.py:148` | test copies qwen timeout 60.0 |  |
| N63.1 | notes:63#1 | test | 還在 | — | MUST KILL tests rebuild store write shapes by hand | 沒有可搜尋的名稱：原文沒寫是哪些測試，範圍是 tests/test_cleanup* 到 test_domain_reflex* |
| N63.2 | notes:63#2 | test | 還在 | `tests/test_codex_sub_settings_001.py:105` | read private _login_proc |  |
| N64.1 | notes:64#1 | test | 還在 | `tests/test_living_004b1_security.py:213` | MUST KILL BaseException catch in thread helper |  |
| N64.2 | notes:64#2 | test | 還在 | `tests/test_living_004b1_security.py:198` | timing precondition in _late |  |
| N65.1 | notes:65#1 | assert | 已修 | — | MUST KILL test_living_002c.py:344 `assert ... or True` always true | commit b62c8e4c |
| N65.2 | notes:65#2 | assert | 已修 | `tests/test_living_002c.py:54`、`tests/test_living_002c.py:339`、`tests/test_living_002c.py:343` 等 5 處 | :959 asserts on a token never in input | commit b62c8e4c |
| N65.3 | notes:65#3 | test | 還在 | `tests/test_living_002a.py:271` | test_e2 matches source text |  |
| N66.1 | notes:66#1 | assert | 已修 | — | MUST KILL test_foundation_corr002.py:198 `!= "unknown" or True` always true | commit b62c8e4c |
| N66.2 | notes:66#2 | test | 還在 | `tests/test_foundation_corr001.py:279` | stats["persistent"] means requested not written |  |
| N66.3 | notes:66#3 | test | 還在 | `tests/test_audit_007.py:42`、`tests/test_living_004c_tavily.py:68`、`tests/test_provider_keys.py:39` 等 6 處 | env_local helpers mutate os.environ |  |
| N67.1 | notes:67#1 | test | 還在 | `tests/test_audit_corr_001c.py:170`、`tests/test_audit_corr_001c.py:249`、`tests/test_audit_corr_001c.py:269` | MUST KILL sleep-based race in 001c:269 |  |
| N67.2 | notes:67#2 | test | 還在 | `tests/test_audit_corr_001d.py:190`、`tests/test_audit_corr_001d.py:195`、`tests/test_audit_corr_001d.py:226` 等 4 處 | Path methods overwritten instead of monkeypatch |  |
| N67.3 | notes:67#3 | test | 還在 | `tests/test_audit_env_local_and_route_health.py:76`、`tests/test_audit_env_local_and_route_health.py:81`、`tests/test_audit_env_local_and_route_health.py:97` 等 4 處 | BaseException in threads |  |
| N68.1a | notes:68#1 | assert | 已修 | — | MUST KILL two more always-true `or True` asserts (test_living_003.py:317, test_living_004b.py:352)（本列核對：test_living_003.py:317） | commit b62c8e4c |
| N68.1b | notes:68#1 | assert | 已修 | — | MUST KILL two more always-true `or True` asserts (test_living_003.py:317, test_living_004b.py:352)（本列核對：test_living_004b.py:352） | commit b62c8e4c |
| N68.2 | notes:68#2 | test | 還在 | — | test_living_003.py:542 docstring claim not proven | 沒有可搜尋的名稱：原文只寫行號 542 的 docstring |
| N68.3 | notes:68#3 | test | 還在 | `tests/test_living_003_live_003b.py:170` | live_003b lock test sleeps instead of Barrier |  |
| N69.1 | notes:69#1 | assert | 已修 | — | MUST KILL test_audit_corr_001.py:302 except Exception returns so the test passes on any error | commit b62c8e4c |
| N69.2 | notes:69#2 | dup | 還在 | `tests/test_about_you_330.py:35`、`tests/test_about_you_330.py:52`、`tests/test_about_you_330.py:54` 等 4 處 | test_about_you_330 ALL_BLOCKS duplicated with MarkdownEditor.test.tsx |  |
| N69.3 | notes:69#3 | test | 還在 | `tests/test_audit_corr_001.py:61` | _build_core annotated -> SaiCore but returns tuple |  |
| N69.4 | notes:69#4 | suppression | 已修 | — | Kept 12 `# type: ignore` (inconsistent with b33/b35 which removed them) | 全樹已搜尋不到 |
| N73.1 | notes:73#1 | test | 還在 | `tests/test_realuse_corr_001.py:393` | MUST KILL test_realuse_corr_001.py:396 asserts on MarkdownMessage.tsx source text after stripping a comment phrase (watch when ui comments change) |  |
| N73.2 | notes:73#2 | test | 還在 | `tests/test_providers_free_tier_001.py:110`、`tests/test_status_fast_001.py:87`、`tests/test_status_fast_001.py:88` | router private _availability_cache cleared in tests |  |
| N74.1 | notes:74#1 | assert | 已修 | — | MUST KILL test_mvp002.py:96 always-true conditional assert | commit b62c8e4c |
| N74.2 | notes:74#2 | assert | 已修 | — | :298 dead `if False` branch | commit b62c8e4c |
| N74.3 | notes:74#3 | test | 還在 | `tests/test_mvp002.py:146` | :151 name says constraint always selected but asserts it is not |  |
| N74.4 | notes:74#4 | test | 還在 | `tests/test_living_004r2_source_aliases.py:306`、`tests/test_living_004r2_source_aliases.py:307`、`tests/test_living_004r2_source_aliases.py:322` 等 9 處 | invisible ZWJ/ZWNJ chars in parametrize data |  |
| N75.1 | notes:75#1 | assert | 已修 | `tests/test_runtime_settings_002_1.py:67`、`tests/test_runtime_settings_002_1.py:69` | MUST KILL test_runtime_settings_002_1.py:67 always-true or-assert | commit b62c8e4c |
| N75.2 | notes:75#2 | test | 還在 | `tests/test_providers_exit_prototype.py:150`、`tests/test_providers_exit_prototype.py:152`、`tests/test_runtime_chat_003c.py:330` 等 5 處 | OpenAICompatibleProvider takes no transport so tests replace httpx.Client globally |  |
| N75.3 | notes:75#3 | shape | 還在 | `sai/models/secrets.py:103` | load_dotenv_once hidden side effect |  |
| N76.1 | notes:76#1 | test | 還在 | `tests/knowledge/test_auto_growth.py:26`、`tests/knowledge/test_claim_source_check.py:16`、`tests/knowledge/test_document_fence.py:28` 等 193 處 | MUST KILL fixtures imported across test modules (move to conftest) |  |
| N76.2 | notes:76#2 | test | 還在 | `tests/test_sai_474_job_events.py:173` | range(1001) hardcodes max_recent+1 |  |
| N77.1 | notes:77#1 | test | 不成立 | `tests/test_mvp003.py:15`、`tests/test_mvp003.py:43`、`tests/test_mvp003.py:50` 等 8 處 | CHECK test_mvp003.py:286 run_ingestion without staging_root writes into data/knowledge/staging/ then rmtree (agent claim; verify against conftest sandbox) | conftest 把 get_sai_root() 換成暫存目錄，原報告第 137 行已核對 |
| N77.2 | notes:77#2 | test | 還在 | `tests/test_mvp004.py:195` | mvp004 0.55 copied from learning.py |  |
| N77.3 | notes:77#3 | test | 還在 | `tests/test_provider_keys.py:16`、`tests/test_provider_keys.py:39`、`tests/test_provider_keys.py:41` 等 5 處 | provider_keys isolated_env lists env vars because dotenv leaks .env.local into os.environ |  |
| N78.1 | notes:78#1 | test | 還在 | `tests/knowledge/test_archive_export.py:335`、`tests/test_runtime_chat_003b.py:159` | MUST KILL magic 259 for STILL_ACTIVE |  |
| N78.2 | notes:78#2 | test | 還在 | — | parametrize ids in comments | 沒有可搜尋的名稱：原文沒寫是哪幾個 parametrize |
| N78.3 | notes:78#3 | test | 還在 | `tests/test_runtime_chat_001_2.py:152` | shown.index as implicit assert |  |
| N79.1 | notes:79#1 | test | 已修 | — | MUST KILL test_sec_source_path_001 _serve points Knowledge at the real workspace (needs isolated copy) | _serve 已改成 _serve_isolated，在 tmp_path 底下自己建 WorkspaceKnowledgeStore |
| N79.2 | notes:79#2 | test | 還在 | — | :169 weak assert | 沒有可搜尋的名稱：原文只寫行號 169 |
| N79.3 | notes:79#3 | test | 還在 | `tests/test_terminology.py:23`、`tests/test_terminology.py:68` | test_terminology STRING_LITERAL misses multi-line template literals |  |
| N79.4 | notes:79#4 | test | 還在 | `tests/test_status_fast_001.py:1`、`tests/test_status_fast_001.py:19`、`tests/test_status_fast_001.py:56` 等 8 處 | status_fast probe race |  |
| N80.1 | notes:80#1 | test | 還在 | `scripts/ui_fixtures.py:1`、`scripts/ui_fixtures.py:581` | MUST KILL ui_fixtures.generate mutates os.environ SAI_ROOT |  |
| N80.2 | notes:80#2 | shape | 還在 | `sai/runtime/conversation.py:231` | conversation create_thread cannot take a clock |  |
| N80.3 | notes:80#3 | test | 還在 | — | weekly tests rely on UTC+8 local time | 沒有可搜尋的名稱：原文沒寫是哪個時間值 |
| N84.1 | notes:84#1 | safety | 還在 | `@lint-exhaustive-deps.txt:2` | removed `eslint-disable react-hooks/exhaustive-deps` in Listbox useClickOutside (stale closure: Select close is new each render) -> check oxlint/CI |  |
| N84.2 | notes:84#2 | safety | 還在 | `@lint-exhaustive-deps.txt:1` | MUST KILL Toast useEffect [] reads prop duration via sync (stale) |  |
| N84.3 | notes:84#3 | shape | 還在 | `ui/src/components/Toast.tsx:175`、`ui/src/components/Toast.tsx:176`、`ui/src/components/Toast.tsx:177` 等 5 處 | Toast Esc layering by DOM sniffing (ENGINE_LAYERS, ESC_FOCUS, hintFocused) |  |
| N84.4 | notes:84#4 | shape | 還在 | `ui/src/components/Input.tsx:5`、`ui/src/components/Input.tsx:14` | Input aria-invalid vs d-input on label |  |
| N84.5 | notes:84#5 | shape | 還在 | — | Listbox popover overflows right edge | 沒有可搜尋的名稱：版面溢出要看畫面，不是名稱 |
| N85.1 | notes:85#1 | bug | 還在 | `sai/runtime/domain_candidate.py:424` | MUST KILL DomainCandidateStore.confirm confirms by id without workspace check (cross-workspace isolation only at graph read; test name claims mutation blocked) |  |
| N85.2 | notes:85#2 | test | 還在 | `tests/test_world_001e2.py:398` | test_job_store_refuses_when_not_persistent checks a flag, nothing refuses |  |
| N85.3 | notes:85#3 | shape | 還在 | — | file_path()/SaiCore default stores point at real data/ regardless of persist flag (out of scope note) | 沒有可搜尋的名稱：原文說的是 file_path() 和 SaiCore 預設 store 的路徑，sai/ 裡有多個 file_path |
| N86.1 | notes:86#1 | safety | 已修 | — | removed exhaustive-deps disable in ActivateConsent (effect uses runIds, deps on joined key) -> lint check | 檔案已不存在，全樹也搜尋不到 |
| N86.2 | notes:86#2 | shape | 還在 | `ui/src/features/sai-home/highlight/HighlightStore.tsx:96` | MUST KILL HighlightStore loads at most 500 highlights and swallows errors |  |
| N86.3 | notes:86#3 | shape | 還在 | `ui/src/features/sai-home/highlight/Inspector.tsx:51` | Inspector re-appends portal each render because replica engine clears root |  |
| N86.4 | notes:86#4 | shape | 還在 | `ui/src/features/sai-home/highlight/Sticky.tsx:39` | Sticky width copies CSS calc |  |
| N87.1 | notes:87#1 | test | 還在 | `ui/e2e/dropdowns.spec.ts:132`、`ui/e2e/screens.spec.ts:74`、`ui/e2e/screens.spec.ts:129` 等 4 處 | MUST KILL app swallows clicks while star map zooms (tests retry with toPass) |  |
| N87.2 | notes:87#2 | test | 還在 | — | smoke tests mutate shared runtime and depend on order | 沒有可搜尋的名稱：原文沒寫是哪些 smoke 測試 |
| N87.3 | notes:87#3 | test | 還在 | `ui/scripts/check-citations.mjs:16` | check-citations instruments source by string replace |  |
| N88.1 | notes:88#1 | shape | 還在 | `ui/src/features/home/AssistantMessage.tsx:87` | MUST KILL AssistantMessage casts to string to compare 'ENQUEUE_FAILED' missing from CognitionJobStatus union |  |
| N88.2 | notes:88#2 | shape | 還在 | — | CitationMark checks page via Chinese title text | 沒有可搜尋的名稱：原文沒寫比對的是哪段中文標題 |
| N88.3 | notes:88#3 | shape | 還在 | `ui/src/features/dev-docs/roadmapMap.ts:50`、`ui/src/features/dev-docs/roadmapMap.ts:83`、`ui/src/features/dev-docs/roadmapMap.ts:86` 等 4 處 | roadmapMap ACROSS=1 makes math dead（本列核對：ui/src/features/dev-docs/ 是保護路徑） |  |
| N88.4 | notes:88#4 | shape | 還在 | `ui/src/features/docs/docs.css:172`、`ui/src/features/docs/docs.css:733`、`ui/src/features/docs/docs.css:734` 等 7 處 | docs.css !important over xyflow defaults |  |
| N89.1 | notes:89#1 | shape | 還在 | `ui/src/design/tokens.css:228` | MUST KILL tokens.css --sai-focus-ring wrong color in light theme (trap token) |  |
| N89.2 | notes:89#2 | shape | 還在 | `ui/src/design/components.css:293`、`ui/src/design/components.css:487`、`ui/src/design/components.css:522` | z-index literals 10010/10020 |  |
| N89.3 | notes:89#3 | shape | 還在 | `ui/src/design/components.css:467` | components.css drawer double-class specificity hack |  |
| N89.4 | notes:89#4 | shape | 還在 | `ui/src/features/dev-docs/editor.ts:24` | editor.ts empty catch now (lint check)（本列核對：ui/src/features/dev-docs/ 是保護路徑） |  |
| N90.1 | notes:90#1 | bug | 已修 | — | found real CSS bug runtimeCircuit.css `margin-top: -var(--sai-space-52)` invalid (needs calc) | commit b62c8e4c |
| N90.2 | notes:90#2 | dup | 還在 | `ui/src/features/home/phases.ts:16`、`ui/src/features/home/phases.ts:19`、`ui/src/features/home/phases.ts:48` 等 4 處 | MUST KILL phases.ts EVENT_TO_STATE copies sai/runtime/events.py |  |
| N90.3 | notes:90#3 | shape | 還在 | `ui/src/features/home/useConversation.ts:122`、`ui/src/features/home/useConversation.ts:253`、`ui/src/features/home/useConversation.ts:338` 等 6 處 | useConversation reasoning flag synced by hand |  |
| N90.4 | notes:90#4 | shape | 還在 | `ui/src/features/home/attachments/useAttachments.tsx:62`、`ui/src/features/home/attachments/useAttachments.tsx:227`、`ui/src/features/home/attachments/useAttachments.tsx:282` 等 6 處 | markSent claims every uploaded file |  |
| N90.5 | notes:90#5 | shape | 還在 | `ui/src/features/runtime/runtimeTrace.ts:17` | runtimeTrace detail stores numbers as strings |  |
| N90.6 | notes:90#6 | shape | 還在 | `ui/src/features/sai-home/chat/Feedback.tsx:4`、`ui/src/features/sai-home/chat/Feedback.tsx:28` | Feedback one request per answer |  |
| N91.1 | notes:91#1 | dup | 還在 | `ui/src/features/home/citationText.ts:94`、`ui/src/features/home/citationText.ts:103`、`ui/src/features/home/citationText.ts:320` | MUST KILL citationText duplicates runtime leak cleanup and the code_spans parser |  |
| N91.2 | notes:91#2 | shape | 還在 | `ui/src/features/home/home.css:1142`、`ui/src/features/home/home.css:1219` | home.css enforces one-popover-at-a-time with :has CSS |  |
| N91.3 | notes:91#3 | shape | 已修 | — | SaiCore halo size tied to camera frustum（本列核對：halo 在 SaiCore 元件裡；engine.js 的 halo 是另一個 shader） | 檔案已不存在，全樹也搜尋不到 |
| N91.4 | notes:91#4 | dead | 已修 | — | Out of scope: SaiCore.tsx not imported anywhere | 檔案已不存在，全樹也搜尋不到 |
| N91.5 | notes:91#5 | dead | 還在 | `ui/src/features/home/home.css:391`、`ui/src/features/home/home.css:398`、`ui/src/features/home/home.css:412` 等 58 處 | .sai-stage/.sai-presence CSS maybe dead |  |
| N91.6 | notes:91#6 | shape | 還在 | `ui/src/features/home/WhyPanel.tsx:9`、`ui/src/features/home/WhyPanel.tsx:10` | WhyPanel Esc lacks stopPropagation（本列核對：WhyPanel.tsx 裡沒有 stopPropagation；檔頭寫明 Escape 交給上層處理） |  |
| N95.1 | notes:95#1 | shape | 還在 | `ui/vite.config.ts:69`、`ui/vite.config.ts:90`、`ui/vite.config.ts:92` 等 7 處 | MUST KILL runtime port derived twice (apiLocal, apiProxy) |  |
| N95.2 | notes:95#2 | shape | 還在 | `ui/vite.config.ts:141`、`ui/vite.config.ts:155`、`ui/vite.config.ts:156` 等 6 處 | runtimeStarting boolean guard |  |
| N95.3 | notes:95#3 | shape | 還在 | `ui/vite.config.ts:223`、`ui/vite.config.ts:232`、`ui/vite.config.ts:324` | stopSai name |  |
| N96.1 | notes:96#1 | dead | 已修 | — | MUST KILL dead CSS .sn-spin/.sn-orbit | 本工單刪除 |
| N96.2 | notes:96#2 | shape | 還在 | `ui/src/features/sai-home/settings/DataSkips.tsx:10`、`ui/src/features/sai-home/settings/DataSkips.tsx:34` | DataSkips dismissed state only in localStorage |  |
| N96.3 | notes:96#3 | shape | 還在 | `ui/src/features/sai-home/settings/GoogleDriveSource.tsx:87` | Drive OAuth TTL 600_000 magic |  |
| N96.4 | notes:96#4 | shape | 還在 | — | removing a key leaves system env key (extra status call) | 沒有可搜尋的名稱：說的是刪除金鑰之後多一次 status 呼叫，沒有名稱 |
| N96.5 | notes:96#5 | shape | 還在 | `ui/src/features/sai-home/settings/sai-setup.css:444`、`ui/src/features/sai-home/settings/sai-setup.css:445` | !important over Sai Core size |  |
| N97.1 | notes:97#1 | safety | 還在 | `@lint-exhaustive-deps.txt:9` | MUST KILL SaiWorkspace.tsx:591 effect omits onThread/onGo deps (correctness) |  |
| N97.2 | notes:97#2 | shape | 還在 | `ui/src/features/v84/ConceptPanel.tsx:36`、`ui/src/features/v84/ConceptPanel.tsx:39`、`ui/src/features/v84/ConceptPanel.tsx:59` | ConceptPanel waiting can hang forever |  |
| N97.3 | notes:97#3 | shape | 還在 | `ui/src/features/v84/DataVolumeSwitch.tsx:25` | DataVolumeSwitch reloads the page |  |
| N97.4 | notes:97#4 | shape | 還在 | — | star map hold/restart state spread | 沒有可搜尋的名稱：原文說狀態分散，沒寫名稱 |
| N97.5 | notes:97#5 | shape | 已修 | — | model-picker.css legacy styles | commit 5cb00ca8 |
| N97.6 | notes:97#6 | comment | 還在 | `ui/src/features/search/GlobalSearchDialog.tsx:58`、`ui/src/features/v84/SaiWorkspace.test.tsx:521`、`ui/src/features/v84/orbState.ts:86` | Kept `shortcut:` notes (some agents deleted them, inconsistent) |  |
| N98.1 | notes:98#1 | bug | 已修 | `ui/src/features/v84/library/model.ts:219` | REAL BUG library/model.ts:227 `needs` dedupes conflicts by region name while essences key by region id (two regions with the same name hide one conflict) | commit b62c8e4c |
| N98.2 | notes:98#2 | safety | 還在 | `@lint-exhaustive-deps.txt:8` | Removed exhaustive-deps disable in LibraryScreens ReorgScreen (lint check) |  |
| N98.3 | notes:98#3 | shape | 還在 | `ui/src/features/v84/library/RefinedScreen.tsx:36`、`ui/src/features/v84/library/RefinedScreen.tsx:46`、`ui/src/features/v84/library/RefinedScreen.tsx:54` 等 7 處 | MUST KILL module-level removedRefined Map | 已搬離原檔，名稱還在 |
| N98.4 | notes:98#4 | shape | 還在 | `ui/src/features/v84/orbState.ts:26` | magic phase -2 |  |
| N98.5 | notes:98#5 | shape | 還在 | `ui/src/features/v84/orbState.ts:41`、`ui/src/features/v84/orbState.ts:42`、`ui/src/features/v84/orbState.ts:105` 等 4 處 | SEEN_JOBS/SEEN_PENDING derived from runtime caps by hand |  |
| N99.1 | notes:99#1 | dead | 已修 | — | MUST KILL knowledge/model.ts claim/claimsOf/looseClaims always empty but exported and counted | 本工單刪除 |
| N99.2 | notes:99#2 | shape | 還在 | — | concept in two domains drawn only once | 沒有可搜尋的名稱：說的是畫面行為，沒有名稱 |
| N99.3 | notes:99#3 | shape | 還在 | `ui/src/features/sai-home/highlight/useChatHighlights.tsx:125` | useChatHighlights 120ms timer races openThread scroll |  |
| N99.4 | notes:99#4 | shape | 還在 | `ui/src/features/sai-home/onboarding/FirstRun.tsx:79`、`ui/src/features/sai-home/onboarding/FirstRun.tsx:85` | FirstRun hand-rolled modal via inert |  |
| N100.1 | notes:100#1 | dup | 已修 | — | MUST KILL runtimeConnection deriveConnectionState copy of noteRuntimeUnreachable has diverged | 本工單刪除 |
| N100.2 | notes:100#2 | shape | 還在 | `ui/src/lib/runtimeApi.ts:1950` | runtimeKnowledgeSearch `limit` only slices client side |  |
| N101.1 | notes:101#1 | shape | 還在 | `ui/src/features/v84/replica/engine.js:674`、`ui/src/features/v84/replica/engine.js:675`、`ui/src/features/v84/replica/engine.js:869` | MUST KILL engine.js untyped 120KB（本列核對：檔案仍是沒有型別的 .js） |  |
| N101.2 | notes:101#2 | shape | 還在 | `ui/src/features/v84/replica/engine.js:32` | __metric returns 0 for unknown |  |
| N101.3 | notes:101#3 | dead | 還在 | `ui/src/features/v84/replica/engine.js:679` | dead branch drawTerrainV8 !d.real（本列核對：!d.real 的分支寫成 d.real ? … : 預設值） |  |
| N101.4 | notes:101#4 | shape | 還在 | `ui/src/features/v84/workspace.css:13` | workspace.css hides #mapside on phones (feature gap) |  |
| N105.1 | notes:105#1 | except | 還在 | `sai/doctor.py:54`、`sai/doctor.py:64`、`sai/doctor.py:81` 等 8 處 | sai/doctor.py:54: except Exception as exc:  # noqa: BLE001（本列核對：doctor.py:54） |  |
| N106.1 | notes:106#1 | except | 還在 | `sai/doctor.py:54`、`sai/doctor.py:64`、`sai/doctor.py:81` 等 8 處 | sai/doctor.py:64: except Exception as exc:  # noqa: BLE001（本列核對：doctor.py:64） |  |
| N107.1 | notes:107#1 | except | 還在 | `sai/doctor.py:54`、`sai/doctor.py:64`、`sai/doctor.py:81` 等 8 處 | sai/doctor.py:81: except Exception as exc:  # noqa: BLE001（本列核對：doctor.py:81） |  |
| N108.1 | notes:108#1 | except | 還在 | `sai/doctor.py:54`、`sai/doctor.py:64`、`sai/doctor.py:81` 等 8 處 | sai/doctor.py:91: except Exception as exc:  # noqa: BLE001（本列核對：doctor.py:91） |  |
| N109.1 | notes:109#1 | except | 還在 | `sai/doctor.py:54`、`sai/doctor.py:64`、`sai/doctor.py:81` 等 8 處 | sai/doctor.py:110: except Exception as exc:  # noqa: BLE001（本列核對：doctor.py:110） |  |
| N110.1 | notes:110#1 | except | 還在 | `sai/doctor.py:54`、`sai/doctor.py:64`、`sai/doctor.py:81` 等 8 處 | sai/doctor.py:129: except Exception as exc:  # noqa: BLE001（本列核對：doctor.py:129） |  |
| N111.1 | notes:111#1 | except | 還在 | `sai/doctor.py:54`、`sai/doctor.py:64`、`sai/doctor.py:81` 等 8 處 | sai/doctor.py:150: except Exception as exc:  # noqa: BLE001（本列核對：doctor.py:150） |  |
| N112.1 | notes:112#1 | except | 還在 | `sai/doctor.py:54`、`sai/doctor.py:64`、`sai/doctor.py:81` 等 8 處 | sai/doctor.py:163: except Exception as exc:  # noqa: BLE001（本列核對：doctor.py:163） |  |
| N113.1 | notes:113#1 | except | 還在 | `sai/models/routing.py:489`、`sai/models/routing.py:855`、`sai/models/routing.py:949` 等 4 處 | sai/models/routing.py:485: except Exception:  # noqa: BLE001（本列核對：routing.py:485） |  |
| N114.1 | notes:114#1 | except | 還在 | `sai/models/routing.py:489`、`sai/models/routing.py:855`、`sai/models/routing.py:949` 等 4 處 | sai/models/routing.py:847: except Exception:  # noqa: BLE001（本列核對：routing.py:847） |  |
| N115.1 | notes:115#1 | except | 還在 | `sai/models/routing.py:878`、`sai/models/routing.py:1024`、`sai/models/routing.py:1275` 等 4 處 | sai/models/routing.py:870: except Exception as exc:  # noqa: BLE001（本列核對：routing.py:870） |  |
| N116.1 | notes:116#1 | except | 還在 | `sai/models/routing.py:489`、`sai/models/routing.py:855`、`sai/models/routing.py:949` 等 4 處 | sai/models/routing.py:930: except Exception:  # noqa: BLE001（本列核對：routing.py:930） |  |
| N117.1 | notes:117#1 | except | 還在 | `sai/models/routing.py:489`、`sai/models/routing.py:855`、`sai/models/routing.py:949` 等 4 處 | sai/models/routing.py:959: except Exception:  # noqa: BLE001（本列核對：routing.py:959） |  |
| N118.1 | notes:118#1 | except | 還在 | `sai/models/routing.py:878`、`sai/models/routing.py:1024`、`sai/models/routing.py:1275` 等 4 處 | sai/models/routing.py:1005: except Exception as exc:  # noqa: BLE001（本列核對：routing.py:1005） |  |
| N119.1 | notes:119#1 | except | 還在 | `sai/models/routing.py:878`、`sai/models/routing.py:1024`、`sai/models/routing.py:1275` 等 4 處 | sai/models/routing.py:1261: except Exception as exc:  # noqa: BLE001（本列核對：routing.py:1261） |  |
| N120.1 | notes:120#1 | except | 還在 | `sai/models/routing.py:878`、`sai/models/routing.py:1024`、`sai/models/routing.py:1275` 等 4 處 | sai/models/routing.py:1311: except Exception as exc:  # noqa: BLE001（本列核對：routing.py:1311） |  |
| N121.1 | notes:121#1 | except | 還在 | `sai/models/secrets.py:99` | sai/models/secrets.py:69: except Exception:  # noqa: BLE001（本列核對：secrets.py:69） |  |
| N122.1 | notes:122#1 | except | 還在 | `sai/runtime/core.py:106`、`sai/runtime/core.py:119`、`sai/runtime/core.py:470` 等 5 處 | sai/runtime/core.py:106: except Exception:  # noqa: BLE001. Version visibility must never break startup（本列核對：core.py:106） |  |
| N123.1 | notes:123#1 | except | 還在 | `sai/runtime/core.py:106`、`sai/runtime/core.py:119`、`sai/runtime/core.py:470` 等 5 處 | sai/runtime/core.py:119: except Exception:  # noqa: BLE001（本列核對：core.py:119） |  |
| N124.1 | notes:124#1 | except | 還在 | `sai/runtime/core.py:106`、`sai/runtime/core.py:119`、`sai/runtime/core.py:470` 等 5 處 | sai/runtime/core.py:471: except Exception:  # noqa: BLE001. A damaged jobs file must not stop the runtime（本列核對：core.py:471） |  |
| N125.1 | notes:125#1 | except | 還在 | `sai/runtime/core.py:788` | sai/runtime/core.py:789: except Exception as exc:  # noqa: BLE001（本列核對：core.py:789） |  |
| N126.1 | notes:126#1 | except | 還在 | `sai/runtime/core.py:106`、`sai/runtime/core.py:119`、`sai/runtime/core.py:470` 等 5 處 | sai/runtime/core.py:1298: except Exception:  # noqa: BLE001（本列核對：core.py:1298） |  |
| N127.1 | notes:127#1 | except | 還在 | `sai/runtime/core.py:106`、`sai/runtime/core.py:119`、`sai/runtime/core.py:470` 等 5 處 | sai/runtime/core.py:1965: except Exception:  # noqa: BLE001（本列核對：core.py:1965） |  |
| L01 | report:135#1 | risk | 還在 | `sai/runtime/refine.py:830`、`sai/runtime/refine.py:1080` | **私有函式的 docstring。**照「不確定就刪」處理。少數 docstring 原本是規則唯一的書面說明，例如 `refine.py` 的 `_figures_by_runs`、`_results`、`_keep_clear_sources`，以及 `support.py` 的 `_NOT_NEGATION`。要保留這些規則，應該補測試，或者從 git 歷史還原。（本列核對：refine.py 的 _results 和 _keep_clear_sources；第三個 _figures_by_runs 全樹已搜尋不到） |  |
| L02 | report:135#1 | risk | 還在 | `sai/runtime/support.py:42`、`sai/runtime/support.py:121` | **私有函式的 docstring。**照「不確定就刪」處理。少數 docstring 原本是規則唯一的書面說明，例如 `refine.py` 的 `_figures_by_runs`、`_results`、`_keep_clear_sources`，以及 `support.py` 的 `_NOT_NEGATION`。要保留這些規則，應該補測試，或者從 git 歷史還原。（本列核對：support.py 的 _NOT_NEGATION） |  |
| L03 | report:136#1 | test | 還在 | `tests/test_self_document_001.py:289` | **base 就有的問題。**`tests/test_self_document_001.py:289,307` 的兩行併行、`tests/test_phase2_conversation.py` 的混用換行，都在 base commit 就已存在，不是這次造成的。（本列核對：兩行併成一行） |  |
| L04 | report:136#1 | test | 已修 | — | **base 就有的問題。**`tests/test_self_document_001.py:289,307` 的兩行併行、`tests/test_phase2_conversation.py` 的混用換行，都在 base commit 就已存在，不是這次造成的。（本列核對：混用換行） | repo 裡存的是 LF，混用換行已不存在；實測 `import subprocess; print(subprocess.run(['git', 'ls-files', '--eol', 'tests/test_phase2_conversation.py'], capture_output=True, text=True).stdout.split()[0])` 輸出 `i/lf` |
| L05 | report:137#1 | test | 不成立 | `tests/test_mvp003.py:15`、`tests/test_mvp003.py:43`、`tests/test_mvp003.py:50` 等 8 處 | **查證狀況。**批次 41 說 `test_mvp003` 會寫進真正的 `data/knowledge/staging/`，核對後不成立。測試裡的 `default_staging_root()` 走 `get_sai_root()`，conftest 已經把它換成暫存目錄。 | conftest 把 get_sai_root() 換成暫存目錄，原報告已核對 |

## vulture 與 knip

`uvx vulture sai --min-confidence 80` 和 `npx --yes knip`（在 `ui/` 跑）刪除前的每一筆，分類結果在 `knip-triage.txt`。LOCAL 是 knip 說沒人匯入、但本檔內還在用的名稱，只是多了 `export`，這次不動。

| 工具 | 名稱 | 檔案 | 狀態 | 處置 |
|---|---|---|---|---|
| knip | `vite.e2e.config.mts` | `ui/e2e/vite.e2e.config.mts` | 還在 | ui/e2e/serve.mjs 以 --config 傳給 vite，knip 看不到命令列參數 |
| knip | `check-contextual-hud.mjs` | `ui/scripts/check-contextual-hud.mjs` | 還在 | 手動跑仍通過（162 個斷言），也測到 runtimeTrace 與 useRuntimeCircuit；沒有接進 package.json 或 CI，要接上或刪掉由 Owner 決定 |
| knip | `check-presence-label.mjs` | `ui/scripts/check-presence-label.mjs` | 已修 | 本工單刪除：沒有任何指令或 CI 執行它，手動跑已經失敗（4 !== 3），只測 presenceLabel.ts |
| knip | `motion.ts` | `ui/src/design/motion.ts` | 已修 | 本工單刪除：沒有任何 import，只在 ui/UI_IMPLEMENTATION.md 的檔案清單出現，那一行一起刪 |
| knip | `presenceLabel.ts` | `ui/src/features/home/presenceLabel.ts` | 已修 | 本工單刪除：只有 check-presence-label.mjs 讀它 |
| knip | `hudPresentation.ts` | `ui/src/features/runtime/hudPresentation.ts` | 還在 | check-contextual-hud.mjs 還在用，見上一列 |
| knip | `moduleRegistry.ts` | `ui/src/features/runtime/moduleRegistry.ts` | 已修 | 本工單刪除：全 repo 程式和設定都沒有引用 |
| knip | `engine.d.ts` | `ui/src/features/v84/replica/engine.d.ts` | 還在 | engine.js 的型別宣告，TypeScript 依檔名自動套用，import './engine' 的檔案都靠它 |
| knip | `vite.fixtures.config.mts` | `ui/vite.fixtures.config.mts` | 還在 | .claude/launch.json 以 --config 傳給 vite |
| knip | `hast` | `ui/src/features/docs/headingIds.ts` | 還在 | 只有 import type，型別來自間接安裝的 @types/hast；要不要列進 package.json 不在本工單範圍，記在 followups |
| knip | `fc-match` | `ui/playwright.config.ts` | 還在 | 系統的 fontconfig 指令，不是 npm 套件 |
| knip | `RADIUS_STEPS` | `ui/src/components/layout/index.ts` | 已修 | 本工單刪除 index.ts 這一行轉出；layout 內的檔案直接從 ./space 匯入 |
| knip | `SPACE_STEPS` | `ui/src/components/layout/index.ts` | 已修 | 同上 |
| knip | `radiusVar` | `ui/src/components/layout/index.ts` | 已修 | 同上 |
| knip | `spaceVar` | `ui/src/components/layout/index.ts` | 已修 | 同上 |
| knip | `VIRTUAL_BASE` | `ui/src/features/dev-docs/devDocsPaths.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `repoRoot` | `ui/src/features/dev-docs/editor.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `NODE_W` | `ui/src/features/dev-docs/roadmapMap.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `NODE_H` | `ui/src/features/dev-docs/roadmapMap.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `BANDS` | `ui/src/features/dev-docs/roadmapMap.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `visibleIn` | `ui/src/features/dev-docs/roadmapMap.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `AtlasNumberCard` | `ui/src/features/docs/AtlasNarrativeViews.tsx` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `statusColor` | `ui/src/features/docs/components/StatusBadge.tsx` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `MB` | `ui/src/features/home/attachments/model.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `LIMITS` | `ui/src/features/home/attachments/model.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `displayName` | `ui/src/features/home/attachments/model.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `familyOf` | `ui/src/features/home/attachments/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `imagesWithoutRoute` | `ui/src/features/home/attachments/model.ts` | 還在 | npm run check:attachments（ui/scripts/check-attachments.mjs）呼叫它 |
| knip | `codeSpans` | `ui/src/features/home/citationText.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `toCognitiveHomeView` | `ui/src/features/home/cognitiveViewModel.ts` | 已修 | 本工單刪除 |
| knip | `dispositionFor` | `ui/src/features/home/conversationOwnership.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `prefersReducedMotion` | `ui/src/features/home/reveal.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `needsReviewContext` | `ui/src/features/knowledge-universe/candidateReview.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `groupReviewCandidates` | `ui/src/features/knowledge-universe/candidateReview.ts` | 還在 | npm run check:review-ux（ui/scripts/check-review-ux.mjs）呼叫它 |
| knip | `worldChanged` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `worldUnchanged` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `traceBusy` | `ui/src/features/runtime/runtimeTrace.ts` | 已修 | 本工單刪除 |
| knip | `summaryTokens` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | hudPresentation.ts 用它，見 check-contextual-hud.mjs |
| knip | `PhaseLine` | `ui/src/features/sai-home/chat/ChatView.tsx` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `MATCH_MAX` | `ui/src/features/sai-home/highlight/model.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `TYPE_ORDER` | `ui/src/features/sai-home/knowledge/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `sectionId` | `ui/src/features/sai-home/self/model.ts` | 已修 | 本工單刪除 |
| knip | `writeTheme` | `ui/src/features/sai-home/shell/orbitTheme.ts` | 已修 | 本工單刪除 |
| knip | `isHttpUrl` | `ui/src/features/sai-home/video/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `webDomain` | `ui/src/features/sai-home/video/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `jumpToClaim` | `ui/src/features/v84/library/TopicReview.tsx` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `DEPTH_WEIGHTS` | `ui/src/features/v84/replica/starMetrics.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `activityScore` | `ui/src/features/v84/replica/starMetrics.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `RETRIEVAL_FALLBACK_REASONS` | `ui/src/lib/retrievalFallback.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `subscribeRuntimeReachability` | `ui/src/lib/runtimeConnection.ts` | 已修 | 本工單刪除 |
| knip | `processLabel` | `ui/src/lib/runtimeConnection.ts` | 已修 | 本工單刪除 |
| knip | `connectionLabel` | `ui/src/lib/runtimeConnection.ts` | 已修 | 本工單刪除 |
| knip | `setProcessState` | `ui/src/lib/runtimeConnection.ts` | 已修 | 本工單刪除 |
| knip | `noteProcessFromDevStatus` | `ui/src/lib/runtimeConnection.ts` | 已修 | 本工單刪除 |
| knip | `beginReconnect` | `ui/src/lib/runtimeConnection.ts` | 已修 | 本工單刪除 |
| knip | `deriveConnectionState` | `ui/src/lib/runtimeConnection.ts` | 已修 | 本工單刪除；它是 noteRuntimeUnreachable 已經走樣的複本，唯一的「使用」是 tests/test_runtime_settings_002_3.py 檢查原始碼裡有這個字，那一行一起刪 |
| knip | `resetRuntimeReachabilityForTests` | `ui/src/lib/runtimeConnection.ts` | 已修 | 本工單刪除；同上，只有原始碼字串檢查 |
| knip | `Radius` | `ui/src/components/layout/index.ts` | 已修 | 同上 |
| knip | `Space` | `ui/src/components/layout/index.ts` | 已修 | 同上 |
| knip | `SelectOption` | `ui/src/components/Select.tsx` | 還在 | 共用元件 Select 對外的型別，從 Listbox 轉出；元件規則要求畫面只用 ui/src/components 的控制項 |
| knip | `RoadmapStatus` | `ui/src/features/dev-docs/roadmapMap.ts` | 還在 | 本檔內仍使用（7 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `RoadmapAcceptance` | `ui/src/features/dev-docs/roadmapMap.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `RoadmapLayer` | `ui/src/features/dev-docs/roadmapMap.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `RoadmapHorizon` | `ui/src/features/dev-docs/roadmapMap.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼；ui/src/features/dev-docs/ 是保護路徑 |
| knip | `Family` | `ui/src/features/home/attachments/model.ts` | 還在 | 本檔內仍使用（6 處），只多了 export，不是死碼 |
| knip | `AnswerRoute` | `ui/src/features/home/attachments/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `ChipStatus` | `ui/src/features/home/attachments/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `DeliveryState` | `ui/src/features/home/attachments/useAttachments.tsx` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `ProvenanceGroupKey` | `ui/src/features/home/cognitiveViewModel.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `ProvenanceItem` | `ui/src/features/home/cognitiveViewModel.ts` | 還在 | 本檔內仍使用（5 處），只多了 export，不是死碼 |
| knip | `ProvenanceGroup` | `ui/src/features/home/cognitiveViewModel.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `CognitiveHomeView` | `ui/src/features/home/cognitiveViewModel.ts` | 已修 | 本工單刪除 |
| knip | `OwnershipRejection` | `ui/src/features/home/conversationOwnership.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `ResponseDisposition` | `ui/src/features/home/conversationOwnership.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `ReviewGroup` | `ui/src/features/knowledge-universe/candidateReview.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `StepStatus` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `Lane` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `TraceStep` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `ModelAttempt` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `AnswerStatus` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `BackgroundStatus` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `ContextCounts` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `WorldChanges` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（5 處），只多了 export，不是死碼 |
| knip | `SummaryToken` | `ui/src/features/runtime/runtimeTrace.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `RuntimeCircuitState` | `ui/src/features/runtime/useRuntimeCircuit.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `MixKind` | `ui/src/features/sai-home/chat/answerMix.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `MixPart` | `ui/src/features/sai-home/chat/answerMix.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `RelatedItem` | `ui/src/features/sai-home/chat/relate.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `PickKind` | `ui/src/features/sai-home/highlight/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `RegionGroup` | `ui/src/features/sai-home/knowledge/library/model.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `LibraryFigure` | `ui/src/features/sai-home/knowledge/library/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `LibraryRevision` | `ui/src/features/sai-home/knowledge/library/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `AutoGrowthStep` | `ui/src/features/sai-home/knowledge/library/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `PlacementSpot` | `ui/src/features/sai-home/knowledge/library/model.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `Lifecycle` | `ui/src/features/sai-home/knowledge/model.ts` | 還在 | 本檔內仍使用（6 處），只多了 export，不是死碼 |
| knip | `KClaim` | `ui/src/features/sai-home/knowledge/model.ts` | 已修 | 本工單刪除 |
| knip | `KEvidence` | `ui/src/features/sai-home/knowledge/model.ts` | 還在 | 本檔內仍使用（6 處），只多了 export，不是死碼 |
| knip | `KDomain` | `ui/src/features/sai-home/knowledge/model.ts` | 還在 | 本檔內仍使用（5 處），只多了 export，不是死碼 |
| knip | `Counts` | `ui/src/features/sai-home/knowledge/model.ts` | 還在 | 本檔內仍使用（5 處），只多了 export，不是死碼 |
| knip | `Layer` | `ui/src/features/sai-home/self/claims.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `LibraryView` | `ui/src/features/v84/library/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `MapNode` | `ui/src/features/v84/library/model.ts` | 還在 | 本檔內仍使用（4 處），只多了 export，不是死碼 |
| knip | `NeedTone` | `ui/src/features/v84/library/model.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `LibraryData` | `ui/src/features/v84/library/useLibraryData.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| knip | `StockSource` | `ui/src/features/v84/replica/domainStock.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `ProcessState` | `ui/src/lib/runtimeConnection.ts` | 還在 | 本檔內仍使用（2 處），只多了 export，不是死碼 |
| knip | `ConnectionState` | `ui/src/lib/runtimeConnection.ts` | 還在 | 本檔內仍使用（3 處），只多了 export，不是死碼 |
| vulture | `yt_dlp` | `sai/connectors/youtube/transcript.py` | 還在 | available() 用 import 檢查 yt-dlp 有沒有裝，import 本身就是用途 |
| vulture | `audit_log_dir` | `sai/runtime/world_reset.py` | 已修 | 本工單刪除這個參數；全 repo 沒有任何呼叫端傳入它 |
