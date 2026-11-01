# PROVIDERS-FREE-TIER-001 執行者報告

分支：`claude/providers-free-tier-001-dd5566`（自 `main` 的 `884c217d` 開出）。不進 `main`，由 Owner 合併。

Owner 2026-11-01 的決定：多金鑰命名用「原名加 `_2`、`_3`」；免費供應商接 NVIDIA 與 Cerebras（同意改 SPEC 供應商清單並加 ADR）。

## 做了什麼

1. **多金鑰輪替。** `secrets.get_api_keys(NAME)` 依序讀 `NAME`、`NAME_2` 到 `NAME_9`。中間缺號會跳過，重複的金鑰只留一把。`OpenAICompatibleProvider` 先用上次成功的那把金鑰。某把金鑰回 `QUOTA_EXHAUSTED` 或 `RATE_LIMITED` 時，同一個請求改用下一把金鑰。全部金鑰都拒絕時，回傳拒絕，既有的模型鏈再換下一個模型。`TIMEOUT`、`NETWORK`、`PROVIDER_ERROR` 不換金鑰（可能已計費，沿用 JOB-RETRY-TIMEOUT-001）。回應只記 `key_rotations` 次數，不記金鑰。`redact()` 也遮 `_2` 到 `_9` 的金鑰。
2. **免費額度供應商。** 新增 `nvidia`（`https://integrate.api.nvidia.com/v1`，預設模型 `meta/llama-3.3-70b-instruct`）與 `cerebras`（`https://api.cerebras.ai/v1`，預設模型 `gpt-oss-120b`）。兩家都走既有的 `openai_compatible` adapter，沒有新 adapter。隱私白名單只加在 `balanced` 與 `any`，`local_only` 不含。
3. **圖書館授權可指定。** `routing_rules.library` 改成 `[qwen, cerebras, nvidia, groq, kimi, openai, anthropic]`。router 的備援清單也加入兩家。所以 `eligible_providers(task_type=library)` 會列出它們，ADR-087 的授權可以指定。
4. **設定頁說明資料去向。** 金鑰列加上 NVIDIA、Cerebras。這兩列多一行：「免費額度。你的訊息和資料會送到 {供應商}（{主機}）。」設定卡的 `credential` 多 `key_count` 與 `note`，不含金鑰本身。
5. **文件。** SPEC 0.23 → 0.24（change_note 與 model-router note）。新增 ADR-091（accepted）。`CURRENT_STATE.models.providers` 加入兩家，`models.providers_free_tier` 記錄狀態。`test_lib_routing_rule_001.py` 的 library 順序斷言改成新順序。

開發中抓到一個自己造成的錯：沒有金鑰時 adapter 退回預設的 `"ollama"`，Kimi 因此被當成已設定，去探測網路。已修正（明確給的金鑰清單即使是空的也算數），並加了回歸測試。

## 沒做什麼

- 沒有真金鑰重跑 PREP 腳本（票的第二項驗收）。需要 Owner 的金鑰。
- Anthropic 與 OpenAI 的一級 adapter 仍只讀一把金鑰。輪替只在 OpenAI 相容的供應商（Kimi、Groq、Qwen、NVIDIA、Cerebras）。
- 設定頁不能輸入 `_2` 以後的金鑰。要手動寫進 `.env.local`。
- 兩家的模型 id 是預設值，沒有用真呼叫驗證。
- chat 的 `default` 路由規則和 `CAPABILITY_ROUTES` 沒加兩家。它們只出現在 library 規則和 router 的備援清單。
- 沒加模型下拉搜尋（交給 UIUX-AUDIT-001）。沒有複製 free-claude-code 的程式碼。
- 沒有碰受保護路徑。沒有寫真實 `data/`。沒有停或重開 8787。

## 要人決定什麼

- NVIDIA API catalog 的條款寫「僅限試用、不得用於 production」。Owner 已選擇接上；個人自用算不算 production，由 Owner 判斷。
- Anthropic、OpenAI 要不要也支援多金鑰：另開票。
- 設定頁要不要能輸入第二把以後的金鑰：另開票（和 UIUX-AUDIT-001 一起看）。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- pytest（執行者自己跑，不是驗證者的完整跑）：
  - `pytest -q -m quick`：489 passed，1 skipped，2 failed，219.91s。
  - 完整 `pytest -q -n 4 --dist loadgroup`（執行者自跑一次，僅供參考；驗證者仍需另跑）：4278 passed，1 skipped，2 failed，356.00s。
  - 兩個失敗都是 `tests/test_dev_docs_portal_roadmap.py`（`test_built_but_not_accepted_is_never_shipped`、`test_every_node_serves_a_goal_and_says_why`，`capture` 節點沒有 `acceptance`）。在 `main` 的 `884c217d` 上同樣失敗，這張票沒有動 `ROADMAP.yaml`。
  - 這兩次跑之後又加了一個回歸測試；`tests/test_providers_free_tier_001.py` 單獨跑 10 passed。
- `npx vitest run --dir src`（ui）：46 files，259 passed。
- `npx vite build`（ui）：成功，1.36s。既有的 chunk 大小警告還在。

## 測試指引

頁面：`docs/handbook/05-tester/` 的設定頁那一頁。

1. 打開 Sai，進「設定」。
2. 在「模型金鑰」下面找「NVIDIA NIM」與「Cerebras」兩列。
3. 預期：兩列都顯示「未設定」，各多一行「免費額度。你的訊息和資料會送到 NVIDIA NIM（integrate.api.nvidia.com）。」與「……Cerebras（api.cerebras.ai）。」
4. 預期：其他供應商的列沒有這一行。

不要做：不要貼真金鑰、不要按需要付費的連線檢查。第二把以後的金鑰（例如 `DASHSCOPE_API_KEY_2`）只在 `.env.local`，不在畫面上測。
