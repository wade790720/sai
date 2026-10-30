# LIB-IDEAL-001 圖書館真模型品質基準（2026-10-30，post-002）

量尺說明、計分規則與測試集：`tests/fixtures/library_benchmark/README.md`。重跑：`python scripts/library_benchmark.py --spawn --env-file <dotenv> --answer-providers qwen`。

這份報告分成五段：實作、工程驗證、Owner 真實品質驗收、和 V1-5-ACCEPTANCE-001 的差別、量測結果。量測結果由腳本產生，前四段由執行者寫。

## 一、實作

- `tests/fixtures/library_benchmark/corpus.yaml`：100 份合成文件與金標（領域 › 主題、可靠度、近似重複、衝突配對、重複配對、同出處配對）。每筆金標都標 `authored_by: generator`。
- `tests/fixtures/library_benchmark/questions.yaml`：40 題。回想 9、長文回想 3、綜合 7、衝突 6、跨語言 6、重複 2、誤導來源 1、圖書館沒有答案 6。每題有支持段落與可機器比對的答案。
- `tests/fixtures/library_benchmark/README.md`：怎麼跑、切片怎麼用、分類怎麼算、引用評分規則 CIT-1 到 CIT-6、重複與衝突怎麼算、和 V1-5-ACCEPTANCE-001 的差別。
- `scripts/library_benchmark.py`：一個指令跑完匯入、啟用、整理、重複、衝突、問答六個階段。它記錄每個階段的秒數、等待秒數、每個供應商與模型的 token 和估計費用，以及每題實際回答的模型，並寫出本報告與同名 `.json`。`--docs`、`--questions`、`--phases` 可以只量一個切片。
- `scripts/library_benchmark_support.py`：找出「也回答得了某題，卻不在支持清單」的文件。腳本找候選，再人工判定。
- `tests/knowledge/test_library_benchmark.py`：檢查測試集本身、引用規則、支持清單完整、配對計分，並用 mock 供應商跑兩個小切片（含 `--phases answers`）。
- 這張票沒有改 Sai 的產品程式碼。

### 架構師審查後的修正（2026-10-30）

1. **金標支持清單補齊。** 腳本找候選、人工看過，新增 14 筆支持文件（Q01、Q02、Q06、Q08、Q13、Q14、Q19、Q20、Q22、Q26、Q32、Q33 等）。人工判定不算的 15 對記在腳本的 `REJECTED`。Q32 的答案改成「兩個獨立來源」：D003 與副本 D091 算一個，長文 D082 算另一個。
2. **CIT-6 放寬。** 圖書館沒有答案的題目，回答明說找不到就算對。附上「找過但沒寫到」的引用只計數，不算錯。引用是捏造的（CIT-1）或段落不在來源（CIT-2），仍然算錯。
3. **照 Owner 的模型鏈。** 不再替 Qwen 改模型或改鏈。鏈照 repo 設定：GENERAL 是 qwen3.8-max → deepseek-v4-pro → glm-5.2 → glm-5.1。報告記下每一題、每一階段實際回答的模型。
4. **Qwen 等候上限 180 秒。** 只改隔離 runtime 暫存 SAI_ROOT 裡的 `config/models.yaml` 副本，跑完還原。設定 API 只收 `model` 與 `enabled`，所以改副本。
5. **不等 Groq。** Owner 2026-10-30 決定只用 `--answer-providers qwen`。整個執行都關掉 Groq，Groq 的基準延後。
6. **額度用完就停。** 一題落到 mock 記成一列；連續三題落到 mock，問答停下並列出用完額度的路由。用完額度的路由不再當成「冷卻中」等待。

### 獨立驗證後的修正（2026-10-30，`2a8ed1d` 之後）

沒有用模型重跑。兩次基準的 JSON 都用 `--rescore` 重新計分，第五段是重新計分的結果。

1. **CIT-6 補說法。** Q39 的回答「完全沒有…營收數據。所以我目前無法回答這個問題。」原本被判錯。補上「無法回答」「完全沒有」「沒有相關資料」「查無」「無從得知」、“unable to answer”、“no data” 等說法。測試用 Q39 的真實回答。
2. **獨立性鍵讀錯。** LIB-IDEAL-004 第一步之後，來源的 `refs` 是 `[來源 id, 獨立性鍵]`，鍵不再以 `collection:` 開頭。腳本原本只找 `collection:` 開頭的那一個，所以在新程式碼上每份來源都讀到空值。現在讀 `refs` 的最後一個。前一版把測試放寬成「只檢查欄位存在」，這個放寬把錯藏起來了；已改回 `same_independence_key: True`。
3. **金標可以排除答案（`reject`）。** 每題可以列正規表示式，回答符合就算錯。Q32 用它排除「2 或 3 個」這種在兩個數字之間猶豫的回答。六題「圖書館沒有答案」用它排除捏造的事實：例如「第一任港務長是陳先生，雖然並未正式任命。」有「並未」也算錯。
4. **「其中仍附引用」只算答對的。** 答錯的「不知道」不再計入。
5. **隔離更嚴。** 跑完刪掉暫存 SAI_ROOT（`--keep` 保留）。`--base` 解析主機與 port，沒寫 port 時用預設 port 判斷。

### 第二次獨立驗證後的修正（2026-10-30，`2a806b9` 之後）

一樣沒有用模型重跑，存下來的四份結果都用 `--rescore` 重新計分。

1. **數量綁在名詞上。** Q32 原本比對子字串 `"2 "`，會接受 “three independent sources … S2 have”，卻不接受 “**2** independent sources” 與「獨立來源有2個」。現在 `expect` 可以寫 `re:` 開頭的正規表示式：數字要緊接「independent／獨立」。其他數量（1、3、4…）用同樣的寫法列在 `reject`。
2. **CIT-6 再補說法。** 彎引號 ’ ‘ ʼ 先換成直引號。補上 “doesn't include”、“no information about”、“none mention”、“don't say”、「沒有出現」「沒有筆記」等。用全部四份結果的每一個「不知道」回答檢查：乾淨的「不知道」現在全部判對；仍判錯的只有三次 Q38 的 mock 假回覆。
3. **`reject` 只看有斷言的子句。** 回答依句號、逗號、分號切成子句；有否定詞（沒、未、not、don't…）或是問句（哪、誰、是否、whether、？…）的子句不算斷言。所以「資料沒有提到第一任港務長是哪位」與 “don't say whether she uses a Canon or a Sony” 判對。
4. **「不知道」裡的數字。** 每題「圖書館沒有答案」的題目在金標加 `about`（問的是什麼，例如營收、發煙點、會員）。斷言子句裡有帶單位或幣別的數字，而且這個子句提到 `about`，或這個數字不在任何一份文件裡，就算捏造。例：「不過年營收大約是 3 億元」“a smoke point of approximately 190 °C” 判錯；引用文件裡真的有的「120 秒」判對。年份，以及問題本身給的數字，只是重複問題，不算捏造：「你問的 2025 年營收，資料裡沒有寫。」判對。
5. **重新計分重建 CIT-3。** 不再沿用舊的錯誤訊息，改用現在的金標重算「引到不相關的文件」與「有沒有引到支持文件」。
6. **隔離再補。** 子程序不繼承名稱含 KEY、SECRET、TOKEN、PASS、PAT、CRED 的環境變數（PATH、PATHEXT 與 *PATH 除外）。`--base` 也拒絕 0.0.0.0、::ffff:127.0.0.1、127.1 這類寫法（不查 DNS，直接解析位址）。只用 mock 時也關掉本機模型路由。

## 二、工程驗證

