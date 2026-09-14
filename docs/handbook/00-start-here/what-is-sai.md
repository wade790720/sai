# Sai 是什麼？

**狀態標籤：** 本頁是產品說明（VISION + CURRENT 分開標示）

## 一句話

Sai 是**個人認知作業系統**（Personal Cognitive Operating System）。

它不是：

- 另一個 ChatGPT 前端
- 綁死某一家模型（Qwen / GPT / Claude / Gemini…）的產品
- 只會存筆記的「第二大腦」App

## 用比喻理解

| | 第二大腦（Second Brain） | 認知作業系統（Cognitive OS） |
|--|--|--|
| 做什麼 | 儲存你知道的事 | **使用**你知道的事來思考與決策 |
| 感覺 | 精美筆記庫 | 跟著你一起成長的個人世界 |
| 換模型時 | 往往要重來 | **記憶與身份留在 Sai** |

產品方向金句（概念隱喻，不是要求做成電子生態缸 UI）：

> **See your world. Grow your world. Act through your world.**  
> 看見你的世界 · 成長你的世界 · 透過你的世界行動

## Sai ≠ 基礎模型

Qwen、GPT、Claude、Gemini 等，在 Sai 裡被視為**可替換的認知引擎**（replaceable engines）。

Sai 自己是圍繞這些引擎的**持久個人認知系統**：身份、情境、知識、經驗、執行紀錄、自我檢視與改進提案。

```mermaid
flowchart LR
  User[使用者] --> SaiCore[Sai Core]
  SaiCore --> Router[ModelRouter]
  Router --> Qwen[Qwen]
  Router --> GPT[OpenAI]
  Router --> Claude[Anthropic]
  Router --> Other[未來 Provider]
  SaiCore --> Memory[Sai 擁有的記憶與知識]
```

**問題這張圖回答：** 為什麼換模型不該等於換掉整個 Sai？

## 它想幫助你做什麼？

Sai 意圖建立並連結關於：

- **你**（Self）
- **你的世界**（World）
- **知識**（Knowledge）
- **目標**（Goals）

的演化中模型，以協助：理解、決策、風險管理、行動、學習、成長。

（四模型在 SPEC 中多為 **DESIGNED / 未完整實作**——見「願景」與 `/docs/state`。）

## 它不是什麼（SPEC）

SPEC 明確列出 Sai **不是**：chatbot、llm-wrapper、dashboard、single-agent、single-model、只做遊戲助手、只做 coding 助手、盲從的 yes-man。

## 下一步

- 為什麼需要它？→ [why-sai-exists](./why-sai-exists.md)
- 現在 MVP 能做什麼？→ [mvp-in-5-minutes](./mvp-in-5-minutes.md)
