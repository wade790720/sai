# SAI-682 調查：沒被用到的推論能不能自動淡出

**日期：** 2026-12-19
**基準。** `b73b6e86`（加上待合併的 SAI-676 `c4dbb7f8` 與 SAI-677 `46d81194`）
**結論。** 有使用訊號，但只是每則回覆的附帶紀錄，候選本身不知道自己多久沒被用。真實資料裡 353 個可召回的候選，0 個被對話召回過。現在照時間淡出，會把全部候選一起淡出。建議先不做，後續工單建議排 Backlog，等對話量夠再開。

程式位置都在這個 worktree 的 `b73b6e86` 上核對過。SAI-677 合併後，`sai/runtime/context.py` 第 30 到 394 行加 1（多一行 import），第 398 行以後加 3（再把一行改成三行）。本報告引用的行號都不在 30 到 394 之間。工單寫的 `context.py:651-656` 現在是 650-655，SAI-677 合併後是 653-658。

## 問題一：候選在對話檢索時有沒有記下「用過」

有，但形式是「這則回覆的提示詞放了哪些候選」，不是候選身上的使用紀錄。

1. 召回。`sai/runtime/context.py:650-655` 每回合呼叫 `self.growth.recall(request.input)`，轉到 `sai/runtime/growth_service.py:383-386` 的 `retrieve_candidates`（`sai/runtime/candidate_recall.py:67-141`）。最多 4 個（`candidate_recall.py:28`），分數門檻 2.0（`candidate_recall.py:30`），只取 CONCEPT 與 RELATION（`candidate_recall.py:36`），狀態限 CANDIDATE、OBSERVED、CONFIRMED（`candidate_recall.py:38`）。
2. 記下。`context.py:742` 把召回結果寫成 `candidates_used=[i.to_ref() ...]`，每筆只有 `id`、`kind`、`status`（`candidate_recall.py:63-64`）。`sai/runtime/turn_service.py:107` 放進這次 run，`sai/runtime/turn_finalize.py:236`（降級回覆）與 `turn_finalize.py:371`（正常回覆）放進回覆的 metadata。
3. 存下。`sai/runtime/thread_service.py:189` 與 `thread_service.py:295` 把 `candidates_used` 寫進助理訊息的 metadata，落在 `data/conversations/messages.jsonl`（`sai/runtime/conversation.py:170`）。時間是訊息的 `created_at`（`conversation.py:75`）。
4. 研究回合另外記一筆。`sai/runtime/research_service.py:566-574` 對每個召回的候選寫一筆 `acquisition_mode="CANDIDATE_RECALL"` 的研究紀錄。

缺的部分：

- 候選身上沒有使用時間或次數。`KnowledgeCandidate`（`sai/cognition/candidates.py:142-167`）只有 `created_at` 與自由格式的 `metadata`。候選相關程式找不到 `last_used`、`use_count`、`helpful` 之類的欄位。可以參考的做法在畫線摘錄：`sai/runtime/daily.py:399-418` 的 `pick_recall` 讀 `last_recalled`（每個摘錄最後一次被每日回想的日期），由 `sai/runtime/daily_service.py:265` 傳入。要知道一個候選最後一次被用是什麼時候，只能掃完整個 `messages.jsonl`。
- 「用過」的意思是「放進了提示詞」，不是「回答依靠了它」。候選不能被引用成 `[S#]`（`candidate_recall.py:249-257` 的提示詞說明），所以拿不到比「放進提示詞」更強的訊號。
- 成長流程去重時的召回不記。`growth_service.py:338-347` 的 `existing_context` 也呼叫 `retrieve_candidates`，給萃取模型看「已經有這個」，這次使用沒有留下紀錄。
- ADR-084 第 6 點要求回饋訊號存成「type、target、source、context、time」。現在的紀錄可以推出 target（候選 id）、context（訊息與 thread）、time（訊息時間），type 只有隱含的 USED，沒有獨立的訊號存放處。ADR-084 也明說這個 ADR 不決定每種訊號可以更新哪個判斷，所以用 USED 來淡出是新的規則，要 Owner 同意。

### 已經存在的隱性淡出

`candidate_recall.py:86` 召回時只看 `store.list(owner=owner, limit=2000)`，也就是這個 owner 最新的 2000 個候選 id，這 2000 個包含 EVIDENCE 與 REINFORCEMENT 紀錄（`candidates.py:486-507`）。狀態改變會新增一列，但不重複計數，也不讓 id 往前排。候選多到超過 2000 個以後，較舊的候選不管對錯、有沒有被用，都不會再被召回，畫面上也看不出來。真實資料現在 500 筆，還沒碰到。這一項記在 followups.md，不在這張工單修。

## 問題二：真實資料量測

用 `data/` 唯讀計數，腳本與完整輸出在 `.audit/sai-668-682/evidence/sai-682/`（`measure_used.py`、`measure-real-data.txt`）。

| 項目 | 數字 |
| --- | --- |
| 候選（每個 id 取最新一列） | 500 |
| 可召回的 CONCEPT 與 RELATION | 353（全部是 CANDIDATE） |
| 助理訊息 | 7，全部帶 `candidates_used` 欄位（2026-11-13 到 2026-12-07） |
| 被召回過的候選 | 0 |

7 則訊息裡，2026-11-13 的 4 則早於任何 CONCEPT 或 RELATION 候選（第一個建立於 2026-12-07T22:34Z）。只有 2026-12-07 23:02 到 23:03Z 的 3 則有機會召回候選，當時有 180 個。所以「0 次召回」其實只是 3 個回合的結果。候選幾乎都由匯入產生，對話很少。用「多久沒用」來淡出，在這個比例下等於把所有候選一起淡出，分不出錯的與還沒被問到的。

