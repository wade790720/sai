# SAI-422 跨區域連結：用正式模型確認做法 A 與 F（受阻：正式模型沒有免費額度）

Owner 2026-11-13 決定：做跨區域連結的正式功能前，先用正式產品的成長模型，照事先登記確認現行做法 A，以及「成長該不該寫跨區域關係」（A 對 F）。

**結果：受阻。** 正式模型 `qwen3.8-max` 的免費額度已經用完。依本單規則，沒有寫事先登記，沒有執行任何一次實驗，也沒有改用其他模型或供應商。

## 1. 正式產品的成長模型

Library 的用途（含 activate growth）走 `config/models.yaml` 的 `library` 路由，第一個供應商是 `qwen`：

```yaml
# config/models.yaml 第 236–237 行
  library:
    - qwen
```

`qwen` 的預設模型與 GENERAL 鏈的第一個模型都是 `qwen3.8-max`：

```yaml
# config/models.yaml 第 118 行
    model: "qwen3.8-max"
# config/models.yaml 第 127 行
      GENERAL: ["qwen3.8-max", "qwen3.7-max-preview", "qwen3.7-max-2026-06-08", ...]
```

所以正式模型是 `qwen` 的 `qwen3.8-max`。

## 2. 試用呼叫

2026-11-13 21:05:31（+08:00），一次呼叫：

- 路線：harness 用的同一條路（`sai.models.provider_chain.walk`），供應商 `qwen`，模型只給 `qwen3.8-max`，不往鏈的下一個模型走。
- 請求：「Reply with exactly: OK」，`max_tokens` 8，溫度 0。
- 暫存的 `SAI_ROOT`，不碰 `data/`，不碰 8787。金鑰從 Owner 的 `.env.local` 讀進行程環境，沒有寫進任何檔案。

結果：

| 項目 | 值 |
| --- | --- |
| 狀態 | `error` |
| 錯誤碼 | `QUOTA_EXHAUSTED` |
| 供應商訊息（節錄） | The free quota has been exhausted. |
| 回答、用量 | 空的、沒有 |

這與 SAI-409 第 5.3 節 17:23 的試用結果相同（當時 `qwen3.8-max` 已是 `QUOTA_EXHAUSTED`）。

## 3. 沒有做的事

- 沒有寫第 1 到 5 節的事先登記（A × 3、F × 3、種子 422、判定規則）。正式模型能用時才寫，並在第一次執行前推送。
- 沒有執行實驗，沒有盲評，沒有計分。
- 沒有試 GENERAL 鏈裡的其他模型，也沒有改用付費或其他供應商。本單只授權正式模型的免費額度。
- harness 與測試沒有改動。

## 4. 需要 Owner 決定

要繼續這個確認，有下列選擇（Owner 擇一）：

1. 等 `qwen3.8-max` 恢復額度，或開啟它的付費使用，再用同一張單重跑。
2. 指定另一個模型當「正式模型」，例如 GENERAL 鏈裡還有免費額度的模型（要先試）。這會改變「正式模型」的定義，要寫進事先登記。
3. 先把 `config/models.yaml` 的正式成長模型改成實際會用的模型，再用它確認。

在這之前，SAI-421 的結論（A 在 `gpt-6.1-sol` 上通過）不能推到正式模型。

測試指引：無
