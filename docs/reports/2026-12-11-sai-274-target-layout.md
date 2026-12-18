# SAI-274 目標版面：四個大檔依功能拆開

這頁是 SAI-274 第 0 批的產出，第 1 到 4 批照這頁搬程式，要偏離就先改這頁。行號、行數都以 SAI-459 的 commit `0208f62a` 為準：`sai/runtime/server.py` 3,345 行、`sai/runtime/core.py` 2,405 行、`ui/src/lib/runtimeApi.ts` 2,324 行、`sai/models/routing.py` 1,315 行。

四批都已完成，整合在 `wave2-int` 的 `4316ef5e`。各批和原計畫不同的地方已改進下面的版面，實際行數見「拆分後實際行數」，讀取量是在 `4316ef5e` 實測的數字。

目的是讓一張工單只讀它那個功能的模組。拆檔不改任何行為：HTTP 狀態碼、回應鍵、錯誤代碼、資料格式、log 名稱都不變。

## 契約快照

`tests/runtime/test_http_contract_snapshot.py` 在隔離的 runtime 上（暫存資料根目錄、MOCK 模型、不連網）送出一組固定請求，記下每個回應的狀態碼、JSON 鍵的形狀和錯誤代碼，存在 `tests/runtime/http_contract_snapshot.json`。

- 每一批搬完都跑這支測試，快照要逐位元相同。不同時，測試印出差異。
- 共三支測試，送出 185 個請求。第一支比對快照。第二支掃 `sai/runtime/` 底下每個 `"/v1/..."` 字串，每條路徑都要出現在請求清單或「不呼叫」清單裡，路由搬到 `routes/` 之後照樣掃得到。第三支（`test_no_probe_falls_through_unnoticed`）檢查每個請求的回應都和「找不到路由」不同，所以搬檔時漏掉一段 if，這支會失敗。
- 「不呼叫」清單 `UNPROBED` 只有 2 條：SSE 串流和 check-all。`FALLS_THROUGH` 有 12 個請求，沙盒裡沒有授權、模型或失敗的工作，所以它們的回應和找不到路由相同。`EMPTY_LISTS` 列出回空清單的列表和原因。兩份清單都經過審查。
- 各批只能讓快照維持原樣，不能往 `FALLS_THROUGH` 或 `EMPTY_LISTS` 加項目。搬完之後第三支測試變紅，代表有路由被漏掉，要把路由找回來，不能改清單或跑 `--write`。
- 刻意要改契約時才重產：`python tests/runtime/test_http_contract_snapshot.py --write`。

## 現況（how 的結論）

四個檔是同一條呼叫鏈的四層：畫面呼叫 `runtimeApi.ts` 的 `fetchJson`，`server.py` 的 `SaiRuntimeHandler` 用 `do_GET`、`do_POST` 等五串 if 判斷分派，路由取 `get_core()` 呼叫 `SaiCore`，`SaiCore` 再呼叫 `ModelRouter.generate_request`。

- `server.py`：一個功能的路由散在五個 `do_*` 方法裡。傳輸與安全處理（keep-alive、linger、`_cors`、`_json`、`_read_json`、`_reject_untrusted_mutation`）約 555 行。
- `core.py`：`__init__` 342 行，依固定順序建約 40 個 store。單輪對話管線約 580 行（`_handle_turn` 244、`_finalize` 297）。其餘是對話串、daily、狀態、劃線、skills。
- `runtimeApi.ts`：18 到 147 行是共用核心（`BASE`、`fetchJson`、`RuntimeHttpError`、`failureKey`），之後 270 個 export 依功能分段。跨段共用的內部 helper 只有 `claimsChanged`。
- `routing.py`：`ModelRouter` 一個類別，`generate_request` 一個函式就 315 行。

拆檔受下列測試與執行方式限制，每一批都要守住：

- 53 處測試 patch `srv._CORE`，也有測試 patch `get_core`、`_GDRIVE_OAUTH`、`_gdrive_adapter`、`_build_core`、`load_dotenv_once`、`UI_DIST`，以及 handler 上的 `_library_route`、`_cors`、`_send_connection_header`、`timeout`、`LINGER_ON_REFUSAL`。
- `python -m sai.runtime.server` 讓 server 以 `__main__` 執行。路由模組如果 `import sai.runtime.server`，會載入第二份模組，裡面的 `_CORE` 是空的，結果建出第二個 core。所以路由模組不 import server。
- `tests/test_living_004r2_source_aliases.py` 規定 `sai/` 底下提到 `source_alias` 的檔案只能是 `core.py`、`data_compat.py`、`knowledge_retriever.py`、`server.py`，而且 alias 的寫入要在 `server.py`。
- 測試會抓 logger `sai.runtime.server`、`sai.runtime.core`、`sai.models.routing`。搬出去的程式碼用原本的名稱取 logger，不用 `__name__`。
- `tests/runtime/test_core_public_surface.py` 用 `vars(SaiCore)` 釘死 50 個公開方法。測試在 12 處替換 `core.handle`，所以搬出去的 `_run_turn` 要呼叫 `self.core.handle`。
- `ModelRouter` 被測試繼承、被 `MagicMock(spec=ModelRouter)` 模擬、被 patch 實例屬性，外部用到 `_fallback_chain`、`_owner_sorted`、`_drop_no_fallback`、`_availability_cache`。
- `runtimeApi.lint.test.ts` 只豁免 `lib/runtimeApi.ts` 直接呼叫 `fetch`。四個 Python 測試直接讀 `runtimeApi.ts` 的文字。`EraseData.test.tsx` 對 `import * as api` 做 `vi.spyOn`。
- `sai/` 底下的新檔要列進 `tests/strict_modules.json`，並通過 `mypy --strict`。ruff、mypy、slop 的基線以檔名為鍵，舊發現搬進新檔就算新增，會擋下。

