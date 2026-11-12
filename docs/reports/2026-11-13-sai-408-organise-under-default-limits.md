# SAI-408 整理建議在預設限制下跑完一次

工單：SAI-408。目的：Owner 按下「送出並取得提議」，在預設設定下，一次整理就能給約 100 份來源建議。

## 一、執行前寫定（2026-11-13，量測前提交）

這一節在任何真模型量測之前提交。之後不改。

### 門檻

- 達標門檻：**區域正確率 ≥ 86.5%**。和 SAI-394、SAI-396 相同。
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
- 次要：全部按完之後的區域正確率，對門檻 86.5%。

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

### 第一次（2026-11-13，提交「SAI-408: run organise as batches under the default limits」的程式）

指令：

```bash
SAI_TEST_REAL_PROVIDERS=1 SAI394_ENV_FILE='<主工作區>/.env.local' SAI408_OUT=<結果.json>   python -m pytest -q -s -p no:cacheprovider tests/knowledge/test_sai394_region_formation_accuracy.py -k default_limits
```

輸出：

```
press 1: SUCCEEDED None calls 12/36 placed 81 in 860.9 s
press 2: SUCCEEDED None calls 2/6 placed 3 in 113.4 s
press 3: SUCCEEDED None calls 2/6 placed 0 in 61.3 s
SAI-408 domain accuracy 68.1% over 94 sources (bar 86.5%: FAIL); unplaced 10; library timeout 120; presses [('SUCCEEDED', 12), ('SUCCEEDED', 2), ('SUCCEEDED', 2)]
1 passed, 2 deselected in 1120.19s (0:18:40)
```

- **限制這一關過了。** 第一次按下：94 份、12 批、12 次呼叫（上限 36），每批都完成，沒有逾時、沒有截斷、沒有重試。逐份結果在 `docs/reports/2026-11-13-sai-408/run1.json`。
- 每批秒數（都由 deepseek-v4-pro 回答，首選 qwen3.8-max 沒有免費額度）：99.0、76.9、73.6、66.6、67.0、63.4、67.5、69.4、50.3、85.2、76.2、56.0。最慢 99 秒，是 120 秒的 83%。這比 SAI-396 推得的每份 4.4 秒慢（這次約每份 9 秒），餘裕比預估小。
- token（整理這一步）：deepseek-v4-pro 17 次（含 1 次服務檢查），輸入 22,925、輸出 40,949。
- **準確率沒過：68.1%（64/94），門檻 86.5%。** 配對 F1 0.884（精確率 0.923，召回率 0.849）。

| 建議的區域 | 金標 | 份數 | 算對 |
|---|---|---|---|
| Baking | 烘焙 | 15 | 是 |
| Health | 健康 | 15 | 是 |
| Finance | 個人理財 | 14 | 是 |
| 程式設計 | 程式設計 | 12 | 是 |
| Photo | 攝影 | 8 | 是 |
| Writing | 行銷 | 7 | 否 |
| Farming | 園藝 | 6 | 否 |
| Compost | 園藝 | 6 | 否 |
| 未歸屬 | 行銷 | 5 | 否 |
| 未歸屬 | 地方史 | 5 | 否 |
| Finance | 行銷 | 1 | 否 |

- 原因：每一批只看得到自己的 8 份。前幾批照自己看到的命名（同一個園藝主題分成 Farming 與 Compost，行銷的文案文件叫 Writing），第 6 批左右 8 個名額就用完了。之後輪到的地方史與另一半行銷文件沒有名額，只能「沒有合適的區域」，留在未歸屬。SAI-396 一次看 40 份，名稱是整體規劃出來的，所以沒有這個問題。
- 名稱多半是英文：這一份測試集的檔名是英文，一批 8 份時「多數語言」常是英文。`domain_ok` 把 Baking、Health 等算對，所以這不是失分原因，但畫面上的區域名稱會是英文。