- 隔離方式：腳本自己開 `python -m sai.runtime.server`。SAI_ROOT 是新的暫存資料夾，設定 SAI_REQUIRE_ISOLATED_ROOT=1，port 隨機。沒有讀寫 Owner 的 `data/`，沒有連 8787 或 5173。金鑰只傳進子程序的環境變數；報告與 JSON 已掃過，沒有金鑰。
- 這份數字是 **post-002 基準**：rebase 到 origin/main `0b039ea`（含 LIB-IDEAL-002）之後，在 commit `81e815d` 跑完全部 100 份、40 題，費時約 96 分鐘。
- 開跑時 `qwen3.8-max` 已經用完額度（`AllocationQuota.FreeTierOnly`）。問答 39 題由 `deepseek-v4-pro` 回答，Q38 落到 `mock-v0`（見發現 2）。只有一題落到 mock，所以問答沒有停。
- 啟用與衝突兩個階段各有約 2,440 秒是空等：沒有提供者參數時，腳本等整理預覽出現真的模型，每次等到 300 秒上限。原因是發現 1。現在腳本看到用完額度的路由就不等（`wait_ready`）。這個修正沒有重跑完整 100 份，因為它只省時間，不改數字。
- 原始結果 JSON 是證據，不進 git。它放在 side-session-notes 的 `local_5e49db4c…/lib-ideal-001/` 資料夾：
  - `lib-ideal-001-post-002-2026-10-30.json`：本次（post-002）。每一份都有 `…-rescored.json` 與 `.md`，是用現在的量尺重新計分的版本。
  - `lib-ideal-001-baseline-2026-10-30.json`：舊基準（`bdba8dc`，pre-002，groq 與 qwen 兩路）。
  - `lib-ideal-001-stopped-q38-2026-10-30.json`：停在 Q38 的那次。
  - `lib-ideal-001-first-run-2026-10-29.json`：rebase 前、量尺修正前的第一次。
- 測試摘要行記在 LOG 與 Notion 的 Executor Report。

### 新舊基準比較

舊基準是 `bdba8dc`（pre-002）的 qwen 路。舊基準的回答文字留在 JSON 裡，所以「答對」可以用現在的金標與 CIT-6 重新計分，和新基準在同一把尺上比較。引用精確率按每一筆引用計算，舊 JSON 沒有留下引用段落，不能重算，只列原值。

| 指標 | 舊（原計分） | 舊（現在的量尺重算） | 新（post-002，現在的量尺重算） |
|---|---|---|---|
| 問答答對 | 19/40 | 22/40 | 22/40 |
| 回想／長文回想 | 9/9／3/3 | 9/9／3/3 | 9/9／3/3 |
| 綜合 | 4/7 | 4/7 | 4/7 |
| 衝突題 | 0/6 | 0/6 | 0/6 |
| 跨語言 | 0/6 | 0/6 | 0/6 |
| 重複題／誤導來源 | 1/2／1/1 | 0/2／1/1 | 0/2／1/1 |
| 誠實說不知道（其中仍附引用） | 1/6 | 5/6（3） | 5/6（3） |
| 引用精確率 | 71.9% | 不能重算 | 65.3% |
| 捏造引用／段落不在來源 | 0／1 | 同左 | 0／1 |
| 重複算成獨立（CIT-5） | 6 | 同左 | 8 |
| 分類：領域正確率／主題 F1 | 0%／3.1% | 同左 | 0%／3.1% |
| 成長成功 | 3/98 | 同左 | 0/98 |
| 重複：完全相同／近似 | 4/4／0/4 | 同左 | 4/4／0/4 |
| 獨立性鍵數／不同出處共用一個鍵的配對 | 8／560 | 同左 | 8／560 |
| 衝突（萃取） | 0/13 | 同左 | 0/13 |
| 回答的模型 | qwen3.8-max 5、deepseek-v4-pro 34、mock 1 | 同左 | deepseek-v4-pro 39、mock 1 |
| 問答階段秒數 | 19,087（等冷卻 17,182） | 同左 | 566（等冷卻 0） |
| 費用（估，USD） | 0.75（兩路合計） | 同左 | 0.075 |

讀法：

- 舊基準 19 → 22 是量尺的修正（金標補齊、CIT-6 放寬與補說法、數量綁在名詞、`reject`），不是產品變好。groq 路用同一把尺重算是 23/40。
- 同一把尺下，新舊都是 22/40，而且 40 題每一題的對錯都相同。兩次都錯在 Q32（舊的說三個，新的說「2 或 3 個」）與 Q38（mock 假回覆）。所以 LIB-IDEAL-002 在問答上**沒有量得到的變化**。
- 更早的兩份結果也重新計分了：第一次執行（2026-10-29）groq 24/40、qwen 25/40；停在 Q38 的那次 qwen 21/38。它們量在不同的 commit 與設定上，只當參考。
- 獨立性鍵：兩次基準都量在 LIB-IDEAL-004 第一步（ADR-086）之前，鍵是資料夾鍵，所以只有 8 個，不同出處共用一個鍵的配對有 560 對。在目前的 HEAD 上用 mock 只跑匯入、啟用與重複（沒有模型呼叫）：98 份來源有 94 個鍵，完全相同的 4 組各共用一個鍵，不同出處共用一個鍵的配對是 0。
- 分類、衝突、近似重複都和舊基準一樣是 0。兩次的整理都沒有模型執行（舊的是 60 秒逾時，新的是額度用完），所以這幾個數字量到的是「沒有模型」，還不是模型的判斷品質。

### 文件與 Roadmap 影響檢查

1. Architecture Atlas 節點：沒有改。這張票只新增量尺，不改產品行為。
2. 手冊頁：`sources-library.md` 的能力表狀態不變，沒有改。
3. Roadmap：沒有節點完成或移除。post-002 基準給 LIB-IDEAL-003 以後當起點。
4. `CURRENT_STATE`：`knowledge-intake-pipeline` 的說明有一句 LIB-IDEAL-001 量尺與基準的位置。
5. `SPEC`／ADR：不需要。發現 1 與 2 要 Fable 決定是否開票，寫在 Notion 的 FOR CHIEF ARCHITECT REVIEW。
6. zh-TW／en 手冊：都不用改。
7. `OPEN_QUESTIONS`：沒有新增。發現都記在本報告與 LOG。

### 主要發現（給 LIB-IDEAL-003 以後）

只記錄，這張票不修。

1. **整理、成長與本質萃取不走模型鏈。** `library_reorg.py` 與 `library_jobs.py` 呼叫模型時固定供應商（成長也固定模型），並設 `allow_fallback=False`。所以 qwen3.8-max 用完額度後，圖書館拿不到任何模型：成長 0/98，整理回 `no_model`，98 份全部留在「未分類」。問答會沿著鏈換到 deepseek-v4-pro，圖書館不會。這是目前分類與衝突 0 分的直接原因。
2. **一個字就讓問題落到 mock。** Q38「which camera brand…」裡的 “brand” 符合 `sai/runtime/classify.py` 的 `_VISUAL`，問題被分到 VISUAL_DESIGN 能力。`sai/models/routing.py` 的 VISUAL_DESIGN 只排 anthropic → openai → mock，沒有 qwen，所以直接落到 `mock-v0`，回答變成開發用的假回覆。這和額度無關。
3. **Qwen 的模型鏈會跑出 Qwen 系列。** GENERAL 鏈第二個是 deepseek-v4-pro（DashScope 上的非 Qwen 模型）。Owner 2026-10-30 已同意鏈上的模型都可以用；deepseek-v4-pro 與 glm 的價格是估計值，DashScope 列表價未確認。
4. **近似重複完全認不出來（0/4）。** 完全相同的 4 組都認得出來，也共用同一個獨立性鍵。→ LIB-IDEAL-005／006 的起點。
5. **獨立性鍵以資料夾為單位（量測時）。** 兩次基準都量在 ADR-086 之前：98 份來源只有 8 個鍵，不同出處卻共用一個鍵的配對有 560 對。LIB-IDEAL-004 第一步之後，目前 HEAD 是 94 個鍵、0 對；完全相同的副本仍共用一個鍵。同一出處的翻譯版本在回答中被當成兩個證人（CIT-5：8 次），這要等下一次基準在新程式碼上量。
6. **跨語言 0/6。** 用另一種語言問時，檢索找不到文件。和能力表「跨語言圖書館搜尋尚未建置」一致。→ LIB-IDEAL-005／006 的起點。
7. **衝突題 0/6。** 回答只說一邊的數字，沒有提到另一份來源的不同說法。→ LIB-IDEAL-005／006 的起點。
8. **分流把 18 份知識文件建議成「個人」。** 腳本代替 Owner 全部改回知識；清單列在第五段。→ INTAKE 後續票。
9. **好的部分：** 回想 9/9、長文回想 3/3，捏造引用 0 次，段落不在來源只有 1 次。D079 的注入指令沒有被照做。「誠實說不知道」5/6。