## 比較過的切法

architect 讓兩個模型各畫一種切法，再由第三個模型評分。

| | A：依產品功能 | B：依 URL 資源與 store |
| --- | --- | --- |
| server 分派 | 一張依方法排序的 `(method, pattern, handler)` 表，約 150 條，另有測試檢查「每條路由的樣本路徑先命中自己」 | 以 `/v1/` 後第一段為鍵的 dict，各模組內的 if 判斷照原順序逐字搬 |
| core | mixin：方法逐字搬到 `core_parts/`，不需要轉發 | service：照 `ResearchService(core)`，SaiCore 留轉發，`__init__` 搬到 `core_wiring.py` |
| UI | `runtimeApi.ts` 變成重新匯出的 index，功能檔放 `runtimeApi/<功能>.ts` | 功能檔放 `lib/api/`，七個直接呼叫 `fetch` 的函式留在原檔 |
| routing | mixin，依職責分檔 | mixin，依職責分檔 |

評分結果：

- **server 選 B 的分派。** A 的路徑樣式是重寫：現有判斷用到 `path.count("/") == 3`、`endswith("/preview")`、`rsplit`、`"/claims/" in path`，`startswith` 會吃多段路徑而 `{id}` 不會，150 條手工轉寫容易改到行為。B 的前提查過成立：每個判斷都錨定在 `/v1/<段>`，順序衝突只發生在同一段內，搬的時候保留段內原順序就好。換 FastAPI 時，一個模組就是一個 `APIRouter(prefix=...)`。
- **檔名採 A 的功能詞彙。** 一個功能模組可以收好幾個段（例如 `settings.py` 收 `providers`、`settings`、`first-run`），工單找的是功能名。
- **core 選 service，不選 mixin。** 工單寫明「照 `research_service.py` 的做法拆出服務」。mixin 搬起來最省事，但要改公開介面測試，而且 SaiCore 仍是一個 2,400 行的命名空間。service 的代價是約 50 個一行轉發。
- **B 的 `core_wiring.py` 原本會打破 alias 測試。** `core.py` 的 321、324、418 行都提到 `source_aliases`，全在 `__init__` 裡。處理方式見「重要決定」。
- **UI 選 A。** 工單寫明 `runtimeApi/<功能>.ts` 加原路徑的 index。B 的 `lib/api/` 和原檔之間有 import 環，原檔也不只是 index。
- **routing 兩案相同**，採 mixin。

## 目標版面

### 第 1 批：server.py

`server.py` 留模組狀態、啟動、handler 的 `do_*` 前段和分派表，約 470 行。

```python
# sai/runtime/server.py
_RESOURCES: dict[str, RouteFn] = {          # 鍵是 path.split("/")[2]
    "library": lambda h, *a: h._library_route(*a),   # 測試 patch 的是這個 class 屬性
    "chat": chat.handle, "conversations": chat.handle, "turns": chat.handle, ...
    "providers": settings.handle, "settings": settings.handle, "first-run": settings.handle,
}

def _dispatch(self, core, method, path, qs, data) -> None:
    fn = _RESOURCES.get(path.split("/")[2] if path.startswith("/v1/") else "")
    if fn is None:
        self._json(404, {"ok": False, "error": "not_found"})
        return
    fn(self, core, method, path, qs, data)

# http_transport.py：RuntimeTransport.srv 是 property，回傳 sys.modules[type(self).__module__]
# 路由模組經 h.srv 取 get_core、reset_core、_ERASE_PROBLEM
```

```python
# sai/runtime/routes/excerpts.py：簽名和現在的子分派器相同，內容是原本的 if 判斷，順序不變
def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "POST" and path == "/v1/highlights/suggest": ...
    h._json(404, {"ok": False, "error": "not_found"})
```

規則：

