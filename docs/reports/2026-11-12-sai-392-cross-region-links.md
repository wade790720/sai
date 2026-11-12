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

## 2. 測試語料與預期清單

語料在 `tests/fixtures/cross_region/corpus.yaml`，在任何模型輸出之前手寫完成（見本段的提交時間）。

- 4 個區域：西洋棋（`chess`）、心理學（`psych`）、博弈論（`game`）、哲學（`stoic`）。西洋棋對應 Owner 的例子。
- 每個區域 3 份短來源，共 12 份。每份 3 段，共 36 段。段落編號寫成 `來源#P段`，例如 `chess-2#P2`。
- 閱讀順序固定，四個區域輪流（`order` 欄位）。兩種做法用同一個順序。
- 語料刻意讓多數預期連結**沒有共用詞**。例如 `chess-2#P2`（犯錯後冒險搶回子力）和 `psych-1#P2`（面對確定損失時更願意冒險）講的是同一件事，但用字不同。

### 2.1 應該出現的跨區域連結（12 條）

| ID | 一端 | 另一端 | 類型 | 理由 |
| --- | --- | --- | --- | --- |
| E1 | chess-2#P2 | psych-1#P2 | APPLIES_TO | 犯錯後冒險搶回子力，是面對確定損失時更願意冒險的實例。 |
| E2 | chess-2#P1 | psych-2#P1 | APPLIES_TO | 時間壓力下只算一兩步，是注意力窄化的實例。 |
| E3 | chess-2#P3 | stoic-1#P1 | ANALOGOUS_TO | 棋盤不記得過去；已發生的事不在控制之內。 |
| E4 | chess-3#P1 | game-1#P1 | SPECIALIZES | 西洋棋是零和賽局的例子。 |
| E5 | chess-3#P2 | game-1#P2 | APPLIES_TO | 引擎搜尋是極小化極大定理的應用。 |
| E6 | chess-3#P3 | game-3#P3 | APPLIES_TO | 選讓真人難應付的走法，就是考慮有限理性。 |
| E7 | chess-1#P2 | psych-1#P1 | APPLIES_TO | 不肯棄兵是損失趨避。 |
| E8 | chess-1#P3 | psych-3#P1 | APPLIES_TO | 記兵型與計畫，就是用組塊記憶。 |
| E9 | psych-2#P3 | stoic-1#P2 | ANALOGOUS_TO | 重新解讀生理反應；困擾來自看法。 |
| E10 | psych-3#P3 | stoic-2#P3 | ANALOGOUS_TO | 失敗是資訊；發生的事是成長的材料。 |
| E11 | chess-1#P3 | stoic-3#P1 | APPLIES_TO | 背譜涵蓋不了新走法，要靠實踐智慧。 |
| E12 | stoic-2#P1 | game-1#P2 | ANALOGOUS_TO | 預想最壞情況；在最壞情況下取最大收益。 |

方向不計。類型不同但合理，仍算找到。

### 2.2 不該相連的段落組（12 組）

`psych-1#P3`–`stoic-2#P2`、`game-2#P1`–`psych-3#P2`、`chess-3#P1`–`psych-3#P2`、`game-3#P2`–`chess-2#P1`、`stoic-3#P3`–`game-1#P2`、`psych-1#P1`–`stoic-3#P1`、`game-2#P2`–`psych-2#P1`、`chess-1#P1`–`stoic-1#P1`、`game-1#P3`–`psych-2#P2`、`stoic-2#P3`–`game-3#P2`、`psych-3#P1`–`game-2#P3`、`chess-3#P2`–`psych-1#P3`。

其中 `chess-1#P1`（主動權）–`stoic-1#P1`（控制二分法）是陷阱：字面上都談「控制」，內容無關。

### 2.3 五個問題

| ID | 問題 | 好的回答會用到的區域 |
| --- | --- | --- |
| Q1 | 我下棋時一犯錯就接連崩盤，該怎麼辦？ | 西洋棋、心理學、哲學 |
| Q2 | 為什麼很多業餘棋手不願意棄兵？ | 西洋棋、心理學 |
| Q3 | 下棋能教我哪些人生中做決策的道理？ | 西洋棋、博弈論、哲學 |
| Q4 | 比賽前很緊張，怎麼調整心態？ | 心理學、哲學、西洋棋 |
| Q5 | 背開局有用嗎？要怎麼練才會真的變強？ | 西洋棋、心理學、哲學 |

### 2.4 樣本小的限制

12 份來源、12 條預期連結只能證明**機制**。一條連結就佔找回率約 8 個百分點。結論不能外推到 Owner 的真實資料，真實資料的驗收是後續工單（SAI-301）。

## 3. 門檻（在執行之前寫下）

本段在任何模型執行之前提交。兩種做法用同一套算法。**候選做法三項全部達標，才算通過。**

### 3.1 名詞

- **區域**：概念的區域，就是它長出來的那份來源的區域。
- **跨區域連結**：成長出的一條關係，兩端概念的區域不同。
- **一端的原文依據**：該端概念的成長紀錄裡有一句通過段落檢查的原文，而且這句原文能在語料裡對應到唯一一段（正規化後的子字串比對）。
- **有依據的連結**：兩端都有原文依據。少任何一端，就是**假設**，永遠不算正確。
- **命中預期**：有依據的連結，兩端段落正好是某一條預期連結的兩段（方向不計）。
- **違規**：有依據的連結，兩端段落正好是某一組「不該相連」的段落。

### 3.2 正確的判定

- 命中預期：正確。
- 違規：錯誤。
- 其他有依據的連結：人工判定。規則：把兩端段落並排讀，若兩段合起來支持這條關係與它的類型，判為正確；`RELATED_TO` 只要兩段確實相關即可。每一條的判定與兩端原文都列在第 6 節。
- 假設：不正確。

### 3.3 三個門檻

| 項目 | 算法 | 門檻 |
| --- | --- | --- |
| 連結正確率 | 正確的跨區域連結 ÷ 全部跨區域連結（含假設） | ≥ 0.70，且違規 ≤ 1 條 |
| 預期連結找回率 | 至少被一條有依據的連結命中的預期連結 ÷ 12 | ≥ 0.50（至少 6 條） |
| 回答引用的區域數 | 每個回答裡有效引用的條目，其區域去重後的個數 | 5 題平均 ≥ 2.0，且至少 4 題 ≥ 2 |

- 正確率的分母若是 0（一條跨區域連結都沒長出），正確率記為「無」，該項不達標。
- 回答的引用：提示裡每個條目有編號 `[K1]`、`[K2]`……，條目帶有區域。回答裡出現、且確實在提示裡的編號才算有效引用。條目可以是概念、關係或原文段落；關係條目的區域算兩端的區域。

### 3.4 兩種做法要比的是什麼

- 現行做法：直接呼叫正式程式。成長用 `GrowthService.from_activated_source`（含 `existing_context` 的 24 筆字面挑選）；回答用 `GrowthService.recall`（字面比對，最多 4 筆，不沿關係走）。
- 候選做法：只存在 harness 裡。新概念與整張網做語意比對，把最相近的既有概念送給模型判斷關係類型；回答時用語意比對找起點，再沿關係往外走一到兩步。
- 兩者用同一個模型、同一個回答提示、同一個閱讀順序。差別只在「給模型看哪些既有概念」與「回答前帶進哪些條目」。