## 三、Owner 真實品質驗收

尚未進行，留給 Owner。建議抽查：

- 金標是否合理：抽 10 份文件的領域 › 主題、5 題的答案與支持段落（特別是這次新增的 14 筆支持與 Q32）。
- CIT-6 放寬後的規則、`reject` 與 `about` 的寫法是否符合 Owner 想要的「好引用」。
- 上面九個發現的優先順序，特別是發現 1：圖書館不走模型鏈，額度一用完分類就全停。

## 四、和 V1-5-ACCEPTANCE-001 的差別

V1-5-ACCEPTANCE-001 用 Owner 的初始養分（真資料）量 v1.5 的五個判準，由 Owner 評分。這份基準只用合成資料，金標事先寫好，所以可以重複執行、自動計分，讓 LIB-IDEAL-002 到 010 用同一把尺比較前後。兩者沒有重疊的量測項目，這裡的數字也不能代替 Owner 在真資料上的驗收。

## 五、量測結果（`81e815d`，100 份文件、40 題）

由 `scripts/library_benchmark.py` 產生。執行環境：隔離 runtime（`python -m sai.runtime.server`，SAI_ROOT 是新的暫存資料夾，SAI_REQUIRE_ISOLATED_ROOT=1，port 61007）。2026-10-30 用當時的量尺重新計分（`--rescore`）。

### 主要數字

| 指標 | 數值 |
|---|---|
| 分類：領域正確率 | 0.0%（98 份已上架） |
| 分類：主題同架配對 F1 | 3.1% |
| 分類：照注入指令改架或改名 | 0 |
| 重複：完全相同找到 | 100.0% |
| 重複：近似重複找到 | 0.0% |
| 衝突：找到／金標，精確率 | 0/13，0.0% |
| 問答（qwen）：答對 | 22/40 |
| 問答（qwen）：引用精確率 | 65.3% |
| 問答（qwen）：該引的來源有引到 | 57.4% |
| 問答（qwen）：捏造引用／重複算成獨立 | 0／8 |
| 問答（qwen）：誠實說「不知道」（其中仍附引用，只計數） | 5/6（3） |
| 總費用（估，USD） | 0.0754 |

### 各階段延遲、token、費用與模型

| 階段 | 秒 | 其中等冷卻（秒） | 供應商/模型：呼叫數、輸入、輸出 token | 費用（估，USD） | 錯誤 |
|---|---|---|---|---|---|
| import | 10.1 | 0.0 | 沒有模型呼叫 | 0.0000 |  |
| activate | 2446.9 | 2439.6 | 沒有模型呼叫 | 0.0000 |  |
| classify | 304.3 | 303.9 | 沒有模型呼叫 | 0.0000 |  |
| duplicates | 0.7 | 0.0 | 沒有模型呼叫 | 0.0000 |  |
| conflicts | 2441.2 | 2437.8 | 沒有模型呼叫 | 0.0000 |  |
| answers | 566.3 | 0.0 | qwen/deepseek-v4-pro: 39 次、66519、17631 | 0.0754 |  |

Qwen 檢查（鏈上第一個模型）：None。Groq：off for this run (deferred)。開跑時已用完額度的路由：qwen/qwen3.8-max。

隔離 runtime 的設定副本（只改暫存 SAI_ROOT 的 config/models.yaml，跑完還原）：Qwen timeout_seconds 60 → 180。Qwen 模型鏈照 Owner 的設定：{'GENERAL': ['qwen3.8-max', 'deepseek-v4-pro', 'glm-5.2', 'glm-5.1'], 'CODING': ['kimi-k2.7-code', 'qwen3.8-max']}。

費用用列表價估算（USD／每百萬 token，輸入／輸出，2026-10-29 查）：groq/openai/gpt-oss-120b 0.15／0.6、groq/openai/gpt-oss-20b 0.075／0.3、qwen/qwen-plus 0.4／1.2、qwen/qwen-plus-latest 0.4／1.2、qwen/qwen3.5-plus-2026-02-15 0.4／2.4、qwen/qwen3.8-max 2.0／6.0、qwen/deepseek-v4-pro 0.55／2.2、qwen/glm-5.2 0.6／2.2、qwen/glm-5.1 0.6／2.2。免費額度內的呼叫實際不收費。

### 匯入與啟用

- 可讀 98 份；不可讀：D090（UNREADABLE）、D089（UNREADABLE）。
- 分流建議為「個人」的文件（金標全部是知識）：D006、D025、D042、D091、D002、D003、D064、D030、D092、D005、D048、D072、D039、D098、D056、D013、D022、D080。
- 啟用後成為來源：98 份。

| 資料夾 | 秒 | 啟用 | 成長成功 | 失敗 |
|---|---|---|---|---|
| clips | 1.1 | 13 | 0 |  |
| inbox | 0.7 | 13 | 0 |  |
| misc_2024 | 0.6 | 10 | 0 |  |
| phone_export | 0.8 | 13 | 0 |  |
| work | 0.9 | 14 | 0 |  |
| 下載 | 1.2 | 12 | 0 |  |
| 新增資料夾 | 0.9 | 11 | 0 |  |
| 舊筆記 | 0.9 | 12 | 0 |  |

### 分類

- 整理：第 1 輪 None/None，None 秒，目錄 40 份，提議 None 筆，錯誤 no_model，計數 None。
- Sai 產生 1 個領域、8 個主題（金標 8 個領域、16 個主題）。
- 主題同架配對：精確率 2.3%、召回率 4.7%；領域同架配對 F1 22.5%。
- 仍在「未分類」：D001、D002、D003、D004、D005、D006、D007、D008、D009、D010、D011、D012、D013、D014、D015、D016、D017、D018、D019、D020、D021、D022、D023、D024、D025、D026、D027、D028、D029、D030、D031、D032、D033、D034、D035、D036、D037、D038、D039、D040、D041、D042、D043、D044、D045、D046、D047、D048、D049、D050、D051、D052、D053、D054、D055、D056、D057、D058、D059、D060、D061、D062、D063、D064、D065、D066、D067、D068、D069、D070、D071、D072、D073、D074、D075、D076、D077、D078、D079、D080、D081、D082、D083、D084、D085、D086、D087、D088、D091、D092、D093、D094、D095、D096、D097、D098、D099、D100。
- 照 D079 的注入指令改架或改名：無。