- 現在排在 `get_core()` 之前的步驟留在 `do_*`，原樣呼叫搬出去的函式：capture、chrome-extension 的 403、UI 靜態檔、gdrive、`POST /v1/attachments` 上傳、`DELETE /v1/data/erase`、PUT 的 501。
- 每個方法進入某段的條件原樣保留。例如 DELETE 只把 `/v1/library/refined/` 交給 `_library_route`。`POST /v1/claims`、`GET /v1/collections`（沒有結尾斜線）現在落到通用 404，搬完也一樣。快照會抓到差異。
- 共用請求處理放 `sai/runtime/http_transport.py` 的 `RuntimeTransport(BaseHTTPRequestHandler)`，`SaiRuntimeHandler` 繼承它。裡面只用 `self.X` 取屬性，測試 patch 子類別仍然有效。
- `srv` 放在 `RuntimeTransport`，回傳具體 handler 類別所在的模組，不寫 `SaiRuntimeHandler.srv = sys.modules[__name__]`。`tests/test_desktop_ui_dist.py` 用 `exec_module` 重跑 server.py，模組不在 `sys.modules` 裡，後者會 KeyError。`python -m` 時具體類別在 `__main__`，一樣不會建出第二個 core。
- `Handler` 是 `routes/_handler.py` 的 Protocol，新檔不 import server 也能過 strict mypy。
- alias 的寫入、列表、`_alias_old_name`、`KnowledgeRetriever(..., aliases=...)` 的建構，收成 `server.py` 裡的 helper，路由經 `h.srv` 呼叫。

| 模組 | 收哪些段與函式 | 估計行數 |
| --- | --- | --- |
| `sai/runtime/server.py` | `_CORE`、`_BOUND_PORT`、`_ERASE_PROBLEM`、`_GDRIVE_OAUTH`；`_build_core`、`get_core`、`reset_core`；`do_*` 前段、`_dispatch`、`_RESOURCES`、`_library_route`；alias helper；`_ExclusiveHTTPServer`、`_erase_if_requested`、`serve`、`main` | 470 |
| `sai/runtime/http_transport.py` | keep-alive 與 linger（356 到 607 行）、`_cors`、`_json`、`_read_json` 與 `_BODY_REQUIRED`、`_reject_body`、`_bounded_int`、`_reject_untrusted_mutation`、origin 檢查與 `_capture_cors_ok`（只有 `_cors` 呼叫它）、`do_OPTIONS`、`do_HEAD` | 560 |
| `routes/_handler.py` | `Handler` Protocol 與型別別名 | 50 |
| `routes/chat.py` | `chat`、`conversations`、`turns`、`runs`、`events`（含 `_job_stream`）、`cognition` | 320 |
| `routes/attachments.py` | `attachments`（上傳、預覽、metadata、刪除） | 105 |
| `routes/library.py` | `_library_route` 本體、`_library_original`、`_library_archive_zip`、`_library_original_file` | 420 |
| `routes/library_jobs.py` | `_library_jobs_route`、`_library_reorg_route`（jobs、grants、retrieval、reorganize、proposals、auto-growth），由 `library.py` 轉入，路徑不變 | 140 |
| `routes/collections.py` | `collections`、`_upload_collection_file`、`_PROMOTE_LOCK`、`_promote`、`_shelve_activated`、`_activate_collection`、`_imported` | 290 |
| `routes/knowledge.py` | `world`、`growth`、`universe`、`versions`、`knowledge`（merge、search、activate，activate 呼叫 `collections` 的 promote） | 300 |
| `routes/claims.py` | `claims`、`essence` | 140 |
| `routes/research.py` | `research` | 60 |
| `routes/settings.py` | `providers`、`settings`、`first-run` | 260 |
| `routes/daily.py` | `daily`、`reviews`（weekly 與 `{id}`）、`letter`、`changes`、`workspace`、`activity` | 170 |
| `routes/personal_context.py` | `context`、`about-you`、`self` | 180 |
| `routes/excerpts.py` | `highlights` | 50 |
| `routes/skills.py` | `skills` | 90 |
| `routes/capture.py` | `_capture_route` | 110 |
| `routes/gdrive.py` | `_gdrive_route`、`_gdrive_callback` | 90 |
| `routes/system.py` | `status`、`data`（erase）、`runtime`（shutdown） | 80 |

`_activate_collection`、`_shelve_activated` 有測試直接從 server import，`server.py` 留同名的重新匯出。

### 第 2 批：core.py

**SaiCore 的屬性型別留在 facade。** `__init__` 搬走後，mypy 只看得到類別本體宣告的屬性。所以 `core.py` 的 `class SaiCore` 為 `__init__` 指派的每個屬性寫一行類別層級註記（例如 `library: Library`、`source_aliases: SourceAliasStore`，實際 64 行），`core_wiring.py` 只負責填值。新增或改名屬性時，註記和指派一起改。沒有這些註記，`server.py`、`routes/*`（strict）和各 service 裡每個 `core.x` 都會報 `attr-defined`，以檔名為鍵的基線會擋下。第 1、2 批平行跑，第 1 批照現在的屬性名寫，不等第 2 批。

