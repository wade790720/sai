# SAI-426：選定自架的向量與重排模型

查詢日：2026-11-14。角度：SaaS 伺服器（一個服務、多人共用、OpenAI 相容端點）。產品程式沒有改動。

## 機器與服務

| 項 | 值 |
| --- | --- |
| GPU | NVIDIA GeForce RTX 3060 Ti 8GB |
| OS | Windows 10 |
| 執行方式 | 本機 FastAPI + `sentence-transformers` / `CrossEncoder`（無 Docker；TEI 容器不可用） |
| 腳本 | `C:\Users\Wade_TPE\Documents\Sai-local-retrieval-spike\openai_compat_retrieval_server.py`（權重不進 repo） |
| 基準庫 | `python scripts/library_benchmark.py --spawn --prepare --answer-providers mock` → 673 段 |
| 量測 | `scripts/library_retrieval_eval.py`（本票加了 `--base-url` 等參數，只動 `scripts/`） |

延遲量法：20 段重排，先暖機 3 次，再重複 20 次，取中位數與 p95。

## 四組數字

欄位與 `library_retrieval_eval.py` 相同：該引來源有進／每份都進／段落精確率／無答案題 prompt 為空。

### 1. 字面比對（同基準庫）

| 指標 | 數字 |
| --- | --- |
| 該引來源有進 | 25/34 |
| 每份都進 | 18/34 |
| 段落來自該引來源 | 41% of 247 |
| 無答案題空 prompt | 0/6 |
| 建索引 | 無 |
| 20 段重排 | 無 |
| 記憶體／磁碟 | 無 |

### 2. 雲端 Qwen（沿用 2026-11-06；Owner 同意不燒額度）

來源：`docs/reports/2026-11-06-retrieval-hybrid-001-measurement.md` 相關性門檻表。

| 門檻 | 該引有進 | 每份都進 | 段落精確率 | 無答案空 |
| --- | --- | --- | --- | --- |
| 詞彙 | 25/34 | 18/34 | 41% | 0/6 |
| **0.5** | **32/34** | **30/34** | **80%** | 0/6 |
| 建索引 | 673 段、約 36 秒（對話基準報告） | | | |
| 每題檢索中位 | 0.64 s | | | |
| 20 段重排 | 未單獨列 | | | |

### 3. BGE-M3 + bge-reranker-v2-m3（本機 GPU）

原始輸出：`bge-m3-eval.txt`、`bge-m3-rows.json`。

| 門檻 | 該引有進 | 每份都進 | 段落精確率 | 無答案空 |
| --- | --- | --- | --- | --- |
| 0.1 | 31/34 | 28/34 | 89% of 118 | 5/6 |
| **0.2** | **29/34** | **26/34** | **94% of 98** | **6/6** |
| 0.5 | 26/34 | 19/34 | 96% of 67 | 6/6 |
| cross_language @0.5 | lexical 0/6 → hybrid 3/6 | | | |
| conflict @0.5 | lexical 1/6 → hybrid 4/6 | | | |
| 每題檢索中位 | 0.19 s（含 pool+rerank） | | | |
| 建索引 | 約 25–35 s（673 段；與問答同進程估） | | | |
| 20 段重排 | median **154.5 ms**，p95 **159.1 ms**（n=20） | | | |
| 服務 RSS | 約 **1.9 GB** | | | |
| 磁碟（HF cache 檔案合計） | bge-m3 ≈ **8.7 GB**；reranker-v2-m3 ≈ **4.4 GB** | | | |

Abstain 題最高分約 0.007–0.107，故 **0.2** 可隔開無關題。

### 4. Qwen3-Embedding-0.6B + Qwen3-Reranker-0.6B（本機 GPU）

`CrossEncoder` 預設 Identity，原始輸出是 logit。服務端對非 0..1 的分數做 sigmoid 後再量（見 spike 伺服器）。原始輸出：`qwen3-0.6b-eval.txt`、`qwen3-0.6b-rows.json`。