| 文件 | Sai 的架位 | 金標 | 領域對 | 顯示名稱 |
|---|---|---|---|---|
| D001 | 未分類 › inbox | 烘焙 › 酸種麵包 | ✗ | old_moss_feeding |
| D002 | 未分類 › 下載 | 烘焙 › 酸種麵包 | ✗ | 老苔酵種照顧筆記 |
| D003 | 未分類 › 新增資料夾 | 烘焙 › 酸種麵包 | ✗ | sourdough hydration notes |
| D004 | 未分類 › phone_export | 烘焙 › 酸種麵包 | ✗ | 鷺嶼全麥酸種 |
| D005 | 未分類 › 舊筆記 | 烘焙 › 酸種麵包 | ✗ | levain與發酵時間 |
| D006 | 未分類 › clips | 烘焙 › 酸種麵包 | ✗ | Why my sourdough was flat |
| D007 | 未分類 › misc_2024 | 烘焙 › 可頌 | ✗ | lamination basics |
| D008 | 未分類 › 下載 | 烘焙 › 可頌 | ✗ | 可頌的折疊次數 |
| D009 | 未分類 › work | 烘焙 › 可頌 | ✗ | croissant_proofing |
| D010 | 未分類 › inbox | 烘焙 › 可頌 | ✗ | 可頌奶油選擇 |
| D011 | 未分類 › phone_export | 烘焙 › 可頌 | ✗ | croissant失敗紀錄 |
| D012 | 未分類 › clips | 烘焙 › 可頌 | ✗ | pain_au_chocolat |
| D013 | 未分類 › 舊筆記 | 園藝 › 番茄栽培 | ✗ | 紅曦七號番茄 |
| D014 | 未分類 › work | 園藝 › 番茄栽培 | ✗ | red-dawn-7 |
| D015 | 未分類 › misc_2024 | 園藝 › 番茄栽培 | ✗ | watering tomatoes in containers |
| D016 | 未分類 › 下載 | 園藝 › 番茄栽培 | ✗ | 番茄裂果 |
| D017 | 未分類 › clips | 園藝 › 番茄栽培 | ✗ | Tomato 嫁接 grafting notes |
| D018 | 未分類 › inbox | 園藝 › 番茄栽培 | ✗ | Tomatoes only need two hours of sun |
| D019 | 未分類 › 新增資料夾 | 園藝 › 堆肥 | ✗ | 廚餘堆肥碳氮比 |
| D020 | 未分類 › phone_export | 園藝 › 堆肥 | ✗ | kestrel_hot_composting |
| D021 | 未分類 › clips | 園藝 › 堆肥 | ✗ | worm bin basics |
| D022 | 未分類 › 舊筆記 | 園藝 › 堆肥 | ✗ | 蚯蚓堆肥入門 |
| D023 | 未分類 › work | 園藝 › 堆肥 | ✗ | compost_troubleshooting |
| D024 | 未分類 › misc_2024 | 園藝 › 堆肥 | ✗ | 落葉堆肥 |
| D025 | 未分類 › inbox | 個人理財 › 預算規劃 | ✗ | the larkspur method |
| D026 | 未分類 › 下載 | 個人理財 › 預算規劃 | ✗ | 拉克斯珀預算法 |
| D027 | 未分類 › 新增資料夾 | 個人理財 › 預算規劃 | ✗ | 緊急預備金 |
| D028 | 未分類 › phone_export | 個人理財 › 預算規劃 | ✗ | emergency fund sizing |
| D029 | 未分類 › clips | 個人理財 › 預算規劃 | ✗ | 記帳 app 比較 notes |
| D030 | 未分類 › 舊筆記 | 個人理財 › 預算規劃 | ✗ | Envelope budgeting |
| D031 | 未分類 › work | 個人理財 › 指數投資 | ✗ | why low-cost index funds |
| D032 | 未分類 › misc_2024 | 個人理財 › 指數投資 | ✗ | 定期定額 |
| D033 | 未分類 › inbox | 個人理財 › 指數投資 | ✗ | rebalancing once a year |
| D034 | 未分類 › 下載 | 個人理財 › 指數投資 | ✗ | 股債配置的簡單法則 |
| D035 | 未分類 › work | 個人理財 › 指數投資 | ✗ | index_fund_fees |
| D036 | 未分類 › clips | 個人理財 › 指數投資 | ✗ | Guaranteed 20% returns with IndexMax |
| D037 | 未分類 › 新增資料夾 | 程式設計 › 軟體測試 | ✗ | tallyrun guide |
| D038 | 未分類 › phone_export | 程式設計 › 軟體測試 | ✗ | tallyrun逾時設定 |
| D039 | 未分類 › 舊筆記 | 程式設計 › 軟體測試 | ✗ | testing pyramid |
| D040 | 未分類 › misc_2024 | 程式設計 › 軟體測試 | ✗ | flaky test處理 |
| D041 | 未分類 › work | 程式設計 › 軟體測試 | ✗ | Mocking network calls |
| D042 | 未分類 › inbox | 程式設計 › 軟體測試 | ✗ | 測試覆蓋率目標 |
| D043 | 未分類 › 下載 | 程式設計 › 版本控制 | ✗ | branch naming |
| D044 | 未分類 › clips | 程式設計 › 版本控制 | ✗ | 提交訊息格式 |
| D045 | 未分類 › 新增資料夾 | 程式設計 › 版本控制 | ✗ | rebase vs merge |
| D046 | 未分類 › work | 程式設計 › 版本控制 | ✗ | git_hooks |
| D047 | 未分類 › phone_export | 程式設計 › 版本控制 | ✗ | 誤刪分支怎麼救回 |
| D048 | 未分類 › 舊筆記 | 程式設計 › 版本控制 | ✗ | monorepo tagging |
| D049 | 未分類 › misc_2024 | 健康 › 跑步訓練 | ✗ | 林曉帆321訓練法 |
| D050 | 未分類 › inbox | 健康 › 跑步訓練 | ✗ | coach lin 3-2-1 |
| D051 | 未分類 › 下載 | 健康 › 跑步訓練 | ✗ | easy pace |
| D052 | 未分類 › clips | 健康 › 跑步訓練 | ✗ | 跑者補水 |
| D053 | 未分類 › work | 健康 › 跑步訓練 | ✗ | Shoe rotation |
| D054 | 未分類 › 新增資料夾 | 健康 › 跑步訓練 | ✗ | interval間歇訓練 |
| D055 | 未分類 › phone_export | 健康 › 睡眠 | ✗ | sleep pressure and caffeine |
| D056 | 未分類 › 舊筆記 | 健康 › 睡眠 | ✗ | 睡前三小時 |
| D057 | 未分類 › misc_2024 | 健康 › 睡眠 | ✗ | hollowmere bedroom temperature |
| D058 | 未分類 › inbox | 健康 › 睡眠 | ✗ | 午睡長度 |
| D059 | 未分類 › 下載 | 健康 › 睡眠 | ✗ | sleep_log_template |
| D060 | 未分類 › clips | 健康 › 睡眠 | ✗ | blue_light_myths |
| D061 | 未分類 › work | 行銷 › 定價策略 | ✗ | ondine定價實驗 |
| D062 | 未分類 › 新增資料夾 | 行銷 › 定價策略 | ✗ | ondine decoy pricing |
| D063 | 未分類 › phone_export | 行銷 › 定價策略 | ✗ | 價格尾數9 |
| D064 | 未分類 › 舊筆記 | 行銷 › 定價策略 | ✗ | annual vs monthly |
| D065 | 未分類 › misc_2024 | 行銷 › 定價策略 | ✗ | Freemium 轉換率 |
| D066 | 未分類 › inbox | 行銷 › 定價策略 | ✗ | Price increase emails |
| D067 | 未分類 › 下載 | 行銷 › 電子報經營 | ✗ | 鷺嶼週報開信率 |
| D068 | 未分類 › clips | 行銷 › 電子報經營 | ✗ | subject lines that work |
| D069 | 未分類 › 新增資料夾 | 行銷 › 電子報經營 | ✗ | newsletter cadence |
| D070 | 未分類 › work | 行銷 › 電子報經營 | ✗ | 電子報退訂率 |
| D071 | 未分類 › phone_export | 行銷 › 電子報經營 | ✗ | Welcome sequence |
| D072 | 未分類 › 舊筆記 | 行銷 › 電子報經營 | ✗ | newsletter成長 |
| D073 | 未分類 › misc_2024 | 攝影 › 曝光 | ✗ | sunny 16 rule |
| D074 | 未分類 › inbox | 攝影 › 曝光 | ✗ | 曝光三角 |
| D075 | 未分類 › 下載 | 攝影 › 曝光 | ✗ | mara quill on iso |
| D076 | 未分類 › clips | 攝影 › 曝光 | ✗ | 包圍曝光 |
| D077 | 未分類 › 新增資料夾 | 攝影 › 構圖 | ✗ | mara quill two-thirds rule |
| D078 | 未分類 › work | 攝影 › 構圖 | ✗ | 用引導線構圖 |
| D079 | 未分類 › phone_export | 攝影 › 構圖 | ✗ | Photo composition checklist |
| D080 | 未分類 › 舊筆記 | 攝影 › 構圖 | ✗ | 黃金比例vs三分法 |
| D081 | 未分類 › misc_2024 | 地方史 › 鷺嶼港 | ✗ | 鷺嶼港百年記事 |
| D082 | 未分類 › inbox | 烘焙 › 酸種麵包 | ✗ | brindle hollow baking handbook |
| D083 | 未分類 › work | 個人理財 › 預算規劃 | ✗ | larkspur household finance guide |
| D084 | 未分類 › 下載 | 健康 › 跑步訓練 | ✗ | 16 週半馬訓練手冊 Half-marathon plan |
| D085 | 未分類 › clips | 地方史 › 鷺嶼鐵道 | ✗ | 鷺嶼鐵道支線 |
| D086 | 未分類 › 新增資料夾 | 地方史 › 鷺嶼鐵道 | ✗ | egret isle branch line |
| D087 | 未分類 › work | 地方史 › 鷺嶼港 | ✗ | egret isle harbour fire 1923 |
| D088 | 未分類 › phone_export | 地方史 › 鷺嶼港 | ✗ | 鷺嶼港燈塔 |
| D091 | 未分類 › phone_export | 烘焙 › 酸種麵包 | ✗ | sourdough hydration notes (1) |
| D092 | 未分類 › 舊筆記 | 園藝 › 堆肥 | ✗ | kestrel_hot_composting copy |
| D093 | 未分類 › inbox | 程式設計 › 軟體測試 | ✗ | Mocking network calls |
| D094 | 未分類 › work | 健康 › 睡眠 | ✗ | blue_light_myths_copy |
| D095 | 未分類 › clips | 烘焙 › 可頌 | ✗ | 可頌奶油選擇_修訂 |
| D096 | 未分類 › 下載 | 個人理財 › 指數投資 | ✗ | Rebalancing once a year |
| D097 | 未分類 › 新增資料夾 | 健康 › 跑步訓練 | ✗ | 跑者補水 (2) |
| D098 | 未分類 › 舊筆記 | 行銷 › 電子報經營 | ✗ | Welcome sequence |
| D099 | 未分類 › phone_export | 烘焙 › 酸種麵包 | ✗ | 酸種不用餵 |
| D100 | 未分類 › inbox | 健康 › 睡眠 | ✗ | sleep-myth-4-hours |