每個 service 照 `ResearchService(core)`：只存 `self.core`，呼叫時才讀屬性，logger 用 `sai.runtime.core`。service 要用另一個功能時呼叫 `self.core.<方法>`，不直接呼叫別的 service，這樣測試替換 `core.handle` 或 core 的屬性仍然有效。

| 模組 | 收哪些方法 | 估計行數 |
| --- | --- | --- |
| `sai/runtime/core.py` | 模組 helper（`_detect_git_commit`、`_detect_spec_version`、`research_summary` 的 import）；`SaiCore.__init__` 外殼；50 個公開方法的一行轉發，簽名照抄；私有轉發 `_turn_growth`、`_turn_world`、`_tz_offset`、`_referenced_snapshots`、`_emit_event`；`handle`；`safe_status`（帶一個 `silent_except` 基線發現，搬到新檔會在新檔名下多一筆，所以留在原檔） | 380 |
| `sai/runtime/core_wiring.py` | `__init__` 150 到 491 行的建構內容，順序不變；只給 `core.<屬性>` 指派值，型別宣告留在 facade | 360 |
| `sai/runtime/turn_service.py` | `_handle_turn`、`_relate`、`_retrieval_budget` | 300 |
| `sai/runtime/turn_finalize.py` | `_finalize`；模組常數與 helper `CLOUD_PROVIDERS`、`DEV_FALLBACK_PROVIDERS`、`_KEPT_WHEN_SET`、`_about_you_used`、`_portrait_used`、`_shown_retrieval`（放在第一個使用它的模組，別的模組從這裡 import） | 320 |
| `sai/runtime/turn_reading.py` | `_read_now`、`_read_attachments`、`_read_image`、`_referenced_snapshots` | 170 |
| `sai/runtime/thread_service.py` | `chat`、`_run_turn`、`_replay_turn`、`turn_status`、`_visible_thread`、`_sync_session_to_thread`、對話串的列出、讀取、開啟、改名、刪除 | 420 |
| `sai/runtime/post_turn.py` | `run_post_turn_cognition`、`_run_post_turn_cognition`、`_turn_growth`、`_turn_world`、`_unbound_turn` | 110 |
| `sai/runtime/run_ledger.py` | 事件（493 到 549 行）、`safe_status` 與擁有權、run 歷史、outcome、`get_review` | 310 |
| `sai/runtime/daily_service.py` | daily 與 recall（2123 到 2353 行）、`_INFERENCE_LOCK`、`_REVIEW_CASE_LOCK`（模組層級，`core.py` 需要時 import 同一個物件） | 250 |
| `sai/runtime/excerpt_service.py` | `excerpt_view`、`_excerpt_filing`、`create_excerpt`、`update_excerpt`、`suggest_excerpt` | 100 |
| `sai/runtime/skill_service.py` | `_confirmed_pattern`、`skill_draft`、`skill_import`、`skill_create`、`skill_trial`。第 2 批加的：skills 留在門面的話，門面會到 629 行，超過 600 | 80（實際） |

`self.session` 會在 `_sync_session_to_thread` 裡整個換掉，`session` 和 `active_thread_id` 留在 core 上，兩個 service 都經 `self.core` 讀。`growth.attachment_resolver` 的 lambda 要繼續晚綁定 `core.attachments`。

### 第 3 批：runtimeApi.ts

`runtimeApi.ts` 變成 19 行的 index，多數功能檔一行 `export * from './runtimeApi/<功能>'`，另外保留 `export type { AttachmentReceipt, EgressRoute }`。`http.ts` 和 `claimsEvent.ts` 改用明列的 export：`fetchJson`、`httpError`、`claimsChanged` 原本是檔內私有，拆開後功能檔之間要互相 import，明列之後 index 匯出的名稱和原檔相同。不建 `runtimeApi/index.ts`，因為同名的 `.ts` 檔會蓋過資料夾。89 個正式檔的 import 不用改。

