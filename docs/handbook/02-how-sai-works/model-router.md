# Model Router — Sai ≠ Qwen

## 白話

Sai 透過 **ModelRouter** 選「這次用哪顆引擎」。  
Qwen / GPT / Claude 都是 Provider，不是 Sai 本體。

## 圖

```mermaid
flowchart TD
  Core[Sai Core] --> MR[ModelRouter]
  MR --> A[Provider Adapter]
  A --> Q[Qwen / DashScope]
  A --> O[OpenAI]
  A --> C[Anthropic]
  A --> K[Kimi]
  A --> L[Llama4 / Groq]
  A --> M[Mock fallback]
```

**問題這張圖回答：** 為什麼文件寫「接上 Qwen」卻仍說模型可替換？

## 換模型時什麼留下？

留下：Personal Context、Knowledge、MemoryRecord、Runtime History、Proposals…  
不應依賴：某一家模型內部的隱藏對話記憶。

## 金鑰

本地 Settings（`/settings`）→ runtime → `.env.local`。瀏覽器不保存明文金鑰。

## 技術細節

- `sai/models/routing.py`、`sai/models/providers/*`
- 設定：`config/models.yaml`（**不含** API key）
- 狀態：router **VERIFIED**；各雲端 Provider 依帳單可能為 UNVERIFIED_EXTERNAL
