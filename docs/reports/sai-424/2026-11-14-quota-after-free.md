# SAI-424：免費額度結束後的向量與重排

查詢日：2026-11-14，控制台截圖由 Owner 提供。核准前不改 `config/models.yaml`，不做付費 DashScope 呼叫。

## 1. 真實到期日（控制台）

來源：Model Studio → Free quota（Owner 截圖，2026-11-14）。

| 模型 | Free quota | 已用 | 剩餘 | 到期日 | Free quota only | 狀態 |
| --- | --- | --- | --- | --- | --- | --- |
| `text-embedding-v4` | 1M tokens | 296.6K | 70.34% | **2026-12-14**（約 30 天） | **ON** | Active |
| `qwen3-rerank` | 1M tokens | 411.0K | 58.9% | **2026-12-14**（約 30 天） | **ON** | Active |

截圖：

- Embedding 列表：[`dashscope-embedding-quota-2026-11-14.png`](./dashscope-embedding-quota-2026-11-14.png)
- Reranking 列表：[`dashscope-rerank-quota-2026-11-14.png`](./dashscope-rerank-quota-2026-11-14.png)

與 repo 註解（`config/models.yaml` 聊天模型 2026-12-14）一致。向量與重排**各自**到期日已確認，不是沿用聊天模型推測。SAI-368 舊文「約 12/17」在 repo 無出處，以控制台 **2026-12-14** 為準。

**Free quota only = ON 的含義。**額度用完或到期後，供應商拒絕呼叫，不會悄悄計費。Sai 會在 `hybrid_retriever.retrieve()` 收到錯誤後回 `mode: lexical`（`provider_error`），目前畫面不出聲（見 SAI-425）。

## 2. 付費價格

Sai 預設 `qwen.base_url` 為國際站（Singapore）：`https://dashscope-intl.aliyuncs.com/compatible-mode/v1`。以下用 **Singapore** 官價。

| 模型 | 計費項 | 單價 | 來源 | 頁面更新日期 |
| --- | --- | --- | --- | --- |
| `text-embedding-v4` | Text Input | **USD 0.07 / 1M tokens** | https://www.alibabacloud.com/help/en/model-studio/text-embedding-v4 | 2026-10-11 |
| `qwen3-rerank` | Text Input | **USD 0.10 / 1M tokens** | https://www.alibabacloud.com/help/en/model-studio/qwen3-rerank | 2026-10-11 |

對照（非本部署預設）：China (Beijing) 官價為 embedding Text Input USD 0.072／1M、rerank USD 0.069／1M。北京人民幣第三方整理（非官方）：兩者約 ¥0.5／1M（https://aicheap.dev/en/p/aliyun/，整理日 2026-11-12）。

查詢日期：2026-11-14。

## 3. 用量估算（每月）

假設取自 `docs/reports/2026-11-06-retrieval-hybrid-001-measurement.md`（同一 hybrid 路徑）：

| 項目 | 數字 | 出處 |
| --- | --- | --- |
| 一次建索引（673 段） | 約 30,668 embedding tokens | 該報告 §建索引 |
| 每一輪對話檢索 | 約 1,400 tokens（embed ~19 + rerank ~1,380） | 該報告每題檢索 token |
| 假設 A：個人重度 | 每月 300 輪對話 + 每月重建索引 1 次 | Owner 用量假設（本報告） |
| 假設 B：輕度 | 每月 60 輪 + 重建 0～1 次 | 本報告 |

算式（Singapore 官價）：

- 建索引一次：`30668 / 1e6 * 0.07 ≈ USD 0.0021`
- 一輪對話：`19/1e6*0.07 + 1380/1e6*0.10 ≈ USD 0.000001 + 0.000138 ≈ USD 0.00014`
- 假設 A 每月：`0.0021 + 300*0.00014 ≈ USD 0.044`
- 假設 B 每月：`0.0021 + 60*0.00014 ≈ USD 0.010`

結論：付費後**檢索本身極便宜**（每月遠低於 USD 1）。真正成本壓力不在 embedding／rerank 帳單，而在（1）到期後 Free quota only 會讓 hybrid 靜默失敗，以及（2）對雲端的依賴與資料出境。

剩餘免費額度粗估（2026-11-14）：

- embed 剩 ~703K → 再建 ~22 次同等索引，或極多輪 query embed
- rerank 剩 ~589K → 約 `589000/1380 ≈ 426` 輪對話才用完（在 12-14 前）

## 4. 建議

**建議：等 SAI-368 自架向量與重排（本鏈已排定），不要現在關掉 Free quota only 去付費續用雲端 Qwen。**

理由：

1. Owner 方向是「一定要向量＋重排」，且已允許立刻做 SAI-368，自架後 hybrid 不依賴 DashScope 額度。
2. 兩模型 Free quota only 皆 ON → 12-14 後會**拒絕**而非偷偷計費，風險是能力掉回字面比對，不是意外帳單。SAI-425 會讓人看見退回。
3. 付費雲端月費雖極低，但同意書仍是「文字送雲端」，SaaS 自架路徑才對齊 368 的同意書改寫。
4. 對話／測試可用 ChatGPT 訂閱（`codex_subscription`）或 OpenAI 付費鍵，但那是聊天供應商，**不能**取代 `retrieval:` 的 embed／rerank。Owner 已允許本輪用 GPT 訂閱做付費測試。

備援（僅當 368 趕不上 12-14）：

- 暫時關掉這兩個模型的 Free quota only，付費續用雲端直到自架上線，或
- 接受過渡期字面比對（與 Owner「字面不是替代方案」衝突，不建議當正式方案）。

**不做的選項。**換別家雲端 embedding／rerank 當長期主路徑。介面雖是 OpenAI 相容，但要重編索引、重量門檻，和做 368 的工作量同量級，卻仍綁雲端。

## 5. 核准狀態與任務邊界

- Owner 2026-11-14：截圖已提供，允許本鏈直接做 368，測試可用 GPT 訂閱付費供應商。
- 本票**到報告為止**，不改 `config/models.yaml`，不關閉 Free quota only，也不證明付費後 `run_summary.retrieval.mode == hybrid`（那一步要另一次明確「核准付費 DashScope 檢索」才做）。
- 後續：SAI-425（退回可見）→ SAI-426（選模型）→ SAI-368（自架接上）。

## 測試指引

核准前：無。
