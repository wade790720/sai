# 全專案註解清理（/no-comments）報告

日期：2026-11-22
分支：`docs/unslop-handbook-reports`

## 做了什麼

用 pstack 的 comment-sicko 對全專案跑一輪。程式檔切成 63 批互不重疊的檔案，分 8 波平行處理。範圍是 `sai/`、`scripts/`、`tests/`、`ui/`、`extension/` 和 `.cursor/` 裡的 Python、TS／JS、CSS 檔。`tests/fixtures/`、`node_modules`、自動產生的檔案不在範圍內。

Owner 這次另外定了兩條規則：

- 帶工單或決策編號、又說明了程式碼看不出的原因的註解，保留，只刪掉周圍的旁白。只描述下一行在做什麼的註解，就算帶編號也刪。
- repo 沒有設定 linter、型別檢查或 coverage 工具，所以 `# noqa`、`# type: ignore`、`# pragma: no cover` 什麼都沒抑制，一律刪除。被 `noqa: BLE001` 遮住的 blind `except` 改列為 MUST KILL。

結果：739 個檔案，新增 4,480 行、刪除 14,240 行。只動了註解和 docstring。

## 驗證

- **程式碼沒變。** 每個 Python 檔去掉 docstring 和 `pass` 之後，AST 和 HEAD 相同。每個 TS／JS／CSS 檔去掉註解之後，程式碼和 HEAD 相同。逐行結構也比對過，沒有任何一行被併到上一行。唯一的差異在 13 個 TSX 檔：刪掉整段 JSX 註解 `{/* */}` 時，連外層的 `{}` 一起拿掉，這不影響渲染。
- **測試與檢查：**
  - `python scripts/prose_check.py`：0 個命中。
  - `python scripts/validate_docs.py`：PASS。
  - `pytest -q -m quick`：1128 passed。
  - 30 個會讀原始碼文字的測試檔：655 passed。
  - `pytest --collect-only`：5544 個測試全部收集成功。
  - `npm test`：97 個檔案、1026 passed。
  - `npm run build`：通過。
  - `npm run lint`：exit 0。
- **lint 的變化。** 比對 HEAD，多出 3 個 `react-hooks(exhaustive-deps)` 和 1 個 `react(set-state-in-effect)` warning，沒有新增 error。這幾個 warning 是因為原本的抑制註解被刪掉，規則重新顯示出來，見下面的 MUST KILL。
- **沒跑的。** 完整的 pytest 和 Playwright 截圖測試沒有在本機跑，依 AGENTS.md 交給 CI。

## 需要優先處理

### 疑似真的 bug

- `ui/src/features/v84/library/model.ts:227 needs`：衝突用區域「名稱」去重，但 essence 是用區域 id 存的。兩個同名的區域，其中一個的衝突會被藏起來。
- `sai/models/secrets.py:162 key_line`：python-dotenv 也接受 `'NAME'=value` 這種寫法，這個 regex 比對不到。刪除一把已撤銷的金鑰時，這種寫法的那一行會留下，下次載入時金鑰又回來了。
- `sai/models/errors.py`：DashScope 舊版的免費額度用完代碼 `Throttling.AllocationQuota` 會先命中 `throttl`，被歸類成 RATE_LIMITED。
- `ui/src/features/runtime/runtimeCircuit.css`：`margin-top: -var(--sai-space-52)` 不是有效的 CSS，負號要寫成 `calc(-1 * var(...))`。
- `sai/runtime/world_router.py build_routing_prompt`：截斷 `[:MAX_INPUT_CHARS]` 在對話本身超過 4,000 字時會把對話截掉。原本的註解說「絕不截到對話」，與程式不符。
- `sai/runtime/conversation.py:46 ThreadStatus.DELETED`：被刪的 thread 仍會被 `all_messages` 讀到，core、library、world_links 都會用到。原註解說「nothing can reach them」，與程式不符。
- `sai/runtime/DomainCandidateStore.confirm`：只憑 id 確認，不檢查 workspace，跨 workspace 的隔離只在 graph 讀取時才過濾。`tests/test_world_001d.py` 的測試名稱卻寫「mutation blocked」。