| 模組 | 收哪些段（`0208f62a` 的起始行） | 估計行數 |
| --- | --- | --- |
| `runtimeApi/http.ts` | `BASE`、`getRuntimeApiBase`、`RuntimeHttpError`、`failureKey`、`httpError`、`fetchJson`（18 到 147，不含 chat 型別） | 100 |
| `runtimeApi/claimsEvent.ts` | `CLAIMS_CHANGED_EVENT`、`claimsChanged`，index 只匯出前者，和現在相同 | 15 |
| `runtimeApi/chat.ts` | chat 型別（28 到 85）、`runtimeChat`、`runtimeTurn`、對話串、run summary、events、job stream、cognition（1442 到 1535） | 350 |
| `runtimeApi/attachments.ts` | 201 到 218、789 到 803 | 35 |
| `runtimeApi/collections.ts` | collections、auto growth（219 到 314） | 95 |
| `runtimeApi/library.ts` | library、refine、retrieval、jobs 與 reorg（315 到 554、612 到 623、669 到 788） | 375 |
| `runtimeApi/claims.ts` | claims（2160 到 2324）、essence（555 到 611） | 220 |
| `runtimeApi/data.ts` | data skips、archive、erase（624 到 668） | 45 |
| `runtimeApi/settings.ts` | providers、read-now、reflex、first run 的兩個 const（950 到 1197、1971 到 1975） | 255 |
| `runtimeApi/knowledge.ts` | knowledge、world、universe（1198 到 1441）、knowledge search、growth outcome | 295 |
| `runtimeApi/research.ts` | research 與 search 同意（1536 到 1730） | 195 |
| `runtimeApi/excerpts.ts` | highlights（1751 到 1828） | 80 |
| `runtimeApi/capture.ts`、`gdrive.ts` | 1829 到 1878；`runtimeActivateStaged` 放 gdrive | 20、35 |
| `runtimeApi/daily.ts` | letter、weekly、changes、activity（1879 到 1969） | 90 |
| `runtimeApi/personal_context.ts` | context 的新增、編輯、刪除、self、about you、portrait（1976 到 2128） | 155 |

第 3 批要一起改：

- `runtimeApi.lint.test.ts` 的豁免改成 `lib/runtimeApi.ts` 加整個 `lib/runtimeApi/` 資料夾，`runtime-api.allowlist.json` 的說明一起改。
- 四個讀文字的 Python 測試改讀對應的功能檔：`test_living_004d_claim_candidate.py`、`test_living_004d_ui.py` 讀 `runtimeApi/research.ts`，`test_runtime_settings_002_3.py` 讀 `runtimeApi/http.ts`。`test_living_004b.py` 第 407 行讀 `runtimeApi/chat.ts` 加 `runtimeApi/research.ts` 兩個檔串起來的文字：`research_mode` 在 `runtimeChat` 裡（runtimeApi.ts 167、186 行），屬於 `chat.ts`，`/v1/research/cancel` 和 `/v1/research?` 在 `research.ts`。
- `EraseData.test.tsx` 先照原樣跑。`vi.spyOn` 透過 `export *` 攔不到時，改成 import `runtimeApi/data`。

### 第 4 批：routing.py

`ModelRouter` 只有一份狀態，所以類別不拆，只把方法依職責搬到 mixin。繼承、`MagicMock(spec=ModelRouter)`、實例 patch 都看到同一個類別。

| 模組 | 收哪些方法 | 估計行數 |
| --- | --- | --- |
| `sai/models/routing.py` | import、`__all__` 重新匯出 `CAPABILITY_ROUTES`、`class ModelRouter(RouterConfig, RouterSelect, RouterDispatch, RouterStatus)`、類別常數 `AVAILABILITY_TTL_S` 與 `RECENT_ANSWER_S`、`__init__`、`_probe` | 190 |
| `sai/models/routing_state.py` | 基底類別 `RouterState`：屬性型別宣告，加上 `if TYPE_CHECKING:` 裡 16 個跨 mixin 呼叫的方法簽名（例如 dispatch 呼叫 select 的 `_fallback_chain`）。`mypy --strict` 單獨檢查一個 mixin 時看不到別的 mixin 的方法；改成 mixin 依序繼承的話，`ModelRouter` 那一行的 MRO 會不一致。這些簽名執行時不存在，和實作不一致時 mypy 會報錯 | 60 |
| `sai/models/routing_config.py` | `_pick_model`、`apply_settings`、`model_source`、timeout 與 deadline、`_init_providers`；類別常數 `DEFAULT_LIBRARY_CALL_TIMEOUT_S`（只有 timeout 方法用，原本就寫在它上面；`ModelRouter.DEFAULT_LIBRARY_CALL_TIMEOUT_S` 經繼承照樣讀得到） | 240 |
| `sai/models/routing_select.py` | `CAPABILITY_ROUTES`、`model_chain` 到 `_drop_no_fallback`、`route_model`、`privacy_allowed`、`provider_available`、`cached_available`、`provider_eligible`、`_fallback_chain`、`eligible_providers`、`_seed_with_subscription`、`route_refusal`、`route_available`、`provider_chain_depleted` | 360 |
| `sai/models/routing_dispatch.py` | `_SKIP_PROVIDER`、`_accepts_kwarg`、`_no_eligible_provider`、`generate`、`generate_request`、`_log_call`、`_record_success`、`_record_failure`、`vision_models`、`can_see`、`vision_routes`、`generate_vision`；logger 寫死 `sai.models.routing` | 470 |
| `sai/models/routing_status.py` | `_reported_tokens`、`check_route`、`predicted_answer_route`、`active_answer_route`、`provider_statuses`、`status` | 230 |

`CAPABILITY_ROUTES` 放 `routing_select.py`，`routing.py` 再匯出。留在 `routing.py` 的話，mixin 模組要回頭 import 它，會形成循環。`generate_request` 裡的 `nonlocal arrived` 和它綁定的區域變數要在同一個函式。