### 第二次：每一批都看得到整次整理的標題

- 改法（提交在第一次之後）：提示加一行 `RUN TITLES`，列出這次整理全部來源的標題（每個最多 60 字）。系統提示要求新名稱夠廣，能在名額內容納整次整理，同一個主題不要兩個名稱。輸出（回答）不變，只多了輸入。
- 門檻、計分、指令都和第一次相同。

### 第二次結果（2026-11-13，加上提交「SAI-408: each batch sees the titles of the whole run」的程式）

指令與第一次相同。輸出：

```
press 1: PARTIAL batches_failed calls 17/36 placed 74 in 314.6 s
press 2: SUCCEEDED None calls 4/9 placed 15 in 51.8 s
press 3: SUCCEEDED None calls 1/3 placed 0 in 6.1 s
SAI-408 domain accuracy 94.7% over 94 sources (bar 86.5%: PASS); unplaced 5; library timeout 120; presses [('PARTIAL', 17), ('SUCCEEDED', 4), ('SUCCEEDED', 1)]
1 passed, 2 deselected in 441.87s (0:07:21)
```

- **達標：區域正確率 94.7%（89/94），門檻 86.5%。** 配對 F1 0.946（精確率 1.000，召回率 0.898）。逐份結果在 `docs/reports/2026-11-13-sai-408/run2.json`。
- 第一次按下：12 批中 10 批完成，78 份取得建議（9 批 × 8 份，加最後一批 6 份），用了 17 次呼叫（上限 36）。第 1、2 批各用滿 3 次呼叫，回答都看不懂（推理型模型 glm-5.2 在 4000 token 被截斷），所以這 16 份沒有建議，原因記為 `not_json`；其他批次的建議都留著。第二次按下只處理這 16 份與 4 份「沒有合適的區域」，4 次呼叫全部完成。這就是「部分完成保留、再按一次只處理剩下的」。
- 每批秒數：第一次 87.9、90.3（失敗的兩批，各含 3 次呼叫）、21.9、15.7、32.5、11.9、6.8、4.5、10.7、6.0、12.0、5.1；第二次 5.2、31.2、12.5；第三次 4.1。沒有一次呼叫逾時。
- 回答的模型：deepseek-v4.1-flash（20 次，輸入 39,158、輸出 46,391 token），glm-5.2（2 次，輸入 4,306、輸出 8,000 token，兩次都用滿 4000）。首選 qwen3.8-max 沒有免費額度。

| 建議的區域 | 金標 | 份數 | 算對 |
|---|---|---|---|
| 烘焙 | 烘焙 | 15 | 是 |
| 理財 | 個人理財 | 14 | 是 |
| 行銷 | 行銷 | 13 | 是 |
| 園藝 | 園藝 | 12 | 是 |
| 程式設計 | 程式設計 | 12 | 是 |
| 跑步 | 健康 | 8 | 是 |
| 攝影 | 攝影 | 8 | 是 |
| 健康 | 健康 | 7 | 是 |
| 未歸屬 | 地方史 | 5 | 否 |

### 兩次比較與限制

| | 第一次 | 第二次 |
|---|---|---|
| 程式 | 每批只看自己的 8 份 | 每批也看整次的標題（RUN TITLES） |
| 第一次按下完成的份數 | 94/94（12/12 批） | 78/94（10/12 批） |
| 呼叫次數（全部按下） | 16 | 22 |
| 回答的主要模型 | deepseek-v4-pro | deepseek-v4.1-flash |
| 區域正確率 | 68.1% | **94.7%** |

