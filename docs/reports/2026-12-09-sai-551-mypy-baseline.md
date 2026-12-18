# SAI-551：mypy 基線分類

SAI-276 把 1504 筆 mypy 錯誤記進 `tests/code_rules_baseline.json`，沒有分類。這份報告按錯誤代碼分類，逐筆判斷 `sai/` 下的 67 筆 `union-attr`，並量出開啟 `check_untyped_defs` 會多出幾筆。

行號是 `f949ad6f`（修改前的 main）上的行號。計數用 `pyproject.toml` 的 `[tool.mypy]` 設定（mypy 2.4.1，平台固定 linux），檢查對象是 git 追蹤的 `sai/`、`scripts/`、`tests/` Python 檔。

## 按代碼分類

| 代碼 | sai/ | scripts/ | tests/ | 合計（前） | 合計（後） |
|---|---:|---:|---:|---:|---:|
| `union-attr` | 67 | 21 | 358 | 446 | 420 |
| `arg-type` | 104 | 20 | 235 | 359 | 354 |
| `index` | 21 | 5 | 141 | 167 | 167 |
| `has-type` | 2 | 0 | 86 | 88 | 88 |
| `assignment` | 54 | 14 | 17 | 85 | 81 |
| `attr-defined` | 40 | 5 | 32 | 77 | 76 |
| `var-annotated` | 21 | 12 | 36 | 69 | 69 |
| `misc` | 5 | 10 | 31 | 46 | 46 |
| `func-returns-value` | 0 | 0 | 32 | 32 | 32 |
| `method-assign` | 0 | 1 | 28 | 29 | 29 |
| `operator` | 9 | 8 | 9 | 26 | 25 |
| `list-item` | 19 | 1 | 4 | 24 | 24 |
| `valid-type` | 22 | 0 | 0 | 22 | 22 |
| `return-value` | 3 | 1 | 6 | 10 | 10 |
| `dict-item` | 4 | 1 | 0 | 5 | 5 |
| `exit-return` | 0 | 0 | 4 | 4 | 4 |
| `override` | 0 | 2 | 2 | 4 | 4 |
| `call-overload` | 1 | 0 | 2 | 3 | 3 |
| `type-var` | 2 | 1 | 0 | 3 | 3 |
| `no-redef` | 1 | 0 | 1 | 2 | 2 |
| `call-arg` | 0 | 0 | 1 | 1 | 1 |
| `truthy-function` | 1 | 0 | 0 | 1 | 1 |
| `used-before-def` | 1 | 0 | 0 | 1 | 1 |
| 合計 | 377 | 102 | 1025 | 1504 | 1467 |

三分之二在 `tests/`。`tests/` 的 `union-attr` 多半是測試直接讀一個 `Optional` 回傳值，測試本身就是在斷言它不是 None。

## sai/ 的 union-attr 逐筆判斷

「真的」表示在執行時真的會拿到 None（或錯的型別），表裡寫出造成它的路徑。「只是標註」表示程式的流程保證那個值存在，只是 mypy 看不出來。

### 真的：2 筆，都已修正並有測試

| 位置 | 造成 None 的路徑 | 修正 |
|---|---|---|
| `sai/runtime/research.py:226` | `publisher_domain("http:///page")`：網址有 `://` 卻沒有主機，`urlsplit(...).hostname` 是 None，`.lower()` 丟出 `AttributeError`。`independence_group` 用研究目錄裡 Read-Now 條目的 `url` 呼叫它。今天 `sai/connectors/web/fetch.py` 會拒絕沒有主機的網址，所以這條路徑還沒在正式流程裡出現，但函式接受任何字串。 | 沒有主機時當成空字串，和 `read_now.py:238` 的寫法一致。 |
| `sai/runtime/server.py:3421` | `POST /v1/cognition/jobs/{id}/retry` 先 `get` 再 `requeue_pending`。伺服器是 `ThreadingHTTPServer`，兩步之間若有世界重設呼叫 `reload_from_disk`，工作就不在了，`requeue_pending` 回 None，路由回 500。 | `requeue_pending` 回 None 時回 404 `not_found`，和工作不存在時相同。 |

測試在 `tests/test_sai_551_none_paths.py`。修正前兩個測試都失敗（`AttributeError` 和 500），修正後通過。

### 只是標註，已改成 mypy 看得懂的寫法：24 筆

這些改動只換寫法，行為不變，沒有加 `# type: ignore` 或 `cast`。