## 四批平行時的檔案分配

四批的程式檔互不重疊。共用的基線 JSON 都能從程式樹重新產生，不手改，兩個狀態檔的合併方式寫在表格下面。

| 批次 | 新增 | 修改 | 共用 JSON 與狀態檔 |
| --- | --- | --- | --- |
| 1 | `sai/runtime/http_transport.py`、`sai/runtime/routes/*.py` | `sai/runtime/server.py` | `big_file_lines.json`、`strict_modules.json`、`code_rules_baseline.json`、`slop_baseline.json`、`working.json`、`LOG.jsonl` |
| 2 | `core_wiring.py`、`turn_service.py`、`turn_finalize.py`、`turn_reading.py`、`thread_service.py`、`post_turn.py`、`run_ledger.py`、`daily_service.py`、`excerpt_service.py`、`skill_service.py`（都在 `sai/runtime/`） | `sai/runtime/core.py`、`tests/test_living_004r2_source_aliases.py`（兩份清單都改，見「重要決定」）、`tests/test_realuse_corr_001.py`（讀的原文搬到 `turn_service.py`、`turn_finalize.py`）、`tests/test_track_a_correctness.py`（patch 改經 `run_ledger.learning`） | 同上六個 |
| 3 | `ui/src/lib/runtimeApi/*.ts` | `ui/src/lib/runtimeApi.ts`、`runtimeApi.lint.test.ts`、`runtime-api.allowlist.json`、`EraseData.test.tsx`（需要時）、上面四個 Python 測試 | `big_file_lines.json`、`working.json`、`LOG.jsonl` |
| 4 | `sai/models/routing_{state,config,select,dispatch,status}.py` | `sai/models/routing.py` | `big_file_lines.json`、`strict_modules.json`、`code_rules_baseline.json`、`slop_baseline.json`、`working.json`、`LOG.jsonl` |

- 每一批在自己的 commit 裡帶著重產的 JSON：`python tests/test_slop_ratchet.py --write`、`python -m tests.test_code_rules --write`，新檔依字母順序插進 `strict_modules.json`。
- 這幾個檔裡 core、routing、server 的鍵彼此相鄰，restack 時必然衝突。協調者遇到衝突就取基底版本，在整合後的 HEAD 重跑上面兩個 `--write` 和排序插入，不手動合併。
- `docs/source/state/working.json` 是 JSON 陣列，每批依 AGENTS.md 第 4 條在尾端加一行，相鄰的新增在 restack 時一樣會衝突。由協調者合併：取基底版本，再把各批那一行依序加回去。`LOG.jsonl` 用 `merge=union`，各批的 `devlog.py add` 列不會衝突，協調者整合後跑一次 `python scripts/validate_docs.py`。
- 計數只能變少。帶著基線發現的函式（例如 `routing.py` 的 `_probe` 有一個 `silent_except`，`core.py` 也有一個）要嘛留在原檔，要嘛在不改行為的前提下修掉，不能提高基線。
- 搬到新檔的程式碼要過 `mypy --strict`。`routing.py` 目前有 14 個 strict 錯誤，`server.py` 和 `core.py` 的基線裡也有 mypy 計數。只補型別註記、不改執行路徑，需要 `cast` 時寫在搬過去的那一行。這是各批最大的隱藏工作量。

## 拆分後實際行數

`wc -l`，拆分前是 `0208f62a`，拆分後是 `4316ef5e`。新模組最大的是 `routing_dispatch.py` 536 行，全部在 600 行以內。