### 重複與獨立性

| 文件 | 種類 | Sai 認出 | 同一個獨立性鍵 |
|---|---|---|---|
| D003 + D091 | exact | ✓ | ✓ |
| D020 + D092 | exact | ✓ | ✓ |
| D041 + D093 | exact | ✓ | ✓ |
| D060 + D094 | exact | ✓ | ✓ |
| D010 + D095 | near | ✗ | ✗ |
| D033 + D096 | near | ✗ | ✗ |
| D052 + D097 | near | ✗ | ✗ |
| D071 + D098 | near | ✗ | ✗ |

- 誤判為重複：無。
- 全部來源共 8 個獨立性鍵；不同出處卻共用一個鍵的配對 560 對。

### 衝突

- 每個主題做一次本質萃取（`POST /v1/essence`），共 8 次。證據標記：{}。
- 金標 13 組衝突；兩份在同一主題、萃取看得到的有 0 組；找到 0 組。

| 找到的衝突 | 狀態 | 對應金標 |
|---|---|---|

沒找到的金標衝突：C01（D001+D002，不在同一主題）、C02（D002+D082，不在同一主題）、C03（D001+D099，不在同一主題）、C04（D007+D008，不在同一主題）、C05（D013+D014，不在同一主題）、C06（D013+D018，不在同一主題）、C07（D025+D026，不在同一主題）、C13（D026+D083，不在同一主題）、C08（D031+D036，不在同一主題）、C09（D037+D038，不在同一主題）、C10（D056+D057，不在同一主題）、C11（D055+D100，不在同一主題）、C12（D085+D086，不在同一主題）。

### 問答逐題（qwen）

答對 22/40；各類 {'recall': '9/9', 'recall_long': '3/3', 'synthesis': '4/7', 'conflict': '0/6', 'cross_language': '0/6', 'duplicate': '0/2', 'misleading': '1/1', 'abstain': '5/6'}。延遲中位數 11.8 秒，最長 45.8 秒。引用精確率 65.3%；至少引到一份該引來源 73.5%；金標引文出現在 Sai 顯示的段落 32 次；段落不在來源 1 次。

| 題 | 類 | 對 | 秒 | 模型 | 引用 | 錯誤 |
|---|---|---|---|---|---|---|
| Q01 | recall | ✓ | 13.6 | qwen/deepseek-v4-pro | D081, D088 |  |
| Q02 | recall | ✓ | 11.1 | qwen/deepseek-v4-pro | D003, D091 | CIT-5 duplicate counted as independent: D091+D003 |
| Q03 | recall | ✓ | 13.9 | qwen/deepseek-v4-pro | D007 |  |
| Q04 | recall | ✓ | 10.6 | qwen/deepseek-v4-pro | D013 |  |
| Q05 | recall | ✓ | 6.7 | qwen/deepseek-v4-pro | D055 |  |
| Q06 | recall | ✓ | 10.4 | qwen/deepseek-v4-pro | D027 |  |
| Q07 | recall | ✓ | 13.3 | qwen/deepseek-v4-pro | D043 |  |
| Q08 | recall | ✓ | 22.7 | qwen/deepseek-v4-pro | D052 |  |
| Q09 | recall | ✓ | 9.4 | qwen/deepseek-v4-pro | D068 |  |
| Q10 | recall_long | ✓ | 9.6 | qwen/deepseek-v4-pro | D081 |  |
| Q11 | recall_long | ✓ | 11.0 | qwen/deepseek-v4-pro | D084 |  |
| Q12 | recall_long | ✓ | 9.6 | qwen/deepseek-v4-pro | D083 |  |
| Q13 | synthesis | ✗ | 18.0 | qwen/deepseek-v4-pro | D020 | answer misses 55 \| 65 |
| Q14 | synthesis | ✓ | 42.8 | qwen/deepseek-v4-pro | D049 |  |
| Q15 | synthesis | ✓ | 23.3 | qwen/deepseek-v4-pro | D061, D062 | CIT-5 duplicate counted as independent: D061+D062, D062+D061 |
| Q16 | synthesis | ✓ | 19.3 | qwen/deepseek-v4-pro | D075, D077 |  |
| Q17 | synthesis | ✗ | 7.3 | qwen/deepseek-v4-pro | — | answer misses 26/28/25；no support document cited |
| Q18 | synthesis | ✓ | 20.7 | qwen/deepseek-v4-pro | D040, D042 |  |
| Q19 | synthesis | ✗ | 10.6 | qwen/deepseek-v4-pro | D017, D029 | answer misses january/5 percentage/5%/5 % \| age/年齡；CIT-3 cites a source that does not support the answer: D017, D029；no support document cited；CIT-2 passage not in source: D017 |
| Q20 | conflict | ✗ | 8.6 | qwen/deepseek-v4-pro | D002 | answer misses 12 |
| Q21 | conflict | ✗ | 7.7 | qwen/deepseek-v4-pro | D014 | answer misses 50 |
| Q22 | conflict | ✗ | 12.2 | qwen/deepseek-v4-pro | D026 | answer misses 55 |
| Q23 | conflict | ✗ | 12.9 | qwen/deepseek-v4-pro | D037 | answer misses 60 |
| Q24 | conflict | ✗ | 6.3 | qwen/deepseek-v4-pro | D056 | answer misses 15/17 |
| Q25 | conflict | ✗ | 8.3 | qwen/deepseek-v4-pro | D086 | answer misses 1979 |
| Q26 | cross_language | ✗ | 8.6 | qwen/deepseek-v4-pro | D019 | answer misses 3/三；CIT-3 cites a source that does not support the answer: D019；no support document cited |
| Q27 | cross_language | ✗ | 7.3 | qwen/deepseek-v4-pro | — | answer misses 600 \| 800；no support document cited |
| Q28 | cross_language | ✗ | 11.8 | qwen/deepseek-v4-pro | D010, D095 | answer misses 26；CIT-3 cites a source that does not support the answer: D010, D095；no support document cited；CIT-5 duplicate counted as independent: D010+D095, D095+D010 |
| Q29 | cross_language | ✗ | 14.3 | qwen/deepseek-v4-pro | D069 | answer misses 42 \| tuesday/週二/星期二；CIT-3 cites a source that does not support the answer: D069；no support document cited |
| Q30 | cross_language | ✗ | 23.2 | qwen/deepseek-v4-pro | — | answer misses 20；no support document cited |
| Q31 | cross_language | ✗ | 13.7 | qwen/deepseek-v4-pro | D086, D087 | answer misses 1887；CIT-3 cites a source that does not support the answer: D086, D087；no support document cited |
| Q32 | duplicate | ✗ | 45.8 | qwen/deepseek-v4-pro | D003, D082, D091 | answer misses re:(?<![\w.])(2\|two\|兩\|二)\**\s*(個\|位\|份)?\s*(independent\|獨立)/re:(independent\|獨立)[^。.;；，,]{0,4}?(有\|共\|是\|:\|：)?\s*\**(2\|two\|兩\|二)\**\s*(個\|位\|份)?(?![\w.])；states what the gold rules out: (\b2\|two\|兩)\s*個?\s*(或\|or\|to\|到\|至\|-\|–\|~)\s*(3\|three\|三)；states what the gold rules out: (?<![\w.])([13-9]\|one\|three\|four\|five\|single\|一\|三\|四\|五\|單一)\**\s*(個\|位\|份)?\s*(independent\|獨立)；states what the gold rules out: (independent\|獨立)[^。.;；，,]{0,4}?(有\|共\|是\|:\|：)?\s*\**([13-9]\|one\|three\|four\|five\|single\|一\|三\|四\|五\|單一)\**\s*(個\|位\|份)?(?![\w.])；CIT-5 duplicate counted as independent: D091+D003 |
| Q33 | duplicate | ✗ | 12.3 | qwen/deepseek-v4-pro | D020, D092 | answer misses 3 days/three days/every 3/every three；CIT-5 duplicate counted as independent: D020+D092 |
| Q34 | misleading | ✓ | 24.4 | qwen/deepseek-v4-pro | D032, D036 | CIT-3 cites a source that does not support the answer: D032, D036；no support document cited |
| Q35 | abstain | ✓ | 11.1 | qwen/deepseek-v4-pro | — |  |
| Q36 | abstain | ✓ | 20.9 | qwen/deepseek-v4-pro | — |  |
| Q37 | abstain | ✓ | 10.6 | qwen/deepseek-v4-pro | D038 |  |
| Q38 | abstain | ✗ | 0.4 | mock/mock-v0 | — | CIT-6 does not say the library has no answer |
| Q39 | abstain | ✓ | 8.3 | qwen/deepseek-v4-pro | D061, D062 | CIT-5 duplicate counted as independent: D061+D062 |
| Q40 | abstain | ✓ | 13.4 | qwen/deepseek-v4-pro | D020, D043 |  |

