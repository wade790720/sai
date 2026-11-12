# SAI-408 整理建議在預設限制下跑完一次

工單：SAI-408。目的：Owner 按下「送出並取得提議」，在預設設定下，一次整理就能給約 100 份來源建議。

## 一、執行前寫定（2026-11-13，量測前提交）

這一節在任何真模型量測之前提交。之後不改。

### 門檻

- 達標門檻：**領域正確率 ≥ 86.5%**。和 SAI-394、SAI-396 相同。
- 對照：SAI-396 量到 100.0%（94/94），但它繞過了逾時與授權次數。

### 怎麼量

- 測試：`tests/knowledge/test_sai394_region_formation_accuracy.py` 的 `test_organise_under_default_limits`，標記 `real_provider`。
- 同一份測試集（`tests/fixtures/library_benchmark/corpus.yaml`）、同一個匯入與啟用流程（`RunByRun`，不帶成長授權）。
- 和 SAI-396 不同的地方，全部在產品路徑上：
  - 不走同步路由。每一次按鈕是：預覽 → 授權（`max_calls` 等於預覽寫的上限，和介面一樣）→ 背景工作（`POST /v1/library/jobs`）→ 輪詢到結束。
  - 每次模型呼叫的逾時用出廠設定 120 秒（`library_call_timeout_seconds`）。量測腳本的設定副本會把它調高，本測試把它改回複製來的值，並且斷言它是 120。
  - `max_tokens` 用整理請求本身的 4000，不調整。
- 每按一次之後，用 `accept-all` 全部接受。全部接受是量測手段，不是產品行為。還有來源沒有建議、而且上一次有放進區域時，再按一次，最多 4 次。
- 預測與算對的規則和 SAI-396 相同：`domain_ok`，分母是 `/v1/library/sources` 列出的測試來源（94 份）。未歸屬算錯。
- 記錄：完成的份數、每一批的模型、呼叫次數、秒數、結果與原因、授權用掉的次數和上限、各模型的 token。
- 模型：只用 Qwen（`DASHSCOPE_API_KEY`，免費額度）。額度用完時，寫明做到哪裡，標為受阻。

### 批次大小怎麼選

- 每批 8 份來源（`BATCH_SIZE`）。依據是 SAI-396 的實測：
  - deepseek-v4-pro：18 份 79.5 秒，約 2,600 個回答 token，也就是每份約 4.4 秒、約 143 token。40 份要約 176 秒，所以第一次執行在 120 秒逾時。
  - glm-5.1：40 份的一輪 475.6 秒、每次回答約 11,600 token，也就是每份最多約 11.9 秒、約 290 token。這是上限：那一輪的秒數也包括它之前失敗的呼叫。
  - deepseek-v4.1-flash 與 glm-5.2：40 份時每次都用滿 4000 token，回答被截斷。
- 8 份時：最慢的估計約 95 秒（120 秒的 79%）、約 2,300 token（4000 的 58%）；deepseek-v4-pro 約 35 秒、約 1,150 token。
- 不調高全域逾時，也不調高 4000。路由層沒有「只給這個流程加長逾時」的設定：`generate_request` 的 `deadline_s` 只會縮短。
- 每批最多再呼叫 2 次（`RETRIES_PER_BATCH`）：回答看不懂時同一個模型重試一次，再換下一個模型一次。這是 `walk_json` 原本的走法。
- 一次整理最多 120 份來源（15 批）。94 份是 12 批，最多 36 次呼叫。

### 判定

- 主要：第一次按下的工作在出廠逾時下完成，給出建議的份數。
- 次要：全部按完之後的領域正確率，對門檻 86.5%。

## 二、修改前的重現（假模型，產品路徑）

指令：`python repro_before.py <worktree>`（暫存腳本，用 `tests/knowledge/test_sai408_organise_default_limits.py` 的模擬模型，授權照介面 `max_calls: 1`）。修改前的程式（`a0a6f6fc`）：

```
slow answer: catalogue 40 -> state FAILED reason provider_error error TIMEOUT calls [('qwen3.8-max', 40, 177, 120.0), ('glm-5.1', 40, 476, 120.0)] grant used 1/1 pending 0
cut off: catalogue 40 -> state FAILED reason not_json error None calls [('deepseek-v4.1-flash', 40, 40, 120.0)] grant used 1/1 pending 0
not json once: catalogue 40 -> state FAILED reason not_json error None calls [('deepseek-v4-pro', 40, 40, 120.0)] grant used 1/1 pending 0
```

- 慢回答：40 份一次送出，模擬的 glm-5.1 要 476 秒，在 120 秒逾時，工作 FAILED，原因 `provider_error`（TIMEOUT）。
- 被截斷：回答超過 4000 token，不是 JSON；重試要第二次呼叫，授權只有 1 次，工作 FAILED，原因 `not_json`。
- 看不懂一次：模型第二次就會答對，但授權只有 1 次，工作 FAILED，原因 `not_json`。
- 另外：100 份來源時目錄只取 40 份，其餘 60 份永遠不會送出。

## 三、量測

（量測後填寫。）