| 位置 | 為什麼不會是 None | 改法 |
|---|---|---|
| `sai/connectors/notion/normalize.py:175`、`:193`；`sai/connectors/notion/adapter.py:326`；`sai/knowledge/ingestion/collection.py:172`；`sai/connectors/gdrive/adapter.py:131`；`sai/runtime/support.py:503`；`sai/runtime/server.py:1489` | 同一個 `.get(...)` 先用 `isinstance` 檢查，再呼叫一次取值。第二次取值 mypy 不知道已經檢查過。 | 用 `:=` 只取一次值再檢查。 |
| `sai/cognition/candidates.py:380`、`:381`、`:382`、`:393`、`:395`、`:397` | `merge` 先檢查每個 `drop` 不是 None，否則丟 `KeyError`，之後才用。檢查和使用分在兩個迴圈。 | 在檢查的迴圈裡把通過的 `drop` 放進 `list[KnowledgeCandidate]`。錯誤的順序和種類不變。 |
| `sai/runtime/hybrid_retriever.py:210`（2 筆） | `scored` 先存 `reranked()` 的回傳（tuple 或 str），再拆成清單，同一個名稱有兩種型別。 | 回傳值改叫 `reranked`。 |
| `sai/connectors/web/fetch.py:298` | `m` 先存字串比對，再存位元組比對。 | 位元組比對改叫 `meta`。 |
| `sai/models/providers/codex_cli.py:156` | `waiting = self._login_proc is not None`，下一行再讀一次 `self._login_proc`。 | 先存成區域變數 `login_proc`。兩條執行緒同時呼叫 `login_state` 時，舊寫法可能在兩次讀取之間被清成 None，新寫法只讀一次。 |
| `sai/models/routing.py:1169` | `state` 是 None 時 `failed` 一定是 None，`or` 不會往右算。 | 條件前面加上 `state is None`，結果相同。 |
| `sai/runtime/server.py:1165`、`:1180`（4 筆） | 同一個函式前面把 `found` 當成 `Optional[dict]` 用過，這裡又存 `LibrarySearchResult`。 | 改叫 `search`。 |
| `sai/runtime/server.py:3373`（2 筆） | 同一個函式前面把 `preview` 當成 `Optional[dict]` 用過，這裡又存 `ResetPreview`。 | 改叫 `reset_preview`。 |

### 只是標註，沒有改：41 筆

這些要改成 mypy 看得懂，得調整資料結構或加上檢查不可能狀態的程式，超過「只換型別」的範圍，所以留在基線。

| 位置 | 為什麼不會是 None |
|---|---|
| `sai/connectors/youtube/transcript.py:161`；`sai/connectors/youtube/adapter.py:78`、`:229`；`sai/runtime/read_now.py:590` | `Transcript.authority` 宣告成 `Optional` 是為了讓建構時可以不給，`__post_init__` 一定會補上值。 |
| `sai/attachments/reading.py:193`、`:195`、`:221`、`:222`（2 筆）、`:276`、`:278`、`:280`（2 筆）、`:282`、`:283`、`:286`（2 筆）、`:287`、`:290` | 每一處都先確認 `status == READ`。只有 `file_read()` 會建出 `READ`，而且一定同時給 `snapshot`。 |
| `sai/runtime/research_service.py:239`、`:244`、`:246` | `hasattr(settings, "standing_consent")` 為真才會往下走，`None` 沒有這個屬性。 |
| `sai/runtime/essence.py:749`、`:761`、`:794`；`sai/knowledge/library.py:179` | 都先用 `hasattr` 檢查，None 過不了。 |
| `sai/knowledge/library.py:710` | `deleted` 為真時用 `""`，只有 `thread` 不是 None 時才讀 `thread.title`。 |
| `sai/runtime/self_portrait/reply.py:190`（2 筆）、`:191` | `keep_id` 只有在 `now is not None` 時才有值。 |
| `sai/knowledge/claims.py:618`（3 筆） | `claim_id` 來自 `_match`，它只回傳有版本的 claim，`current()` 一定有值。 |
| `sai/runtime/self_portrait/service.py:156`、`:157`、`:181`（2 筆） | `_section_or_404(latest, ...)` 在 `latest` 是 None 時丟 404。 |
| `sai/runtime/world_reset.py:497`、`:584` | `paused` 只有在 `self.worker` 存在且正在執行時才是真。 |
| `sai/runtime/context.py:362` | `hasattr(kind, "value")` 為真才讀 `.value`。 |
| `sai/runtime/core.py:415` | 前一行剛確認 `knowledge_retriever` 不是 None，中間沒有其他程式。 |

合計 2 + 24 + 41 = 67 筆。

## script_data.py:510

`(run if body else head).append(text if body else (value, text))` 對兩個型別不同的清單用同一個 `append`：`run` 是 `list[str]`，`head` 是 `list[tuple[Any, str]]`。執行結果是對的，mypy 回報兩筆 `arg-type`。改成 `if body:` 和 `else:` 兩個分支各自 append，兩個清單都維持單一型別。

## check_untyped_defs

沒有開啟（Owner 決定）。`[tool.mypy]` 沒有改。

用同一份設定加上 `check_untyped_defs = true`，以 `--config-file` 指定暫存檔，在修改前的程式上量到 2030 筆，比基線的 1504 筆多 526 筆。`sai/` 多 2 筆，`scripts/` 多 1 筆，`tests/` 多 523 筆。多出來最多的代碼是 `union-attr` 253 筆、`index` 122 筆、`arg-type` 57 筆。

## 基線計數

| | 修改前 | 修改後 |
|---|---:|---:|
| mypy 合計 | 1504 | 1467 |
| `union-attr` | 446 | 420 |
| `sai/` 的 `union-attr` | 67 | 41 |
| `arg-type` | 359 | 354 |
| `assignment` | 85 | 81 |
| `operator` | 26 | 25 |
| `attr-defined` | 77 | 76 |
| ruff 合計 | 2818 | 2818 |

基線用 `python -m tests.test_code_rules --write` 重寫，沒有任何一項上升。
