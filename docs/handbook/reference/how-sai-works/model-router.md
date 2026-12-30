最後對照程式碼：2026-10-28，Router #25 / PR #27

# Model Router

## 白話

模型是可以替換的引擎，不是 Sai 本體（ADR-002）。`ModelRouter`（`sai/models/routing.py`）決定這一輪用哪個供應商與哪個模型（ADR-023）。

## 兩層選擇

1. **外層選供應商。** 順序依能力而定，例如 GENERAL 是 anthropic、openai、kimi、groq、qwen、local。
2. **內層選模型。** 一個供應商可以有一條模型鏈 `model_chain`（ADR-077）。

目前只有 qwen 有鏈：

| 能力 | 模型鏈 |
|------|--------|
| GENERAL | qwen3.8-max → deepseek-v4-pro → glm-5.2 → glm-5.1 |
| CODING | kimi-k2.7-code → qwen3.8-max |

## 失敗時怎麼走（SPEC `model_chain.on_failure`）

- 額度用完、帳單、模型無效、限流或暫時錯誤：換同一供應商的下一個模型。
- 檔案庫的整理工作遇到逾時、連線中斷或供應商的 5xx 錯誤時，不換模型，那次呼叫就停止：請求可能已經處理並計費（SPEC `model_chain.routing`）。
- 金鑰錯誤或未設定：跳過整條鏈，換下一個供應商。
- 鏈有兩個以上模型時，請求本身錯誤（INVALID_REQUEST）會直接回傳錯誤。
- Sai 不計算免費額度，也不因為用量或到期日先跳過模型。供應商回覆額度用完時，那個模型先冷卻 30 分鐘。冷卻結束後，對話仍會先跳過它，直到它再次回答。

每次換模型都會記在 `model_switches`，回答的「詳細」裡會多一行說明。

圖：兩層選擇與失敗時的走法。隱私檢查在最外面，所以不允許的供應商連同它的鏈都不會被呼叫。

```mermaid
flowchart TB
  REQ[這一輪：能力 + 隱私等級] --> PF{隱私白名單<br/>local_only / balanced / any}
  PF -->|不允許的供應商整個跳過| PV[供應商順序<br/>例：anthropic → openai → kimi → groq → qwen → local]
  PV --> P1[供應商 A：單一模型]
  PV --> P2[供應商 qwen：模型鏈<br/>m1 → m2 → m3]
  P2 -->|額度、帳單、限流、暫時錯誤：換下一個模型| P2
  P2 -->|金鑰錯誤或未設定：跳過整條鏈| NEXT[下一個供應商]
  P1 -->|失敗| NEXT
  P1 -->|成功| OK[回答 + model_switches 一行說明]
  P2 -->|成功| OK
  NEXT -->|都不行| ERR[回傳錯誤，不偷用 mock]
```

## 隱私等級

`config/models.yaml` 的 `privacy_preference` 有三級：

| 等級 | 允許的供應商 |
|------|--------------|
| local_only | mock、本機模型、hermes |
| balanced | 本機加上雲端供應商（預設） |
| any | 同 balanced |

隱私檢查在供應商層，不允許的供應商不會被呼叫，它鏈上的模型也不會（ADR-077 第 4 點）。沒有可用供應商時，Sai 回傳錯誤，不會偷偷改用 mock。剛啟動時，如果本機模型從來沒有回答過，Sai 會先等它的檢查做完，最多 15 秒。等完只會用本機模型，不會改送到雲端。自訂服務在另一台電腦上時，只有沒有別的服務可用，才會等它。

`allow_fallback=false` 表示只用一個供應商的一個模型。若同時指定 `provider=X`，就只能呼叫 X。X 停用、未設定、不符合條件、無法使用、冷卻中或呼叫失敗時，回傳既有的不可用或錯誤結果，不改用其他供應商、mock 或本機模型，開發模式也遵守這項限制。沒有指定供應商時，仍依原規則找第一個可用供應商。

`only_providers` 與隱私白名單是額外限制，取交集，不擴大範圍。關閉 fallback 時不做配額預切換，指定模型的實際配額錯誤會直接回傳（ADR-077）。工程測試使用模擬供應商與隔離資料，不代表真模型產品驗收。

## 換模型時什麼留下

Personal Context、Knowledge、Outcome 與 Runtime History 都在 Sai 自己的檔案裡（ADR-004），換模型不會帶走它們。

## 金鑰

在 V4 設定頁輸入金鑰。runtime 把金鑰寫進 `.env.local`，瀏覽器不保存金鑰，`config/models.yaml` 也不放金鑰。
