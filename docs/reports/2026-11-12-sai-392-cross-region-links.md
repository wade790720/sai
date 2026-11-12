# SAI-392 跨區域連結實驗

Owner 的方向（2026-11-12）：知識要自己長大，並且跨區域相連。一份來源是樹苗，長出概念，概念再接上別的區域的概念。本報告回答一個問題：Sai 現在能不能長出有依據的跨區域連結，並在回答時用到？

本報告分段寫成，每段各自提交，提交順序就是寫作順序：

1. 現況說明（本段）。
2. 測試語料與預期清單。
3. 門檻（在任何模型輸出之前）。
4. 現行做法的量測。
5. 候選做法的量測。
6. 比較、成本、結論與後續工單。

## 1. 現況說明

以下每一點都附 `檔案:行號`，行號以 main `6228381c` 為準。

### 1.1 成長時，模型看得到哪些既有概念

- 上限是 24 個。`sai/cognition/growth_engine.py:82` 定義 `MAX_EXISTING_SHOWN = 24`，`growth_engine.py:680` 只把前 24 筆寫進提示。`sai/runtime/growth_service.py:71` 另有 `MAX_EXISTING_CONTEXT = 24`，兩者數值相同。
- 清單由 `GrowthService.existing_context`（`growth_service.py:382-407`）產生，`growth_service.py:181` 把整份輸入文字傳給它。挑選分兩段：
  1. 先用 `retrieve_candidates` 對**這份來源的全文**做字面比對（`growth_service.py:389-399`），門檻是 `DEDUP_MIN_SCORE = 1.0`（`sai/runtime/candidate_recall.py:49`），也就是至少共用一個詞。
  2. 不滿 24 筆時，再按儲存順序補上已啟用知識包裡的概念（`growth_service.py:401-406`），不看相關性。
- 字面比對的分數是兩邊共有詞的個數（`candidate_recall.py:135`），詞來自 `scoring_tokens`（`sai/runtime/lexical_bridge.py:139-141`）。沒有語意比對。
- 提示裡每個既有概念只有一行：`id — 名稱 (狀態)`（`growth_engine.py:679-681`、`growth_service.py:399`）。沒有說明文字，也沒有它來自哪份來源、哪個區域。
- 這份清單的用途寫在提示標題：「prefer use_existing over a new concept」（`growth_engine.py:678`）。它的設計目的是**去重**，不是找連結。`candidate_recall.py:45-49` 的註解也這樣說。
- 關係的兩端必須是清單裡的 id 或本次新建的概念（`growth_engine.py:265`），而且 `propose_relation` 會拒絕未知的端點（`sai/cognition/capabilities.py:440-442`）。所以模型**看不到的概念，就不可能被連上**。
- 提示裡有一句「A meaningful cross-domain link」值得保留（`growth_engine.py:256`），但沒有任何機制把別的區域的概念送到模型面前。

**推論的驗證**：Fable 推斷「24 個既有概念用字面相近挑選，不同區域的概念很難被看到」。程式碼支持這個推斷。下棋來源與心理學來源若沒有共用詞，心理學的概念不會出現在清單上。第 4 節會用數字確認。

### 1.2 對話時，帶進提示的候選概念與關係

- 上限是 4 個（`candidate_recall.py:39` `MAX_CANDIDATES = 4`），門檻是至少共用兩個詞（`candidate_recall.py:43` `MIN_SCORE = 2.0`）。
- 呼叫點：`sai/runtime/context.py:649-654` 呼叫 `GrowthService.recall`（`growth_service.py:421-424`），再由 `format_candidates`（`candidate_recall.py:217-264`）排成「Candidate Knowledge」區塊。
- 可召回的種類是概念與關係（`candidate_recall.py:55`）。被拒絕的不會出現（`candidate_recall.py:59`）。
- 計分只看候選自己的文字：標題、名稱、別名、說明、notes（`candidate_recall.py:122-135`）。從最新的 2000 筆裡挑（`candidate_recall.py:112`、`sai/cognition/candidates.py:487-497`）。
- **不會沿著關係往外找。** 一個概念被選中，與它相連的概念不會跟著進來。一條關係被選中，只有它自己的 notes 進提示，兩端概念的說明不會進來（`candidate_recall.py:148`、`245`）。
- 已啟用的知識包（Workspace Knowledge）走另一條路：`sai/runtime/knowledge_retriever.py:263-268` 把包裡的關係當成一般物件做字面或混合檢索，同樣不沿關係展開。`sai/runtime/hybrid_retriever.py` 的語意檢索只用在這條路上（`hybrid_retriever.py:193`，候選來自 `self.lexical.candidates`，也就是知識包），不碰成長出的候選。

### 1.3 關係的類型與狀態在哪裡寫入、在哪裡讀取

寫入：

- 唯一的寫入點是 `CognitivePlane.propose_relation`（`capabilities.py:428-467`），由成長引擎呼叫（`growth_engine.py:438-455`）。
- 類型由模型提供，必須是 `RelationType` 的 15 種之一（`sai/knowledge/models.py:68-83`、`capabilities.py:443-449`），沒給時是 `RELATED_TO`（`growth_engine.py:448`）。
- 狀態一律寫成 `HYPOTHESIZED`（`capabilities.py:456`）。全專案沒有任何程式把關係的狀態改成 `SUPPORTED` 或 `VERIFIED`（以 `RelationStatus\.` 與 `"HYPOTHESIZED"` 搜尋 `sai/`，只有這一處）。`RelationStatus` 的其他值（`models.py:86-93`）目前沒有用到。
- 關係的依據只有一端：成長時通過段落檢查的那句原文（`growth_engine.py:518-526`、`585-594`），來自**這次讀的來源**。另一端（既有概念）的原文在那個概念自己的候選紀錄裡，關係紀錄沒有指向它。

讀取：

- 對話召回：`candidate_recall.py:55`、`122-135`（見 1.2）。
- 圖書館的來源詳情：`sai/knowledge/library.py:851-855` 把關係顯示成「名稱、類型、名稱」。
- 星圖投影的標題與指向：`sai/cognition/projection.py:138-143`、`206-207`。
- 知識包驗證：`sai/knowledge/validator.py:163-180`，只檢查兩端存在，以及 `ANALOGOUS_TO` 不可寫成 `SAME_AS`。
- **星圖上的區域之間的線不是關係。** `sai/runtime/world_links.py:21-31` 呼叫 `shared_concepts`（`sai/runtime/versions.py:98-109`）：兩個區域之間有線，是因為同一個概念被放進兩個區域。成長出的關係完全不參與。

### 1.4 小結

| 問題 | 現況 |
| --- | --- |
| 成長時看得到別的區域的概念嗎 | 只有在字面上共用詞時。上限 24，目的為去重。 |
| 對話時會沿著關係找嗎 | 不會。最多 4 筆，字面比對，至少共用 2 個詞。 |
| 關係有兩端的原文嗎 | 只有本次來源那一端。 |
| 關係的狀態會前進嗎 | 不會，永遠是 `HYPOTHESIZED`。 |
| 星圖的區域連線用到關係嗎 | 沒有，用的是共享概念。 |
