# TEST-SPEED-001 執行者報告

**分支：** `test/test-speed-001`  
**執行者：** Cursor（Composer）  
**日期：** 2026-10-31  
**Notion：** [TEST-SPEED-001](https://app.notion.com/p/40a56cf4ab0381af878edf6d65ba69f1)

## 做了什麼

1. **量測分類（沿用 Fable `--durations=60` @ 95a3c37）**
   - 最大線索：每個 `ModelRouter` 對 `SAI_LOCAL_BASE_URL`（預設 `127.0.0.1:11434`）探測；本機 Windows 對關閉埠會吃滿 httpx 2s×2 ≈ 4s。
   - 固定埠衝突：`test_mvp001/002/003`、`test_runtime003` 綁 8804–8806 / 8803。
   - 計時敏感：`test_living_004b1_security` 的 0.4s deadline、`test_runtime_chat_001_2` 的 span 成長倍率。

2. **探測加速（conftest，不改 sai/）**
   - Session 級 loopback HTTP sink 回 503；每個測試在 credential strip **之後** 設 `SAI_LOCAL_BASE_URL` 指到 sink（`.env*` 裡的同名變數會進 `credential_env`，必須後設）。
   - `test_model_router_falls_back_to_mock`：4.08s → 0.06s。

3. **固定 port → ephemeral**
   - `ThreadingHTTPServer(("127.0.0.1", 0), …)` + `httpd.server_address[1]`。
   - 殘留的 8795/8797/8799 只是字串／env 斷言，不是綁死 listen port。

4. **平行**
   - `pytest-xdist>=3.5`（dev 依賴）。**不**把 `--dist=loadgroup` 放進 `pyproject` `addopts`（沒裝 xdist 時單執行緒 `pytest -q` 會 unrecognized argument）。
   - 完整套件指令寫在 `AGENTS.md` 第 5 條：`pytest -q -n 4 --dist loadgroup`。
   - `@pytest.mark.serial` → conftest `tryfirst` 加 `xdist_group(name="serial")`（必須早於 xdist 改寫 nodeid）。
   - `test_12_14_*` 模組 `_ROOTS` 交接也標 serial。

5. **快速子集**
   - `@pytest.mark.quick`：全部 `test_audit*.py` + `tests/conftest.py` 內 `_QUICK_RELPATHS`（docs／各區代表檔）。
   - `AGENTS.md` 第 5 條：開發者 `pytest -q -m quick`；完整套件 `pytest -q -n 4 --dist loadgroup`。

6. **real_provider 不改向 sink**
   - `SAI_LOCAL_BASE_URL` → 503 sink 只在 `if not real` 區塊內設定；`@pytest.mark.real_provider` 仍用真實本機／環境 URL。

## 沒做什麼

- 不改 `sai/`、不斷言放寬、不刪測試、不動 sandbox 隔離規則本體。
- 不修 `test_f01_new_thread_over_http_does_not_leak_into_the_new_conversation`（CHAT-NEW-THREAD-LEAK-001）。
- 未跑完整單執行緒 `pytest -q` 牆鐘（收集 4178；平行綠證已含 4176+deselected f01）。
- 未推 remote、未合 main。

## 驗證

| 檢查 | 結果 |
|------|------|
| `python scripts/validate_docs.py` | PASS |
| `pytest -q -n 4` ×3（deselect f01） | 4176 passed / 1 skipped；**253s / 240s / 245s**（皆 ≤ 6 分） |
| `pytest -q -n 4` ×3（含 f01） | 3.62–4.81 分；f01 有時失敗（已知票），其餘綠 |
| `pytest -q -m quick`（deselect f01） | 477 passed / 1 skipped in **174s**（≤ 5 分） |
| collect-only | **4178** tests（≥ 4177） |
| 固定 bind `ThreadingHTTPServer(..., 1-9...)` | 無 |
| `npx vitest run --dir src`（ui） | 247 passed |
| `npx vite build`（ui） | PASS（built in 1.72s） |

### 快速子集標記清單

- 自動：`tests/test_audit*.py` 全部
- `_QUICK_RELPATHS`：`test_dev_docs_portal_bundle.py`、`test_dev_docs_portal_roadmap.py`、`test_devlog_spec_version.py`、`test_event_bus.py`、`test_interrupt.py`、`test_model_router.py`、`test_runtime002.py`、`test_runtime003.py`、`test_mvp001.py`、`test_mvp002.py`、`test_mvp003.py`、`test_test_isolation_001.py`、`test_test_isolation_002.py`、`test_foundation_corr001.py`、`test_knowledge_trust_001.py`、`test_home_model_switch.py`、`test_living_001.py`、`test_cors_origins_env.py`、`test_sec_http_host_001.py`、`test_core_append_integrity_001.py`、`knowledge/test_knowledge_scope.py`、`runtime/test_core_public_surface.py`、`ui/test_attachment_composer_003d.py`

### Serial 標記

- `test_living_004b1_security`：`test_late_model_result_changes_nothing`、`test_late_fetch_result_changes_nothing_but_the_readnow_cache`
- `test_runtime_chat_001_2`：`test_scanner_and_cleanup_are_linear`、`test_one_megabyte_of_inline_spans_does_not_fail`（兼 `slow`）
- `test_test_isolation_001`：`test_12_14_first_test_writes_state`、`test_12_14_second_test_gets_a_fresh_root`

## 要人決定什麼

1. **驗收「三次都綠」vs CHAT-NEW-THREAD-LEAK-001：** 未 deselect 時 f01 仍會紅（單跑也紅）。本票三次綠證是 `--deselect` 該案。是否接受 PARTIAL，或等 LEAK 票合上後再標 SUCCESS？
2. **quick 清單擴充：** 目前刻意偏短（~3 分）。若要「每模組更厚」可再加檔，但需維持 ≤ 5 分。
3. **quick 沒涵蓋的主要模組（驗證者 2026-10-31）：** research／search、reflex、daily、chat、growth／librarian、collection intake、attachments、memory、world／universes、connectors、perception。每個模組是否各加一檔，要人決定；不擋這次合併。

驗證者註（2026-10-31）：第 1 點架構師已裁定。f01 歸 CHAT-NEW-THREAD-LEAK-001，本票標 SUCCESS。

## 測試指引

測試指引：無
