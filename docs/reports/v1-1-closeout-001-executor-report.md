# V1-1-CLOSEOUT-001 執行者報告

分支：`v1-1-closeout-001`（自 `main` 的 `2680305` 開出）。未提交。

## 做了什麼

anthropic、openai、qwen 三個 adapter 在 mock HTTP 下走同一條模型鏈決定。新檔 `tests/test_providers_exit_prototype.py`，15 項：

- 金鑰錯誤（`AUTH_FAILED`）只打鏈上第一個模型，剩下的模型不打，改由 mock 回答，沒有 `model_switches`。
- 額度、限流、逾時換同一家的下一個模型。`model_switches` 仍是 `{provider, from, to, reason}`。Anthropic 的額度是信用餘額不足，分類為 `BILLING_REQUIRED`；OpenAI 是 `insufficient_quota`；Qwen 是 `AllocationQuota.FreeTierOnly`（訊息本身不含 quota／billing，403 單獨看會是 `AUTH_FAILED`）。
- `INVALID_REQUEST` 直接回錯，不打下一個模型，也不打 mock。

`sai/models/` 的 adapter 與 `routing.py` 沒有改。這條行為在 MODEL-CHAIN-001 已經在，這張票只補三家真 adapter 的證明。既有 routing 測試仍是 25 項（`test_model_router.py` 2、`test_model_chain_001.py` 23）。

`CURRENT_STATE` 的 `provider-anthropic`、`provider-openai`、`provider-qwen` note 各補一句 exit prototype，並指向上述測試。

## 沒做什麼

- 沒有新供應商，沒有設定畫面。
- 沒碰受保護路徑（`ROADMAP.yaml`、手冊 00／01、`architecture.md`、`ui/src/features/dev-docs/**`、`scripts/validate_docs.py`）。
- 沒有打真網路，沒有寫 `data/` 的真資料，沒有動 8787 上的 runtime。
- 沒有把三個 system 的 status 從 `exists-unverified`／`prototype` 改掉。真金鑰煙測仍因額度未過。

## 要人決定什麼

ROADMAP 的 `providers` 節點仍是 prototype。這張票只允許改 CURRENT_STATE 的 note。若要讓節點離開原型，要另開一張碰 ROADMAP 的票，而且真金鑰煙測還在。

## 四項檢查

| 指令 | 結果 |
|---|---|
| `python scripts/validate_docs.py` | PASS（log corrections 4 findings，皆已由有效 supersession 修正） |
| `pytest -q` | 3179 passed, 1 skipped，897.80s。其後只收緊 Qwen 額度斷言，`tests/test_providers_exit_prototype.py` 再跑 15 passed，0.42s |
| `npx vitest run`（在 `ui`） | 190 passed；另外 10 個 `e2e/*.spec.ts` 被 vitest 當成單元測試載入而失敗（Playwright 的 `test()`）。此票未改 UI。專案單元測試指令 `npx vitest run --dir src`：34 files，190 passed |
| `npx vite build`（在 `ui`） | 成功，2.13s。既有的 chunk 大於 500 kB 警告仍在 |