### 永遠成立、等於沒驗證的斷言

- `tests/test_living_002c.py:344`：`assert "獨" not in "" or True`。
- `tests/test_living_002c.py:959`：斷言一個輸入裡根本沒有的 token。
- `tests/test_foundation_corr002.py:198`：`... != "unknown" or True`。
- `tests/test_living_003.py:317`、`tests/test_living_004b.py:352`：結尾是 `or True`。
- `tests/test_mvp002.py:96`：條件式 assert 永遠成立；`:298` 有一段 `if False` 死碼。
- `tests/test_runtime_settings_002_1.py:67`：or 的右邊在上一行已經 assert 過。
- `tests/test_audit_corr_001.py:302`：`except Exception: return`，任何錯誤都會讓測試通過。

### 安全或資料正確性

- `sai/attachments/extract.py:274 run_pdf_worker`：在 `ThreadingHTTPServer` 行程裡用 `preexec_fn`。Python 文件說明這在多執行緒程式裡可能讓子行程在 exec 之前死結。原本被 `noqa: PLW1509` 遮住。
- `sai/connectors/web/fetch.py:169 SafeFetcher(backend=...)`：注入 backend 會跳過 `_GuardedBackend` 的位址檢查。
- `sai/jsonl_store.py:94 read_jsonl_safe`：`read_bytes` 失敗時回傳零列、零錯誤，正好是 F05 要避免的「沒有資料」假象。
- `sai/models/route_health.py:130 _save`：`except Exception: pass`，寫入失敗沒有任何紀錄。
- `sai/runtime/core.py:1746`：`update_thread` 的 `PersistenceError` 被吞掉。
- `ui/src/features/v84/SaiWorkspace.tsx:591`、`ui/src/components/Listbox.tsx:76`、`ui/src/features/sai-home/collection/ActivateConsent.tsx:62`、`ui/src/features/v84/library/LibraryScreens.tsx:1252`：effect 漏了依賴，會用到過期的 closure。原本被 `exhaustive-deps` 的抑制註解遮住，現在 lint 會出 warning。
- `ui/src/features/home/Toast.tsx:92`：`useEffect(..., [])` 透過 `sync` 讀 prop `duration`，會拿到過期的值。

### 死碼和重複實作

- 死碼：
  - `sai/runtime/understand.py:378 _numbers_agree`。
  - `sai/runtime/context.py:349 _format_knowledge`。
  - `sai/knowledge/ingestion/extract.py:11 ExtractionProvider`。
  - `sai/runtime/domain_formation.py NEEDS_SHELF_REASON`。
  - `sai/models/providers/openai.py DEFAULT_HIGH_MODEL`。
  - `sai/models/schema.py FALLBACKABLE_ERRORS`。
  - `ui/src/features/sai-home/knowledge/model.ts` 的 `claim`／`claimsOf`／`looseClaims`，永遠是空的。
  - `ui/src/features/home/SaiCore.tsx`，沒有任何地方 import。
  - `sai-home-next.css` 的 `.sn-spin`。
  - `scripts/_backfill_history.py`，已標 DEPRECATED。
- 兩份要手動保持一致的實作：
  - `sai/runtime/citations.py code_spans` 與 `ui/src/features/home/citationText.ts`。
  - `sai/knowledge/library.py _staging_visible` 與 `core.py staging_run_visible`。
  - `understand.py _HEDGE` 與 `support.py _HEDGE`，而且兩份內容已經不一致。
  - `world_router.normalize` 與 `grounding.normalize`。
  - `ui/src/features/home/phases.ts EVENT_TO_STATE` 與 `sai/runtime/events.py`。
  - `ui/src/lib/runtimeConnection.ts deriveConnectionState` 與 `noteRuntimeUnreachable`，兩份也已經不一致。
  - `scripts/build_docs_bundle.py markdown_headings` 與 `ui/src/features/docs/headingIds.ts`。

## 其餘 MUST KILL

每批還列出數十條「刪了註解之後，應該改用名稱、型別或結構表達」的項目，全部加起來大約 400 條。主要有這幾類：