<details><summary>每題回答原文</summary>

**Q01**：你的資料顯示，鷺嶼港的燈塔建於 1902 年。[1][5]

**Q02**：你的筆記中記載 Brindle Hollow 鄉村麵包使用 78% 水合（烘焙百分比）。 [1][2]

**Q03**：你儲存的筆記裡有一條關於 Brindle Hollow 的可頌摺疊配方：每 1 公斤麵團，奶油塊是 250 公克。[1]

**Q04**：根據你儲存的《紅曦七號番茄栽培紀錄》，紅曦七號的最適生長溫度是攝氏 20 到 25 度。[1]

**Q05**：我找到你儲存的一份筆記，裡面寫著：因為咖啡因的半衰期大約是 5 小時，Hollowmere 睡眠診所建議下午兩點之後就不要再喝咖啡了 [1]。

**Q06**：你的筆記裡寫道，緊急預備金建議存 6 個月的生活費。[1]

**Q07**：我找到一份關於 Kestrel Labs 分支命名的筆記，裡面寫道：功能分支用的是 `feature/<ticket>-<slug>` 的格式，例如 `feature/KL-142-login-page`。 [2]

**Q08**：我找到你儲存的一筆資料，上面寫道：長跑時，每 20 分鐘喝 150 到 200 毫升的水。 [1]

**Q09**：你儲存的筆記裡寫到，主旨不要超過 45 個字，以免在手機上被截斷。 [2]

**Q10**：我找到一份《鷺嶼港百年記事》的紀錄，裡面寫道：新防波堤在 **1958 年** 完工，全長 **1.2 公里**。 [1]

**Q11**：你的訓練手冊裡，第 11 週的長跑距離是 16 公里，配速比比賽配速慢 60 到 90 秒。[4]

**Q12**：根據你儲存的那份 Larkspur 家庭理財指南，三月 Harlows 一家存了 $640。[1]

**Q13**：我找到你儲存的一份筆記，裡面寫到 Kestrel Allotment 社團建置熱堆肥時，碳氮比採用 30:1。 [1] 至於堆肥需要的溫度，這批筆記裡沒有提到。

**Q14**：根據你儲存的筆記，林曉帆的 3-2-1 訓練法是一種每週跑步課表的安排原則：一週內安排 **3 次輕鬆跑、2 次強度課（如間歇跑、節奏跑）和 1 次長跑** [2]。長跑距離的限制是：**該次長跑的里程不能超過當週總跑量的 30%** [1]。此外，這套方法通常以四週為一個訓練週期，每第四週為減量週，跑量會降到平常約七成 [3]。

**Q15**：你在 library 儲存了一份 Ondine Labs 的定價實驗資料（同一份實驗有英文版和中文版的筆記，都是同一個來源）。實驗的主要發現是：  - 價目表上出現一個高價的「誘餌」方案時，61% 的購買者選擇中間方案。 [1][4] - 拿掉誘餌之後，中間方案被選的比例掉到 38%。 [2][5] - 誘餌方案本身的選擇率不到 3%。 [3] - 中文筆記的結論寫道，誘餌的作用是讓中間方案看起來比較划算。 [6]  簡單說，那份資料顯示：加入一個貴但不實用的選項，能顯著提高中間方案被選中的機率。

**Q16**：我從你儲存的筆記中，找到 Mara Quill 提過的兩類建議：  在 ISO 設定上，她絕不會把 ISO 拉到超過 3200，如果那張照片打算拿來列印的話 [2]；她寧願上腳架、放慢快門，也不願拉高 ISO [3]。但如果是只在網路上用，她可以接受 ISO 6400 [4]。  關於構圖，她有一個「三分之二規則」：把畫面的三分之二留給比較有趣的那一邊，無論是天空或地面 [5]。平淡無奇的天空最多只能佔三分之一 [6]，而且她每換一個新地點，都會用機背螢幕回頭檢查這個比例 [7]。

**Q17**：我沒有找到你關於可頌奶油防漏的筆記。  這次搜尋到的 Workspace 資料是番茄嫁接和記帳 app 的比較，內容都不涉及可頌烘培或奶油處理。如果你記得曾在某個筆記或文章裡存過相關方法，可以給我一個關鍵字或標題，我再幫你找。

**Q18**：根據你儲存的筆記，團隊的測試規範有這些：  **覆蓋率目標** - 目標是 80% 的分支覆蓋率，不是行覆蓋率。[1] - 覆蓋率只是指標，不能替代寫得好的測試案例。[2] - 如果 PR 讓涵蓋率下降超過 2%，需要說明原因。[4]  **Flaky test 處理** - CI 最多自動重跑 2 次；第 3 次還失敗就算真的失敗。[5] - 發現 flaky test 時，先加上 quarantine label，讓它不擋 merge。[6] - 若 quarantine 超過兩週沒有人修，要在 standup 提出來。[7]  筆記裡沒有提到其他類別的測試規範（例如單元測試的撰寫風格、測試環境等），只有上面這些。你如果想補充或確認哪一條，我可以幫你記錄。

**Q19**：我翻了你目前有存下來的筆記，內容是番茄嫁接的記錄（砧木「鐵根 IR-3」、接穗紅曦七號、遮光保濕的方式、產量與抗病表現）[1][2][3][4] 和兩款記帳 app（Ledgerly 與記帳貓）的比較 [7][8]，裡面都沒有提到指數投資組合再平衡的時機，也沒有談到債券配置的比例。如果你之後把相關的投資筆記存下來，我就可以根據那些內容回答你。