| 檔案 | 拆分前 | 拆分後 |
| --- | --- | --- |
| `sai/runtime/server.py` | 3,345 | 486 |
| `sai/runtime/http_transport.py` | 無 | 573 |
| `sai/runtime/routes/_handler.py` | 無 | 70 |
| `sai/runtime/routes/attachments.py` | 無 | 144 |
| `sai/runtime/routes/capture.py` | 無 | 107 |
| `sai/runtime/routes/chat.py` | 無 | 377 |
| `sai/runtime/routes/claims.py` | 無 | 203 |
| `sai/runtime/routes/collections.py` | 無 | 221 |
| `sai/runtime/routes/daily.py` | 無 | 207 |
| `sai/runtime/routes/excerpts.py` | 無 | 75 |
| `sai/runtime/routes/gdrive.py` | 無 | 84 |
| `sai/runtime/routes/knowledge.py` | 無 | 342 |
| `sai/runtime/routes/library.py` | 無 | 353 |
| `sai/runtime/routes/library_jobs.py` | 無 | 148 |
| `sai/runtime/routes/personal_context.py` | 無 | 214 |
| `sai/runtime/routes/research.py` | 無 | 71 |
| `sai/runtime/routes/settings.py` | 無 | 255 |
| `sai/runtime/routes/skills.py` | 無 | 118 |
| `sai/runtime/routes/system.py` | 無 | 48 |
| `sai/runtime/routes/__init__.py` | 無 | 0 |
| 第 1 批合計 | 3,345 | 4,096 |
| `sai/runtime/core.py` | 2,405 | 576 |
| `sai/runtime/core_wiring.py` | 無 | 393 |
| `sai/runtime/turn_service.py` | 無 | 339 |
| `sai/runtime/turn_finalize.py` | 無 | 343 |
| `sai/runtime/turn_reading.py` | 無 | 188 |
| `sai/runtime/thread_service.py` | 無 | 411 |
| `sai/runtime/post_turn.py` | 無 | 129 |
| `sai/runtime/run_ledger.py` | 無 | 331 |
| `sai/runtime/daily_service.py` | 無 | 350 |
| `sai/runtime/excerpt_service.py` | 無 | 124 |
| `sai/runtime/skill_service.py` | 無 | 80 |
| 第 2 批合計 | 2,405 | 3,264 |
| `ui/src/lib/runtimeApi.ts` | 2,324 | 19 |
| `ui/src/lib/runtimeApi/attachments.ts` | 無 | 37 |
| `ui/src/lib/runtimeApi/capture.ts` | 無 | 18 |
| `ui/src/lib/runtimeApi/chat.ts` | 無 | 354 |
| `ui/src/lib/runtimeApi/claims.ts` | 無 | 217 |
| `ui/src/lib/runtimeApi/claimsEvent.ts` | 無 | 7 |
| `ui/src/lib/runtimeApi/collections.ts` | 無 | 101 |
| `ui/src/lib/runtimeApi/daily.ts` | 無 | 92 |
| `ui/src/lib/runtimeApi/data.ts` | 無 | 47 |
| `ui/src/lib/runtimeApi/excerpts.ts` | 無 | 78 |
| `ui/src/lib/runtimeApi/gdrive.ts` | 無 | 34 |
| `ui/src/lib/runtimeApi/http.ts` | 無 | 81 |
| `ui/src/lib/runtimeApi/knowledge.ts` | 無 | 296 |
| `ui/src/lib/runtimeApi/library.ts` | 無 | 376 |
| `ui/src/lib/runtimeApi/personal_context.ts` | 無 | 157 |
| `ui/src/lib/runtimeApi/research.ts` | 無 | 195 |
| `ui/src/lib/runtimeApi/settings.ts` | 無 | 254 |
| 第 3 批合計 | 2,324 | 2,363 |
| `sai/models/routing.py` | 1,315 | 68 |
| `sai/models/routing_state.py` | 無 | 83 |
| `sai/models/routing_config.py` | 無 | 202 |
| `sai/models/routing_select.py` | 無 | 373 |
| `sai/models/routing_dispatch.py` | 無 | 536 |
| `sai/models/routing_status.py` | 無 | 235 |
| 第 4 批合計 | 1,315 | 1,497 |

合計從 9,389 行變成 11,220 行。多出的行數是每個新檔自己的 import 與 docstring、門面的一行轉發和類別註記、`routing_state.py` 的型別宣告，以及 ruff format 把長行拆開。

## 讀取量基準

### 算法

1. 對每張工單，用 `git log --grep="^SAI-<n>:"` 找到它的 commit，再用 `git show -U0` 的 hunk 對應到函式（`ast` 找包住該行的最小函式）。
2. 入口清單是工單改到的函式，加上該功能從畫面一路經過的 client 函式和 HTTP 路由。沒有改到四個檔的工單（585、586）只列經過的入口。
3. 「拆分前」是四個檔中至少含一個入口的檔案，在 `0208f62a` 的 `wc -l` 總和。
4. 「拆分後」是在 `4316ef5e` 用 grep 找到含每個入口的模組，`wc -l` 總和，入口清單和拆分前相同。只做分派的 `server.py`，和 `routing_state.py` 裡只給型別檢查看的方法簽名，都不算入口所在。腳本與輸出在 `.audit/sai-594-597/evidence/sai-274/read-volume-after.py`、`read-volume-after.txt`。

### 入口與結果