## 問題三：淡出規則與估工

訊號存在，所以照工單走「若有」這一支，提出規則並估工。

### 淡出規則（草案）

1. 範圍。只看 CANDIDATE 與 OBSERVED 的 CONCEPT、RELATION。CONFIRMED 是那個人接受的東西，Sai 不自己淡出。SAI-677 的 ADMITTED Self 陳述存在個人脈絡，不是這個候選存放處，不在範圍內。
2. 最後一次接觸。取三者最新的一個：候選的 `created_at`、最後一筆指向它的 REINFORCEMENT、最後一則 `candidates_used` 含它的助理訊息。REINFORCEMENT 列由 `sai/cognition/capabilities.py:465-481` 的 `strengthen` 寫入，時機是萃取模型指名一個已有的概念。同義詞命中走另一條路（`candidates.py:268-272` 呼叫 `candidates.py:343-356` 的 `_reinforced`）：它用同一個 id、同一個 `created_at` 改寫原本那一列，只合併來源與別名，加一次 `metadata.synonym_hits`，不寫 REINFORCEMENT 列，也不留時間。
3. 門檻同時算時間與對話量。最後一次接觸之後過了 60 天，而且這個 Workspace 在這段時間至少有 100 則助理回覆，才算淡出。只算天數會像上面的量測一樣全部淡出。
4. 淡出是讀取時的判斷，不寫狀態。`candidates.jsonl` 只能新增列（`candidates.py:509-545` 的 `set_status` 每次加一列），`ALLOWED_TRANSITIONS`（`candidates.py:82-87`）也沒有 retired 或 archived。讀取時判斷，就不用新增狀態、不用搬資料，門檻改了馬上生效。淡出的候選不進對話召回，也不在星圖預設畫面。它還在 `candidates.jsonl`，成長流程去重時照樣看得到，所以同一個概念不會再長出一份。
5. 復原。今天的程式裡，能讓淡出的候選回來的只有兩條路。一是萃取模型從新來源指名這個概念，`strengthen` 寫一筆 REINFORCEMENT，等於重新接觸。二是那個人在星圖按「對」。同一個概念用同義詞再長出來時，`_reinforced` 不留時間，照現在的程式不會復原。後續工單要在 `_reinforced` 記下接觸時間（例如 `metadata.last_reinforced_at`），規則第 2 點也讀它，否則就明寫同義詞命中不復原。那個人在星圖按「對」，就變成 CONFIRMED，不再適用淡出。`sai/knowledge/claims.py:835-840` 的 archive 與 restore 帶 `prior_status`，是另一種可復原的做法，但要新增狀態，這裡不採用。

### 要加什麼、加在哪

- 新模組 `sai/runtime/candidate_use.py`：啟動時掃一次 `messages.jsonl`，建 `{候選 id: 最後召回時間}` 與每個 Workspace 的回覆數，之後在 `thread_service.py:179-205` 寫助理訊息時更新。約 60 行。
- `retrieve_candidates`（`candidate_recall.py:89-93`）與星圖節點清單（`growth_service.py:397` 起的 `list_knowledge_nodes`）各加一個淡出判斷。
- SPEC `knowledge_growth` 記下規則。新 ADR 補 ADR-084 第 6 點，寫明 USED 只能用來淡出未確認的候選，並逐一對照現行 ADR（特別是 ADR-134 第 7 點與 ADR-112 的五種狀態）。
- `_reinforced`（`candidates.py:343-356`）在同義詞命中時記下接觸時間。
- 測試：門檻兩個條件各自不成立時不淡出、REINFORCEMENT 與同義詞命中讓它回來、CONFIRMED 永遠不淡出、星圖與召回結果一致。

估工 1.5 天。成本是啟動時多掃一次 `messages.jsonl`，現在 7 則訊息，以後幾千則也只是一次線性讀取。

## 重要決定

- 不建議現在做。真實資料只有 3 個回合可能召回候選，結果 0 次，淡出規則沒有資料可以校準。錯的候選目前靠 SAI-676 的「不對」處理，那是那個人親自修正，比沒被用到更準。
- 淡出用讀取時判斷，不新增狀態。原因寫在規則第 4 點。
- 門檻用「天數加回覆數」兩個條件。原因寫在規則第 3 點。60 天與 100 則是起始值，開工前應該用屆時的真實資料重量。

## 後續工單

**標題。** 候選知識：長時間沒被對話用到的推論淡出

**狀態建議。** 建議排 Backlog，Notion 工單還沒開。開工條件是真實資料累積到 500 則以上的助理回覆，並且 Owner 同意新 ADR。

**完成條件。**

- 新 ADR 補 ADR-084 第 6 點，寫明 USED 訊號只用來淡出 CANDIDATE、OBSERVED 的概念與連結，並逐一對照現行 ADR。
- 淡出是讀取時判斷，不寫新的狀態列。淡出的候選不進對話召回，也不在星圖預設畫面。
- 新的 REINFORCEMENT 讓候選回到召回範圍。CONFIRMED 不受影響。
- 同義詞命中要記下接觸時間（例如 `_reinforced` 寫 `metadata.last_reinforced_at`），淡出規則讀它，讓同義詞命中也能復原。不做的話，ADR 與 SPEC 要明寫同義詞命中不復原。
- 開工前用當時的真實資料重量一次，記下門檻怎麼選。
- 測試涵蓋門檻兩個條件、復原、CONFIRMED 不淡出。SPEC `knowledge_growth` 更新。

**估工。** 1.5 天。