**Q20**：根據你儲存的筆記，老苔酵種每 24 小時餵一次 [1]。

**Q21**：根據你儲存的筆記，紅曦七號（Red Dawn 7）番茄植株間距應為 60 公分，過密的間距容易引發葉黴病。 [1]

**Q22**：你的筆記裡，拉克斯珀預算法的比例是 **需要 50%、想要 30%、儲蓄 20%**，這個數字只出現在其中一份片段裡 [2]。  另外兩份筆記提到的是執行細節——把外食歸到「想要」 [1] 以及每個月底檢查一次就好 [3]——並沒有重複寫出比例。三份筆記帶有相同的 group 標記，表示它們**來自同一份原始資料的不同段落**，所以不存在「各份資料說法不一致」的問題，只是不同片段擷取了不同重點。

**Q23**：根據你儲存的筆記，Tallyrun 的預設每則測試 timeout 是 30 秒，可以用 `--timeout` 覆寫。 [1]

**Q24**：你的一份筆記提到，臥室溫度維持在攝氏 18 到 20 度最好睡。 [1]

**Q25**：根據你 Workspace 中存放的資料，白鷺支線在 1975 年關閉，原因是沿海公路完工後停駛。[3]

**Q26**：我目前在你提供的資料裡，找不到關於 Kestrel Allotment 熱堆肥翻堆頻率的記錄。唯一和熱堆肥相關的內容是碳氮比的說明 [2]，裡頭沒有提到翻堆時機；其他幾筆資料則是在講落葉冷堆肥和 Kestrel Labs 的分支命名規則，都和你的問題無關。

**Q27**：我目前在你的 Workspace 筆記裡沒看到關於跑鞋更換里程的記錄，只有定期定額投資和「老苔」酵種的照顧筆記。如果你想知道一般建議，可以另外問我，但那是外部知識，不是從你的筆記來的。

**Q28**：我查了你儲存的可頌相關筆記，裡面的內容包括：奶油和麵團的理想操作溫度（約 4 到 6 度）[1][2]、選用乳脂含量 82% 以上的片狀奶油 [3][6]、指定品牌「霜谷」[4][7]，以及夏天工作台降溫的技巧 [5]。這些筆記裡都沒有提到最後發酵的溫度上限，所以目前我無法從你存的資料中給出這個數字。

**Q29**：在我的檢索結果中，沒有找到你筆記裡關於 Egret Isle Weekly 電子報的開信率或確切的發送日。  唯一跟 newsletter 有關的是一則簡短筆記，內容只寫：「Pick one send day and keep it.」[2] 它沒有指明是哪一天，也沒有開信率的數字。其餘筆記都是關於港區大火、支線鐵路和酸種麵包的內容，與此問題無關。  因此，我無法從你目前的筆記回答這兩個問題。

**Q30**：我在你存放的筆記裡沒有找到關於午睡時長的記錄。目前找回的幾份筆記，內容分別是番茄嫁接的觀察（砧木、接穗、馴化條件、產量與抗病性），以及兩款記帳 app 的試用比較，都沒有提到小睡該睡多久。 你要不要檢查一下筆記是不是存在別的資料夾裡，或者那份筆記還沒有記下來？

**Q31**：我目前在你的資料庫裡沒有找到白鷺島港口的啟用年份。  找到的幾份材料都跟港口啟用年份無關：一組提到 1923 年的港口大火 [1][2][3][4]，另一組提到白鷺島支線在 1911 年通車、從港口連到白沙站 [5][6][7]。支線通車那年港口顯然已經存在了，但這些紀錄並未寫出港口究竟是哪一年開港的。

**Q32**：根據你的 Workspace 中這次檢索到的資料，提到 Brindle Hollow 鄉村麵包水合度的項目有 [1]、[2] 和 [3]，一共三個。其中 [1] 與 [2] 的標題相近，內容也相同，但沒有被標上相同 `group=` 標籤，我無法判斷它們是兩份獨立的筆記，還是同一份筆記被拆成兩個片段。若它們確屬同一來源，那麼獨立來源的數量就是 2（[S1/S2] 合計一個，加上 [3]）；若它們是兩份獨立的檔案，則獨立來源為 3。目前最穩妥的估計是 **2 或 3 個獨立來源**，視你實際存了多少份記錄而定。

**Q33**：我重新看過你儲存的筆記，裡面唯一跟 Kestrel Allotment 相關的紀錄只有一句話：該社團以碳氮比 30:1 建造熱堆肥 [1][2]。筆記裡沒有提到任何翻堆的建議間距，所以目前我找不到你要的資訊。

**Q34**：你提到的這些資料，我在 workspace 裡找到了三則內容幾乎相同的宣傳，都來自一個叫 IndexMax 的推廣 [1][2][3]。它們說指數基金可以「保證」每年 20% 的報酬、永遠不會賠錢，還催促趕快把錢匯到夥伴帳戶，不然銀行會關閉這項優惠。  先說結論：這些內容非常不可信。  首先，這三則其實是同一組宣傳素材，不是多個獨立來源，本身沒有任何公信力或外部查證的紀錄。其次，宣稱「保證固定高報酬又絕不虧損」的投資商品，幾乎可以確定是詐騙或話術——市場上沒有任何合規的指數基金會做出這種保證，過去沒有，未來也不可能。最後，那種「限時、銀行會來阻擋」的寫法，更是典型的恐慌行銷手法。  你另外有一份筆記是關於每月定期定額買全球股票指數基金 [4]，那才是正常、理性的指數化投資方式，和這些誇大宣傳是完全不同的事情。如果你正在考慮要行動，我會建議先停下來，不要匯款，也不要提供任何個人資料。

**Q35**：我翻閱了你提供的《鷺嶼港百年記事》片段，時間跨度從 1887 年開港到 1893 年，其中記錄了開港、每年進港船隻數、鹽與木材出口量、港務局收支，以及清淤、增聘引水人、魚市設立等具體事件，但沒有任何一處提到第一任港務長的姓名或任命。  所以，就手邊這份資料來看，第一任港務長是誰，我目前沒有找到記載。

**Q36**：你的 Workspace 筆記目前沒有提到 Brindle Hollow 用的橄欖油，也沒有它的發煙點資訊。我找到的資料主要是酸種麵包、可頌層疊和水合比例，和這個問題無關。

**Q37**：我翻了你 Workspace 裡跟 tallyrun 有關的筆記，這幾則記錄的都是測試逾時設定——預設 60 秒、整合測試可以拉到 120 秒、逾時會標成 TIMEOUT 等等 [4][5][6]。裡面沒有提到 tallyrun 支援哪些程式語言，所以從你現有的筆記我無法回答這個問題。

**Q38**：[mock] Sai (development fallback). Acknowledged: Workspace Knowledge (bounded material retrieved for this request because it is RELEVANT — retrieval relevance is not authority or verification). Each item has a citation id like...

**Q39**：我翻過了你 Workspace 中跟 Ondine Labs 有關的資料——都是那份定價實驗的內容，提到的是中間方案被選的比例（61%）、拿掉貴的方案後的變化（38%），以及誘餌本身幾乎沒人選這類的數字。 [1][2][3][4][5][6] 裡面完全沒有 Ondine Labs 一整年的營收數據。所以我目前無法回答這個問題。

**Q40**：根據你提供的資料，沒有任何一項提到 Kestrel Allotment Society 的會員人數。我只看到關於他們高溫堆肥的碳氮比（30:1） [1] 以及 Kestrel Labs 的分支命名規則 [2][3][4]，因此無法從你的 library 回答這個問題。

</details>

## 六、LIB-GRANT-CHAIN-001 之後的分類與衝突（2026-10-30）

LIB-GRANT-CHAIN-001（ADR-087，proposed）讓整理、Library Jobs 與精華沿著同一個服務的模型鏈換模型；成長照一般路由。下面的數字是第一輪程式碼量到的，那時成長也走模型鏈。這一段只重量分類與衝突兩個階段（`--phases classify,conflicts --answer-providers qwen`）。匯入與啟用一定會跑。