- 兩次之間，回答的模型也換了：路由依各模型最近的狀態排序，第二次 deepseek-v4.1-flash 排在前面。所以 26.6 個百分點的差距不能全算在 RUN TITLES 上。第二次的名稱是中文而且夠廣（園藝一個、行銷一個），和 RUN TITLES 的要求一致；但沒有用同一個模型做對照。
- 名額仍是限制：第二次把健康分成「跑步」與「健康」兩個區域，8 個名額用完，地方史 5 份沒有名額，留在未歸屬。
- 批次大小 8 對推理型模型仍可能太大：glm-5.2 在 8 份時用滿 4000 token。這次由下一個模型接手，第二次按下補齊。最慢的一批是第一次量測的 99 秒（deepseek-v4-pro），在 120 秒以內，但餘裕比預估小。
- 每次只跑了一次。測試集與 SAI-396 相同，限制也相同（合成短文、8 個分得很開的題材、範例名稱和金標有重疊）。
- 全部接受是量測手段，不是產品行為。
- **第一次量測不只用了 Qwen。** 第一次的匯入階段有 4 次 Groq 呼叫（groq/openai/gpt-oss-120b、groq/allam-2-7b、groq/openai/gpt-oss-20b、groq/qwen/qwen3.8-27b，合計輸入 224、輸出 38 token）。這是隔離 runtime 啟動時對每個啟用中的服務做的服務檢查（MODEL-STARTUP-CHECK-001），發生在量測腳本關掉 Groq 之前；Groq 的金鑰來自同一份 `.env.local`。整理這一步沒有用到 Groq。runtime 估算整個匯入階段 0.000192 美元，其中兩個 Groq 模型沒有價格。我沒有查 Groq 帳戶，所以這 4 次是否計費沒有驗證。第二次量測沒有 Groq 呼叫。

### 結論

- 在出廠的 120 秒逾時、4000 token 與介面會建立的授權下，背景工作可以處理完 94 份來源。修改前，同樣的設定下第一次呼叫就失敗。
- 失敗的批次由第二次按下補齊，呼叫次數始終在同意的上限內。
- 準確率：只看自己那一批時 68.1%（不達標）；每批看得到整次的標題後 94.7%（達標）。但兩次的模型不同，見上面的限制。

## 四、畫面

隔離環境：暫存 SAI_ROOT，runtime 在 8799 埠，vite 在 5181 埠。來源是第一次量測留下的檔案庫，刪掉建議、工作與授權之後還有 10 份未歸屬。模型是本機的假服務，每次回答前等 130 秒，用來產生真的逾時；逾時用出廠的 120 秒。畫面上真的勾選同意並按下按鈕。

- `docs/reports/2026-11-13-sai-408/consent.jpg`：同意畫面寫「這次分成 2 批，每批最多 8 份。最多呼叫模型 6 次」。這張截圖早於審查後的改字；現在的畫面寫「最多 6 次計費的模型呼叫」，並說明因額度或流量限制被拒絕的請求不計費（`LibraryScreens.test.tsx` 檢查這段文字）。
- `docs/reports/2026-11-13-sai-408/progress-running.jpg`：已完成 0／2 批，整理中。
- `docs/reports/2026-11-13-sai-408/failure-timed-out.jpg`：第 1 批在 120.0 秒逾時；第 2 批時模型還在冷卻，沒有送出，也沒有扣次數。畫面列出 10 份來源，每份寫「模型逾時」，按鈕變成「整理剩下的來源」。
- `docs/reports/2026-11-13-sai-408/progress-live-qwen.jpg`：第一次真模型量測進行中，已完成 2／12 批，前兩批的建議已經列出。

## 五、後續（不在本單修）

審查提出、本 PR 不處理：

1. 被拒絕的來源會再付費：Owner 拒絕的建議不留在待決定裡，所以下一次整理會把那些來源再送一次（排在還沒送過的來源後面）。
2. 「同一批來源已有整理在跑」只看 PENDING 與 RUNNING。停在 WAITING_APPROVAL 或部分完成的工作不算，所以再按一次會開新的工作。
3. 按下時若加入了正在跑的整理，畫面沒有說明。
4. 量測腳本的 `press_organise` 輪詢沒有期限：工作卡住時腳本會一直等。
