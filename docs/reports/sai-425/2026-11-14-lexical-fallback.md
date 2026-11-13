# SAI-425 現況

記錄日：2026-11-14。這一段只描述改程式之前的畫面。沒有對 Owner 的 8787 截圖，也沒有寫入真實 `data/`。下面的句子來自當時的翻譯檔與元件。

## 對話這一輪

`hybrid_retriever.retrieve()` 在向量或排序呼叫失敗時回傳 `{mode: lexical, reason: provider_error}`。接下來 60 秒的輪次回 `{mode: lexical, reason: provider_resting}`。

這份紀錄進 `run_summary.retrieval`，也進 `CORE_CONTEXT_ASSEMBLED` 事件。它沒有寫進助理訊息的 `metadata`，`replyMetadata` 也不讀它。

`UsedLine` 與 `AssistantMessage` 沒有對應這個 reason 的句子。這一輪回答照常出現。人看不到「這輪改用字面比對」、原因，或下一步。

額度用完、金鑰被拒、等候逾時，在這裡都是同一個 `provider_error`。`config/models.yaml` 的 `retrieval.timeout_seconds` 是 10。逾時被包成一般的 `EmbeddingError`，reason 仍是 `provider_error`。

`explicit_selection`（問這份）也是字面比對，同樣沒有額外句子。混合檢索成功時，畫面也沒有額外句子。

## 檔案庫「用語意找資料」

`GET /v1/library/retrieval` 的 `problem` 只解釋同意本身。已開啟且 `problem` 為 null 時，畫面是：

> 已開啟，有效到 {日期}。已送出約 {已用} 字，上限約 {上限} 字。

> 到期前都有效。要停止，按「關閉」，下一輪對話就不再送出任何文字。

同意出問題時才換句子，例如「上次的同意已用完額度，現在只比對字面。要繼續，請再同意一次。」沒有設定嵌入服務時是 404，句子是「還沒有設定嵌入服務，或服務缺少金鑰，所以現在無法開啟。補上之後，要重新啟動 Sai，這裡才能開啟。」

供應商在同意仍有效時拒絕呼叫，這張卡片維持「已開啟」。它不讀這一輪的 `provider_error`。

## 改動

沒有截圖。畫面句子以翻譯檔為準。

HTTP 邊界把供應商回應分成 `QUOTA_EXHAUSTED`、`AUTH_FAILED` 或 `NOT_CONFIGURED`、`TIMEOUT`。檢索把它們記成 `quota_exhausted`、`missing_key`、`timeout`。其餘失敗仍是 `provider_error`，畫面不加句子。

`run_summary.retrieval` 仍是完整追蹤。助理訊息與聊天回應只在這三個原因時帶 `retrieval: {mode: lexical, reason}`。`GET /v1/library/retrieval` 多一個 `fallback`，同意仍算開啟。混合檢索再次成功後 `fallback` 回到 null。`explicit_selection` 不顯示。排序與選取沒有改。

對話這一輪：

- 額度用完：「這一輪只用字面比對找檔案庫，沒有用語意。嵌入或排序的額度用完了。可以到「設定」看這個服務，或等額度恢復後再問一次。」
- 沒有可用金鑰：「這一輪只用字面比對找檔案庫，沒有用語意。嵌入服務沒有可用的金鑰。請到「設定」補上金鑰，重新啟動 Sai 後再問一次。」
- 逾時：「這一輪只用字面比對找檔案庫，沒有用語意。嵌入或排序超過 10 秒沒有回應。稍後再問一次。」

檔案庫狀態用同一組原因，開頭改成「現在的提問只用字面比對找檔案庫，沒有用語意。」後面的原因與下一步相同。