| 門檻 | 該引有進 | 每份都進 | 段落精確率 | 無答案空 |
| --- | --- | --- | --- | --- |
| 0.1–0.7 | **33/34** | **32/34** | 78–83% | 0/6 |
| cross_language @0.5 | lexical 0/6 → hybrid **5/6** | | | |
| conflict @0.5 | lexical 1/6 → hybrid **5/6** | | | |
| 每題檢索中位 | 0.34 s | | | |
| 建索引 | **23.65 s**（673 段，單獨量） | | | |
| 20 段重排 | median **196.6 ms**，p95 **202.8 ms**（n=20；修 sigmoid 前同量級） | | | |
| 服務 RSS | 約 **1.8 GB** | | | |
| 磁碟 | Embedding-0.6B ≈ **2.3 GB**；Reranker-0.6B ≈ **2.3 GB** | | | |

Abstain 題最高分仍達 0.82–0.995，**單靠門檻清不掉無答案題**（雲端 qwen3-rerank 在 0.5 時也是 0/6 空 prompt）。

## 選定

**選定：Qwen3-Embedding-0.6B + Qwen3-Reranker-0.6B。**

理由：

1. 繁中基準上召回最好（33/34、整組 32/34），跨語 5/6、衝突 5/6，高於 BGE 與字面比對，並對齊現有雲端 Qwen 路線。
2. 磁碟約 4.6 GB，明顯小於 BGE（約 13 GB），適合伺服器部署。
3. 延遲可接受（建索引 ~24 s、20 段重排中位 ~200 ms、每題檢索中位 ~0.3 s）。
4. BGE 的優點是門檻對 abstain 更乾淨（建議門檻 0.2），但召回較弱，SaaS 優先考慮品質與體積時選 Qwen3。

## 新相關度門檻

**建議 `RELEVANCE_MIN = 0.5`（Qwen3-Reranker 經 sigmoid 後的 0..1 刻度）。**

量法：同一 40 題基準庫的分數分布，支援段分數中位約 0.994，非支援中位約 0.001。門檻在 0.1–0.7 之間，題級召回幾乎不變（皆 33/34），取 0.5 與現行雲端習慣對齊，並略提高段落精確率（約 83%）。**不可沿用「未做 sigmoid 的 logit」或把雲端 0.5 當成另一個模型的同一數字而不重測。**

已知限制：無答案題無法靠 0.5 門檻清空 prompt（與 2026-11-06 雲端表在 0.5 時相同）。若產品要「無關題零段落」，需另做查詢側拒絕或改候選池，不是只調門檻。

## 結論：go

**go。** 自架 hybrid（embed+rerank）在本機 GPU 上優於字面比對，可進 SAI-368。接入形狀維持 `OpenAICompatibleEmbedding` + 同機 `/v1/embeddings` 與 `/v1/reranks`。

## 指令備註

```text
# 準備基準庫
python scripts/library_benchmark.py --spawn --prepare --answer-providers mock --keep

# 本機服務（範例）
python openai_compat_retrieval_server.py --pair qwen --port 8091

# 量測
python scripts/library_retrieval_eval.py --root <prepared> \
  --base-url http://127.0.0.1:8091 \
  --embedding-model Qwen/Qwen3-Embedding-0.6B \
  --rerank-model Qwen/Qwen3-Reranker-0.6B \
  --embedding-dim 1024 \
  --out docs/reports/sai-426/qwen3-0.6b-rows.json
```

測試指引：無。

## 後續：SAI-368 接入產品（2026-11-14）

SAI-368 把這組模型接成產品預設的檢索引擎 `local_retrieval`（ADR-108 第 3 點修訂）。上面的 `--base-url` 等參數已刪除，量測改用設定裡的引擎：

```text
# 另一個終端機：啟動 Sai 自架的檢索服務（讀 SAI_RETRIEVAL_BASE_URL，預設 http://127.0.0.1:8091/v1）
python scripts/run_local_retrieval.py
python scripts/run_local_retrieval.py --check   # 送一次向量、一次排序，確認 Sai 讀得懂

# 量測：預設量自架服務；加 --env-file 改量雲端 Qwen
python scripts/library_retrieval_eval.py --root <prepared> --out <rows.json>
```
