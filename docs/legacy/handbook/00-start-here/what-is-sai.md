# Sai 是什麼？

**狀態標籤：** 本頁是產品說明

## 一句話

Sai 是一套 **個人認知成長系統**（Personal Cognitive OS）。

一個會逐漸理解你、記住你的經驗、連結你的知識，
基於你的知識點拓展你未知的領域，並協助你做出更好決策與採取行動的個人 AI 系統。


## Sai 真正想實現的是四件事：

1. Remember (持續記得)：了解你的背景、偏好、目標、經驗與長期脈絡。
2. Recall (適時喚回)：在真正需要的時候，找回相關知識和過去經驗。
3. Synthesize (連結與重組)：將分散的知識、資訊與經驗整合為新的理解。
4. Evolve (改善認知與行動)：從真實結果中學習，改善未來的判斷與建議。


Sai 圍繞大型模型引擎的**持久個人認知系統**：身份、情境、知識、經驗、執行紀錄、自我檢視與改進提案。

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

## 下一步

- 為什麼需要它？→ [why-sai-exists](../../../handbook/what-is-sai.md)
- 初衷、邊界與現況：[核心憲章](../../../handbook/core-charter.md)