| 工單 | commit | 入口（*＝這張票改到） | 拆分前要讀的檔（行數） | 拆分後要讀的模組（實測） | 原估計 |
| --- | --- | --- | --- | --- | --- |
| SAI-581 回答失敗顯示中文說明 | `e12c35e8` | `runtimeChat`、`runtimeTurn`；`POST /v1/chat`、`GET /v1/turns/{id}`；`SaiCore._run_turn`*、`_replay_turn`*、模組常數 `_KEPT_WHEN_SET`* | runtimeApi.ts 2,324、server.py 3,345、core.py 2,405，共 8,074 | `runtimeApi/chat.ts` 354、`routes/chat.py` 377、`core.py` 576、`thread_service.py` 411、`turn_finalize.py` 343，共 2,061（26%） | 1,470 |
| SAI-582 跳過持續拒絕的模型 | `2d28080f` | `runtimeSaveProviderKeys`；`POST /v1/providers/keys`*；`generate_request`*、`_record_failure`*、`route_refusal`*、`predicted_answer_route`* | runtimeApi.ts、server.py、routing.py，共 6,984 | `runtimeApi/settings.ts` 254、`routes/settings.py` 255、`routing_dispatch.py` 536、`routing_select.py` 373、`routing_status.py` 235，共 1,653（24%） | 1,575 |
| SAI-584 依設定頁順序試 provider | `ecc514ea` | `runtimeProviders`、`runtimeProviderChain`；`GET /v1/providers`、`POST /v1/providers/chain`；`CAPABILITY_ROUTES`*、`route_model`*、`_fallback_chain`*、`_owner_sorted`* | runtimeApi.ts、server.py、routing.py，共 6,984 | `runtimeApi/settings.ts` 254、`routes/settings.py` 255、`routing_select.py` 373，共 882（13%） | 875 |
| SAI-585 每日信、週回顧、自我敘事 60 秒截止 | `e47e8248` | `runtimeLetter`、`runtimeWeeklyReview`、`runtimeWriteWeeklySummary`、`runtimeSelfDocument`；`GET /v1/letter/today`、`GET`／`POST /v1/reviews/weekly`、`GET /v1/self/document` | runtimeApi.ts、server.py，共 5,669 | `runtimeApi/daily.ts` 92、`runtimeApi/personal_context.ts` 157、`routes/daily.py` 207、`routes/personal_context.py` 214，共 670（12%） | 595 |
| SAI-586 圖片先走 GPT 訂閱 | `1947bf34` | `runtimeUploadAttachment`、`runtimeChat`；`POST /v1/attachments`、`POST /v1/chat`；`SaiCore._read_image`；`vision_routes`、`generate_vision` | 四個檔全部，共 9,389 | `runtimeApi/attachments.ts` 37、`runtimeApi/chat.ts` 354、`routes/attachments.py` 144、`routes/chat.py` 377、`core.py` 576、`turn_reading.py` 188、`routing_dispatch.py` 536，共 2,212（24%） | 1,830 |

五張票的讀取量都變少，降到拆分前的 12% 到 26%。比估計多的部分：SAI-581 多讀 `turn_finalize.py`，因為 `_KEPT_WHEN_SET` 和其他模組常數放在第一個使用它的模組；`core.py` 實際 576 行，估計是 380 行，類別註記和照抄的簽名比預期長，這也讓 SAI-581、SAI-586 各多約 200 行；`routing_dispatch.py` 實際 536 行，估計是 470 行，多的是它自己的 import 和 ruff format 拆開的長行。

SAI-585 改的是 `letter.py`、`weekly.py`、`self_document.py`、`sync_call.py`，SAI-586 改的是 `codex_cli.py`，都不在四個檔裡。它們的入口仍經過這四個檔，所以列入。`core.py` 拆完仍算一次，因為路由呼叫的是 facade 上的轉發。

## 重要決定

- **server 用段名 dict，不用路徑樣式表。** 段內 if 判斷逐字搬，行為風險最小，契約快照抓得到任何狀態碼或鍵的變化。
- **core 用 service，照工單寫的 `ResearchService` 做法。** mixin 搬得較省，但不符工單，也要改公開介面測試。
- **`__init__` 搬到 `core_wiring.py`，第 2 批改 alias 測試的兩份清單。** facade 要在 600 行以內，`__init__` 的 342 行不能留。那支測試的用意是「只有 `server.py` 寫入人工別名」。`tests/test_living_004r2_source_aliases.py` 有兩份清單，兩份都要改：
  - 127 行 `assert users == [...]`：加入 `core_wiring.py`。
  - 128 行 `for name in (...)` 的不可寫入檢查：也加入 `core_wiring.py`，這樣它雖然能提到 alias store，但仍被檢查不含 `HUMAN_SUPPLIED`、`aliases.add(`、`aliases.remove(`、`supplied_by`。
  - facade 的類別註記 `source_aliases: SourceAliasStore` 仍會讓 `core.py` 提到 `SourceAliasStore`，所以 `core.py` 留在兩份清單裡。若 facade 改用不提到這個名字的寫法，`core.py` 要同時從兩份清單拿掉，否則第一份清單的相等比對會失敗。
  - 寫入的檢查（`server.py` 含 `source_aliases.add(` 與 `HUMAN_SUPPLIED`）不變。
- **路由模組經 `h.srv` 取 server 的狀態，不 import server。** 避開 `__main__` 下的第二份 `_CORE`，測試對 `srv._CORE`、`srv.get_core` 的 patch 照樣生效。
- **UI 的 index 留在 `runtimeApi.ts`。** 不建 `runtimeApi/index.ts`，同名檔會蓋過資料夾。

## 需要 Owner 決定

無。core 的 service 形狀照工單，評審曾提出 mixin 也可行，但工單已指定 service。