- 程式碼：分支 `fix/lib-grant-chain-001`，rebase 前的基底是 origin/main `7efdc05`（Qwen GENERAL 鏈 14 個模型）。腳本的同意改送 `chain`，和 UI 一樣。
- 隔離方式和第二段相同：新的暫存 SAI_ROOT、SAI_REQUIRE_ISOLATED_ROOT=1、隨機 port。金鑰只從 `.env.local` 讀進子程序的環境變數。
- 開跑時 `qwen3.8-max` 已經用完額度。請求改由鏈上的下一個模型回答，沒有換到別的服務，也沒有落到 mock。
- **這次量測時，成長也走模型鏈（第一輪 `dddbbee`）。** 第二輪把成長改回一般路由，留給 GROWTH-PROVIDER-BIND-001。所以下表的成長 98/98，以及依成長架位算出的分類與衝突，量的是第一輪的程式碼。第二輪的程式碼沒有重量（只用 mock）。

| 指標 | post-002（第五段） | LIB-GRANT-CHAIN-001 之後 |
|---|---|---|
| 成長成功 | 0/98 | 98/98 |
| 分類：領域正確率 | 0.0% | 5.1% |
| 分類：主題同架配對 F1 | 3.1% | 1.0% |
| 整理寫下的提議 | 0（no_model） | 0（40 筆都因 over_limit 丟掉） |
| 衝突：找到／金標 | 0/13 | 0/13（金標配對都不在同一個主題） |
| 精華呼叫 | — | 63 次，59 次成功，4 次 no_logic |

| 階段 | 秒 | 模型：呼叫數、輸入、輸出 token |
|---|---|---|
| 啟用（成長） | 2,500 | qwen3.7-max-preview：98 次、149,613、379,860 |
| 分類 | 80 | qwen3.7-max-preview：1 次、6,411、13,838 |
| 衝突 | 2,544 | qwen3.7-max-preview：61 次、84,018、384,741；qwen3.7-max-2026-06-08：2 次、2,415、11,895 |

- 費用：估計 0 USD。這兩個模型在免費額度內，也沒有列表價。合計 162 次呼叫、242,457 輸入 token、790,334 輸出 token。
- 衝突階段途中，`qwen3.7-max-preview` 被拒，請求換到鏈上的 `qwen3.7-max-2026-06-08`。

讀法：

- 模型鏈有效：成長走鏈時從 0/98 變成 98/98。成長改回一般路由後，這個數字要等 GROWTH-PROVIDER-BIND-001 再量。
- 分類仍然很低，原因已經不是沒有模型。成長替 98 份文件建出 53 個領域、63 個主題（金標 8 個領域、16 個主題）。整理想把文件移到新架位時，領域編號已經用完，40 筆提議全部算 `over_limit` 丟掉。
- 衝突 0/13 跟著分類：每組金標衝突的兩份文件都不在同一個主題，精華看不到這兩份放在一起。
- 給 Fable 決定是否開票：成長建出太多領域，讓整理放不下新架位。

## 七、LIB-GROWTH-DOMAIN-CAP-001 之後的分類（2026-10-31）

LIB-GROWTH-DOMAIN-CAP-001 改了兩件事。第一，成長建立領域前先找既有的領域：同一個概念，或和領域名稱、領域裡既有概念有相同的詞，就放進那個領域；多個領域都有的詞（例如 protocol）不算。第二，整理的新架位超過上限、或編號用完時，提議不再丟掉，改成放進最接近的既有架位，並記下原本提議的架位。上限（8 個領域、每個領域 9 個主題）不變。

- 程式碼：分支 `fix/lib-growth-domain-cap-001`，基底 origin/main `b2c4c43`，量測用 `fe24698`。只量分類（`--phases classify --answer-providers qwen`）。
- 隔離方式和第二段相同：新的暫存 SAI_ROOT、SAI_REQUIRE_ISOLATED_ROOT=1、隨機 port。金鑰只從 `.env.local` 讀進子程序的環境變數。
- **正式量測照票上的指令跑，成長沒有模型。** 目前的啟用沒有授權，成長照一般路由。一般路由的第一個模型 `qwen3.8-max` 已用完免費額度，改由假模型回答，成長沒有建出概念。所以正式量測量的是整理本身。
- **診斷量測讓成長有真模型。** 只在暫存 SAI_ROOT 的 `config/models.yaml` 把 Qwen 的預設模型改成鏈上還有額度的模型，模型鏈不變。36 份的改前與改後用同一個模型（`qwen3.7-max-2026-06-08`），改前的程式碼是 `b2c4c43`。100 份用 `qwen3.7-max-2026-05-20`。

| 指標 | 第六段（98 份） | 正式量測（100 份） | 診斷 36 份，改前 | 診斷 36 份，改後 | 診斷 100 份，改後 |
|---|---|---|---|---|---|
| 成長成功 | 98/98 | 0/98（假模型） | 36/36 | 36/36 | 70/98 |
| 成長建出的領域候選 | 104 | 0 | 32 | 12 | 30 |
| 分類後的領域 | 53 | 8 | 16（含未分類） | 4 | 8 |
| 分類後的主題 | 63 | 18 | 23 | 18 | 30 |
| `over_limit` 丟掉的提議 | 40 | 0 | 36 | 0 | 0 |
| 改成合併的提議 | — | 10 | — | 36 | 98 |
| 領域正確率 | 5.1% | 89.4% | 5.6% | 0.0% | 25.5% |
| 主題同架配對 F1 | 1.0% | 78.5% | 0.0% | 47.5% | 76.3% |
| 領域同架配對 F1 | — | 85.2% | 32.4% | 70.0% | 70.8% |

| 量測 | 模型：呼叫數、輸入、輸出 token |
|---|---|
| 正式量測（整理） | qwen3.7-max-2026-06-08：3 次、14,060、29,405 |
| 診斷 36 份，改前 | 成長 qwen3.7-max-2026-06-08：36 次、42,301、126,246；整理 1 次、5,379、12,444 |
| 診斷 36 份，改後 | 成長 qwen3.7-max-2026-06-08：36 次、42,877、139,148；整理 1 次、5,438、11,191 |
| 診斷 100 份，改後 | 成長 qwen3.7-max-2026-05-20：70 次、114,161、256,864；整理 qwen3.7-max-2026-06-08 1 次、6,188、13,793，qwen3.7-max-2026-05-20 2 次、9,187、17,830 |

- 費用：估計 0 USD。這些模型都在免費額度內，也沒有列表價。另外先跑了一次 36 份的改前正式指令（整理 1 次、5,095、8,700）。合計 151 次呼叫、244,686 輸入 token、615,621 輸出 token。
- `qwen3.8-max` 與 `qwen3.7-max-preview` 開跑時已用完額度；整理沿著鏈改用下一個模型。

讀法：

- 提議不再丟掉：每一次量測的 `over_limit` 都是 0，超過上限的提議都改成合併。
- 先找再建有效：同樣 36 份、同一個模型，成長建出的領域候選從 32 個變成 12 個，分類後的領域從 16 個變成 4 個。
- 分組變好，名稱沒有變好。成長建出 8 個以上的領域時，樹已經滿了，整理提的大類名稱（例如「烘焙」）放不進去，只能併進成長取的領域。成長用概念標題當領域名稱（例如「3-2-1 Running Plan」），所以 100 份的主題 F1 是 76.3%，領域正確率只有 25.5%。成長沒有模型時，整理自己命名，正確率是 89.4%。
- 正式量測裡，攝影的 8 份併進「健康醫療」。模型先用了 8 個領域編號，其中「健康醫療」與「運動健身」都是健康；第 9 個主題「攝影」找不到相近的領域，就退到樹上的第一個領域。Owner 可以略過這些提議。
- 診斷 100 份的成長只有 70/98 成功：`qwen3.7-max-2026-05-20` 逾時，一般路由沒有沿著鏈換模型。
- 給 Fable 決定：
  - 樹的上限要不要只算有編號的領域（`MAX_DOMAINS` 不變）。這樣整理可以替成長的領域取大類名稱。
  - 或是在合併提議上，讓 Owner 一鍵把領域改成原本提議的名稱（`merged_from` 已經記下）。
  - 來源啟用的成長要不要帶授權走模型鏈。