- **blind `except Exception`。**約 100 處，應收窄成實際會丟的例外。另有 23 處是最後統一刪除 suppression 時才露出來的，位置列在 notes.md 最後一段。
- **只寫在註解裡的狀態值。**例如 `status: str`，應改成 `Literal` 或 Enum。
- **匿名 tuple。**應改成 NamedTuple、dataclass 或 TypedDict。
- **魔術數字。**例如 `0x00100000`、`259`、`600_000`、`10010`。
- **名稱沒說出用途。**例如 `_write`、`_forced`、`stopSai`。
- **建構後才由 SaiCore 塞進來的 `Optional[Any]` 欄位。**應改成建構參數。
- **測試直接改寫私有方法或全域狀態。**

各條的檔案、行號和原因都記在各批回報裡，彙整在 [notes.md](2026-11-22-no-comments-run/notes.md)。

## HOLD（外部規則沒有查證，原文保留）

- **Windows 平台：**
  - `archive_export.py` 的 `_MAX_DIR` 247，以及 COM0／LPT0 是否算保留名稱。
  - `world_reset._atomic_replace`：`os.replace` 在 Windows 上是否 atomic。
  - `store.py:50`：`Path.resolve` 與 `os.replace` 之間的競態。
  - `retrieval_service.py` 的三條 Windows 行為。
- **Chrome 與瀏覽器：**
  - `background.js` 的 `openPopup` 是否需要使用者手勢。
  - `capture.py` 與 `server.py:1776`：背景 GET 不帶 Origin。
  - `test_excerpts_m2.py`：`Selection.toString` 的三條行為。
  - `test_runtime_chat_001_1.py`：nowrap 會在 mark 邊緣開出換行點。
  - Chrome 產生的 zh-TW PDF 文字層用部首碼位。
  - `engine.js measureLabel`：隱藏元素上的 `getBBox`。
- **模型廠商：**
  - Qwen 送 `enable_thinking: False` 是否無害，出現兩處。
  - `qwen-mt-*` 收到 system 訊息會回 400。
  - DashScope 的額度依模型個別分配。
  - Groq 的推理 token 是否算進額度。
  - `gpt-5.6-luna` 不接受 temperature。
  - Codex 方案條款與 `codex debug models` 不扣額度。
  - Anthropic 餘額不足時的錯誤格式可能已過時。
  - `RELEVANCE_MIN` 對 Qwen3-Reranker 的校準。
- **YouTube 和 Notion：**
  - YouTube video id 一定是 11 碼。
  - YouTube 自動字幕會滾動重複。
  - Gemini 直接讀 URL 時時間碼會漂移，以及 `output_text` 欄位是否存在。
  - Notion 的內部網址格式，以及 synced block 是否會指回祖先。
- **本機環境。**AdGuard 會改寫 loopback 流量的幾條測試假設，出現在 `test_sec_http_*`、`test_runtime_serve_ui_001`。
- **其他。**fontTools 的 lazy-table reload。

## 不一致與限制

- **`shortcut:` 和 `ponytail:` 註記。**有的批次把它當旁白刪掉，有的批次當規則保留。
- **測試 docstring。**一律當成測試契約保留，只修措辭，所以 tests 裡的刪除量偏向 `#` 註解。
- **私有函式的 docstring。**照「不確定就刪」處理。少數 docstring 原本是規則唯一的書面說明，例如 `refine.py` 的 `_figures_by_runs`、`_results`、`_keep_clear_sources`，以及 `support.py` 的 `_NOT_NEGATION`。要保留這些規則，應該補測試，或者從 git 歷史還原。
- **base 就有的問題。**`tests/test_self_document_001.py:289,307` 的兩行併行、`tests/test_phase2_conversation.py` 的混用換行，都在 base commit 就已存在，不是這次造成的。
- **查證狀況。**批次 41 說 `test_mvp003` 會寫進真正的 `data/knowledge/staging/`，核對後不成立。測試裡的 `default_staging_root()` 走 `get_sai_root()`，conftest 已經把它換成暫存目錄。
