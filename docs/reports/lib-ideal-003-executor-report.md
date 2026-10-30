# LIB-IDEAL-003 執行者報告：長文件深層理解與結構化萃取

分支：`worktree-agent-aa4e2a78c14b89d3a`（rebase 到 `origin/main` 的 `083ee2f`）。已提交，未推送。

## 設計

長文件的理解是一個衍生結果，和本質萃取一樣，狀態是 `unconfirmed`。它不寫 Knowledge、候選、Claim、Evidence 或 Self，也不讀、不改 B2。

1. **分段**：用 LIB-IDEAL-002 的 segments（`Library.segments`），依順序組成窗格，每格最多 3,500 字元。每一行標成 `[segment id · p.N · 章節] 內文`。同樣的 segments 一定組出同樣的窗格。
2. **逐格萃取（map）**：每格一次呼叫，回傳概念（最多 8 個）和主張（最多 20 個）。每個主張有引文、segment id、`modality`（asserted、hedged、conditional）、條件、`because`（同一格裡的理由）和歧義說明。
3. **彙整（consolidate）**：一次呼叫，只看每個項目的 id、類型、章節和文字，只能回傳 id：`same`、`contradictions`、`because`。它不能新增或改寫主張。
4. **本地檢查**：
   - 引文必須在指定的 segment 裡（找不到時，在同一版本的其他 segment 找，找到就改指那一段）。
   - 主張裡的每個數字必須在引文或那一段裡。
   - 通過是 SUPPORTED，不通過是 INSUFFICIENT 並保留原因，沒有引文是 INFERRED。不通過的項目不丟。
   - 每個引文都帶頁碼（PDF）、段落和章節。
5. **保留不確定**：主張的標記有 hedged、conditional、ambiguous、framed、contradicted。來源是模型回報，加上本地的中英文提示詞（例如 may、如果）。合併不會移除任何標記。矛盾的兩邊都保留，並互相指向（`contradicted_by`）。
6. **防止抹平**：
   - 數字不同的兩個主張，即使模型說 `same`，也不合併（量測時看到模型把「12 小時」和「18 小時」併成一個）。
   - 合併後保留被併入的原文（`merged [{id, text}]`），也保留它的引文。
   - 概念的定義有數字時，也加成一個主張（`from_concept`），讓彙整步驟看得到（量測時看到 Qwen 把整章的事實只放進概念定義）。
7. **可重跑**：每次呼叫的回答在下一次呼叫前寫進 `understand.jsonl`。重跑時沿用已存的回答，只送沒有回答的窗格；`force` 全部重送。某一格失敗時結果是 `partial`，重跑只問那一格，再重新彙整。
8. **跨窗格配對（第二輪）**：彙整之後，本地挑出不同窗格的主張配對，最多 40 對。
   - 一對要有至少兩個相同的內容字，或兩邊都提到同一個概念。
   - 同一個單位但數字不同、只有一邊有否定詞（not、不、沒有）、或有一邊像結論（should、因此），會排在前面。
   - 再多一次呼叫，只能回答配對 id 和關係：contradicts、because、none（because 要說哪一邊是理由）。
   - 不認得的配對 id 不算；回答裡的文字一律不保留；「數字不同不合併」的規則不變。
9. **關閉推理（第二輪）**：Qwen 的推理系列（qwen3*、qwen-plus*、qwen-flash*、qwen-turbo*）送出時帶 `enable_thinking: false`。每一筆回答和結果都記 `thinking_off`。產品的 60 秒逾時沒有改。
10. **授權**：`GET /v1/library/sources/{id}/understand` 回傳預覽和已存結果；`POST` 需要符合預覽的 consent（purpose、provider、scope = 來源 id 加 content_hash）。服務只用預覽指定的那一個（`allow_fallback=False`、`only_providers`）。

### 為什麼沒有用 Library Jobs

Library Jobs 一個工作只有一次模型呼叫（`provider_call` 只有一筆），授權預算和「送出後沒有回答就不重送」都綁在這一次呼叫上。長文件要 N+1 次呼叫。要套用，得把 job 改成多次呼叫，並重寫 grant 的用量和 recovery 規則，這是另一個設計決定。這張票先用自己的逐次存檔達成可重跑。POST 是同步的：不能中途取消，也沒有呼叫或 token 預算上限。多次呼叫的 Library Job 是 LIB-IDEAL-007（AUTO+JOBS-002），這兩項都等它。

## 第十三輪：羅馬數字與概念名稱的數字（最後一輪）

第十一位驗證員依新的停止規則，只列出兩個阻擋項，兩個都是常見、可重現的誤判 SUPPORTED。驗證員的測試在 scratch 的 `v11/test_v11.py`，沒有改；同樣的檢查寫進 `tests/knowledge/test_understand_round13.py`。只改這兩項，全部用 mock。

1. **ASCII 羅馬數字**：
   - 以前「Phase III」會被「Phase II」支持，「Type I／II」「Chapter IV／VI」也一樣。
   - 現在 2 個字母以上、全部大寫、由 IVXLCDM 組成的有效羅馬數字，算數字片段，尾巴照一般規則。
   - 單獨的 I、V、X 只有接在 Phase、Type、Stage、Grade、Class、Chapter、Part、Section、Article、Volume、Book、Act、Level、Tier、War（和它們的複數）後面才算，所以代名詞「I」不算。
   - 「World War II」和「World War I」不同。
   - 做法：小寫化之後大小寫就沒了，所以在原文上找羅馬數字，每個字母讀成同值的 Unicode 小寫羅馬數字字元（例如 I 讀成 U+2170）。這些字元本來就是數字字元。
   - 代價：全部大寫、剛好是有效羅馬數字的字（例如 CD、MIX、DIV）也算數字。
2. **概念名稱的數字**：`parse_window` 以前只用定義做引文檢查。現在名稱和定義一起檢查，所以名稱是「Tier 3 discount」、原文寫「Tier 2」的概念是 INSUFFICIENT。代價和主張相同：名稱裡的數字在原文裡後面接了別的字時，也會顯示「證據不足」。

`v11/test_v11.py` 還有 4 個失敗，都是驗證員標成後續處理的罕見情況：數字詞被看不見的字元切開（軟連字號、零寬空格）或混入西里爾字母 о（`test_hidden_number_word_is_not_supported` 的 3 個參數，和 `test_hidden_number_words_never_merge`）。這一輪沒有改。上半年／下半年、more／less than、5 mg/kg 對 5 mg/day 是語意問題，不是數字原文，交給 LIB-IDEAL-004 的過度推論檢查。

## 第十二輪：連字號尾巴、上標正負號、數字詞字根與可編碼的存檔

第十位驗證員對 `54ed6d5` 判 FAIL。驗證員的測試在 scratch 的 `v10/test_v10.py`，沒有改，17 個全部通過；同樣的檢查寫進 `tests/knowledge/test_understand_round12.py`。全部用 mock。

1. **連字號尾巴**：數字和字母中間直接夾一個破折號時，後面的字母算進尾巴。所以「4-week」和「4-month」、「10-mg」和「10-g」、「five-star」和「five-room」是不同的片段。
2. **上標的正負號**：
   - 一串上標或下標字元只保留一個記號，所以 10⁻³ 是片段 `10^-3`，和 10³ 不同。
   - 前面沒有數字的上標記號也開始一個片段，所以 s⁻² 是 `^-2`，和 s² 不同。
   - 後面沒有數字的上標正負號會接在片段後面，所以 10⁺ 是 `10^+`。
3. **數字詞字根（fail closed）**：
   - 英文字裡只要有 3 個字母以上的數字詞字根（例如 twentyone、halves、zeroes、fourscore、firstly、fortnight、twelvemonth），又不在任何片段裡，主張就是 INSUFFICIENT。
   - 例外清單 `STEM_ALLOWLIST` 只放在測試文字裡實際看到、又不是數字的常用字，例如 money、often、content、shorten。共 61 個字。
   - 量測：L001、001 基準集的 101 份文件和英文手冊，共 104 份文字、11,492 個字（1,672 個不同的字）。
     - 只用第一版清單（48 個字）時，清單用到 100 次（14 個不同的字），另有 16 次（13 個不同的字）是誤判的常用字，例如 shorten、sooner、concept、retention。
     - `test_extraction_cites_segments_and_keeps_uncertainty` 因為 shorten 失敗，所以把這 13 個看到的字加進清單。「eighteenth」是數字詞，已經從清單移除。
     - 現在的清單用到 116 次（27 個不同的字）。剩下被抓到的只有數字詞或時間單位：score 61 次、thirds 4 次、seconds 2 次、tenths 1 次。
     - 代價：沒在測試文字裡出現過的常用字（例如 tense）會讓主張顯示「證據不足」。只有看到時才加進清單，不會先加。
4. **每一列都可以編碼**：`understand.jsonl` 的每一列和每個結果，寫入前都經過同一個檢查（`_clean`）。孤立的 surrogate（在 usage、原文或章節標題裡）換成 U+FFFD。`windows()`、`preview()` 和雜湊值用同樣的安全文字，所以 `extract()` 和 `preview()` 不會丟例外。
5. **找不到的引文存成空的**：引文在原文裡找不到、或對不回原文時，存下的引文是空的（`null`），並標 `unmapped: true`，主張是 INSUFFICIENT。模型自己寫的引文絕不存成證據。只有完全沒給引文時才是 INFERRED。SPEC 和兩份手冊都寫了這一點。
6. **配對的上限**：
   - `candidate_pairs` 每次最多評分 `MAX_CANDIDATES = 2000` 對，先從比較少主張共用的桶開始。
   - 主張裡的概念名稱，用 Aho-Corasick 一次掃過找出（`_NameFinder`），測試用隨機文字和直接搜尋比對。
   - `v10/perf_adv.py`：200,000 字時 `extract` 2.64 秒、`candidate_pairs` 0.42 秒；400,000 字時 5.03 秒和 0.88 秒，大致是線性。repo 測試比較 100,000 字和 400,000 字，上限放寬，避免機器慢時誤判失敗。
7. **分數字元**：¼ 這類分數字元寫成 `1/4`，不會變成「1 4」兩個數字。

付出的代價（重新量測）：驗證員的 16 句改寫是 **15/16**，6 句引文檢查是 **6/6**，都和第十一輪相同。

驗證員舊測試裡依規則失敗的，仍然只有那兩個：`v3` 全形冒號、`v4` 五成員群組。

## 第十一輪：上標、英文數字詞、例外與速度

第九位驗證員確認 fail closed 對每一個 Unicode 數值字元都成立，但對 `1c77594` 判 FAIL，列出剩下的漏洞。驗證員的測試在 scratch 的 `v9/`（`test_v9.py`、`probe_raise.py`、`perf.py`），沒有改，全部通過；同樣的檢查寫進 `tests/knowledge/test_understand_round11.py`。

1. **上標與下標**：NFKC 會把 10² 變成 102、5¹ 變成 51。現在先把上標數字或符號寫成「^」加數字、下標寫成「_」加數字，再做 NFKC；^ 和 _ 也是連接符號。所以 10² 是片段 10^2，不會等於 102。
2. **英文數字詞**：
   - 下面這些都算數字：
     - 複數的量級詞：tens、dozens、hundreds、thousands、millions、billions、trillions；
     - 所有序數：first 到 twelfth、thirteenth 到 ninetieth、hundredth、thousandth、millionth、billionth；
     - once、twice、thrice。
   - fail closed：建立在數字詞上、又不在任何片段裡的英文字（例如 tenths、sixties、fourfold、ones），由 `stray()` 回報，和數值字元一樣讓主張 INSUFFICIENT。
3. **小數點**：連接符號加入 U+066B、U+066C、U+00B7（·）、U+2027（‧）。
4. **extract() 的例外**：
   - 回答裡有孤立的 surrogate（例如跳脫字元 \\ud800）時，在解析和存檔之前就判成壞回答，重跑會再問。
   - 存結果時，如果某一列還是無法編碼，就存成失敗的一次（`result_not_encodable`），絕不丟例外。
   - `probe_raise.py` 現在回傳 `ok=False`，沒有例外。
5. **速度**：
   - `candidate_pairs` 每個名稱只正規化一次。用名稱長度的子字串查集合，找出主張提到的概念。
   - 用「內容字或概念 → 主張」的反向索引配對，每個桶最多比 40 個主張（`BUCKET_CAP`）。
   - 備援的引文搜尋，每個段落每次執行只正規化一次（快取），對回原文的對照表也快取。
   - `_framed` 只讀引文前後的一小段。
   - `v9/perf.py`（200,000 字）：`far` 從 30.2 秒降到 2.4 秒，`multi` 2.2 秒，`single` 0.5 秒。
   - 新測試用比較寬的上限，避免機器慢時誤判失敗。
6. **概念合併的裁定**：名稱的片段和定義的片段分開比，兩者都相同（或兩邊都沒有）才合併。「Tier 2／week 3」和「Tier 3／week 2」不會合併。docstring 和 SPEC 都照這個寫。

付出的代價（重新量測）：驗證員的 16 句改寫是 **15/16**，6 句引文檢查是 **6/6**，都和第十輪相同。

驗證員舊測試裡依規則失敗的，仍然只有那兩個：`v3` 全形冒號、`v4` 五成員群組。

## 第十輪：讀不懂的數字字元一律不通過

第八位驗證員確認對回原文的做法成立，但對 `8d58946` 判 FAIL。所有漏洞的原因相同：片段讀取器不認得某個字元時，就不產生片段，而沒有片段的項目會無聲地通過。這一輪修整類問題，不是修個案。驗證員的測試在 scratch 的 `v8/test_v8.py`，沒有改，全部通過；同樣的檢查寫進 `tests/knowledge/test_understand_round10.py`。

1. **出錯時不通過（fail closed）**：
   - 主張或概念的原文裡，只要有 Unicode 數值的字元（阿拉伯-印度數字、½、①、上標、壹、廿、Ⅲ 等）不在任何片段裡，引文檢查就判 INSUFFICIENT。
   - 合併時，這個字元算成它自己的片段，所以只有完全相同才會合併。
   - 這個檢查是在原文上做，所以 NFKC 之後變成字母的 Ⅲ（iii）也抓得到。
   - 新測試走過一份 Unicode 數值字元的樣本：每隔 7 個取 1 個，再加上指定的字元，共 300 個以上。每一個都不能誤判 SUPPORTED，也不能被合併。
2. **數字字元**：
   - 數字串加入大寫數字（壹貳參肆伍陸柒捌玖拾佰仟）、廿卅卌、簡體的两万亿，以及兆。
   - 其他所有有 Unicode 數值的字元，也都算數字字元。
   - 代價：「參與」「參考」的「參」現在也是數字，會產生片段。
3. **破折號**：任何 Unicode Pd 字元和 U+2212，前面沒有數字時是負號，夾在兩個數字之間時是範圍。
4. **尾巴**：數字後面的任何 Unicode 字母都會保留，例如 µg、ドル、달러、Ω。上限是 4 個非 ASCII 字母，或 2 個英文字；「5 million」的 million 這種量級詞也算在尾巴裡。
5. **英文數字詞**：
   - 加入 million、billion、trillion、half、quarter、dozen。
   - 「a」「an」只有後面接量級詞時才算數字。
   - 「and a half」「and a quarter」可以連接數字詞。
   - 所以「a million users」和「a billion users」不同。
6. **概念名稱**：合併時，名稱和定義的片段一起比（彙整的 `same`、群組的遞移檢查、同名自動合併）。名稱的合併鍵加入名稱的片段，所以「Tier 1.5」和「Tier 15」不會被當成同名。

付出的代價（重新量測）：驗證員的 16 句改寫是 **15/16**，6 句引文檢查是 **6/6**，都和第九輪相同。

驗證員舊測試裡依規則失敗的，仍然只有那兩個：`v3` 全形冒號、`v4` 五成員群組。

## 第九輪：數字對原文檢查，片段尾巴加長

第七位驗證員確認片段規則本身成立，但對 `f1fcfd0` 判 FAIL，指出三個漏洞。驗證員的測試在 scratch 的 `v7/test_v7.py`，沒有改，19 個全部通過；同樣的檢查寫進 `tests/knowledge/test_understand_round9.py`。

1. **數字對原文檢查，不是對模型的引文（阻擋項）**：
   - 以前用 `grounding.normalize`（忽略標點與空白）找引文的位置，數字卻和模型的引文比對，存下的也是模型的引文。所以原文「3.5 million」會支持主張「35 million」，「-5 degrees」會支持「5 degrees」。
   - 現在引文找到之後，會對回它在原文段落裡涵蓋的那一段原文（`_source_range`）。存下的引文是這段原文，數字也和這段原文涵蓋的片段比對。
   - 只碰到一部分的片段會整個算進來：例如引文從「1,205」的「205」開始，就用「1,205」來比。
   - 對不回原文時是 INSUFFICIENT。
2. **不同的數字原文不再產生相同的片段（阻擋項）**：「+」改成數字後面實際的漢字，最多 4 個，遇到非漢字或數字字就停（3個月、3個人參與、5年前、5年後、一成以上、一成不變都不同）。英文最多接 2 個字（5 million dollars 和 5 million euros 不同）。
3. **片段不再被拆開或失去正負號（阻擋項）**：
   - 「and」只有在後面接數字詞時才連接，所以 two hundred and ten 和 two hundred and five 是不同的片段。
   - 兩個數字中間有空白的連字號（10 - 20）是範圍，不是負號；連字號只有在前面沒有數字時才是負號。
   - 正負號詞後面可以接任何空白，換行也算，最多 8 個字（minus\n5、minus    5 都是一個片段）。

付出的代價（重新量測）：

- 驗證員的 16 句改寫（`v3/probe_numbers.py`）：**15/16** 被判 INSUFFICIENT，和第八輪相同；只有「第一章介紹方法」通過。
- 驗證員的 6 句引文檢查（`probe_cite.py`，現在用原文檢查）：**6/6** 被判 INSUFFICIENT。比第八輪多了「第7週的重點是第一次節奏跑」：尾巴加長後，主張是「7週的重點」，原文是「7週第」。其他 5 句的原因和第八輪相同（寫法不同，或數字後面接的字不同）。

驗證員舊測試裡依規則失敗的，仍然只有那兩個（`v3` 全形冒號、`v4` 五成員群組），原因見第八輪一節。

## 第八輪：不再把數字換算成數值，改比對數字的原文

第六位驗證員對 `0cb813c` 判 FAIL。把數字換算成數值，一直產生新的漏洞：比例與日期的順序不見（1:8 對到 8:1、2024-10-09 對到 2024-09-10）、四捨五入到小數 4 位、3萬被讀成兩個數字、十分的慣用語吃掉六十分的十、正負號詞被忽略、重複的數字只檢查一次、三點對到三點半、一成不變被當成 10%、只有 $ 算貨幣。依協調者的決定，拿掉所有數值換算，改成比對數字的原文。驗證員的測試在 scratch 的 `v6/`，沒有改；同樣的檢查寫進 `tests/knowledge/test_understand_round8.py`。

**數字片段（span）**：NFKC 並轉小寫之後，下面幾段接在一起，中間的空白拿掉（每段之間最多 3 個空白）：

- 前面可有一個正負號詞：-、−、minus、negative、負、零下；
- 前面可有一個貨幣符號（任何 Unicode Sc 字元）或 #；
- 一串數字：半形數字、〇零一二兩三四五六七八九十百千萬億半，或英文數字詞（twelve、twenty-four、dozen、fifth 等），之間可用 . , : / - – ~ 至 到 比 點 分之 連接，連接符號保留在原文裡；
- 後面可有一個符號：%、‰、°、貨幣符號；
- 再接下一個英文字，或下一個不是數字的漢字。

不換算成數值，所以 2024-10-29 和 2024年10月29日 是不同的片段（已接受）。沒有慣用語清單：「一般」「十分」裡的數字也是片段。超過 32 字的片段會截成 32 字加上整段的雜湊，只會對到自己。所有寫法都是一次從左到右讀完。

和協調者規格不同、但都是更安全方向的兩點：

1. **英文數字詞也是數字**：規格只列了阿拉伯數字和中文數字。沒有這一條，`v2` 的「every twelve hours」對「every twenty-four hours」兩邊都沒有片段，就會被合併（不安全）。
2. **漢字後面還有漢字時，片段結尾加「+」**：只看下一個漢字時，「成本下降一成」和「價格一成不變」都是「一成」，`v6` 的測試會誤判 SUPPORTED。加了「+」之後，兩者是「一成」和「一成+」。

**引文規則**：只看引文。引文裡片段的多重集合，必須包含主張的多重集合（用 Counter，次數也要夠）；否則是 INSUFFICIENT。

**合併規則**：兩個項目只有在片段的多重集合相同，或兩邊都沒有片段時，才能合併。主張合併、彙整的 `same`、概念合併、同名自動合併都一樣；群組裡的成員片段都相同，所以和第一個成員比一次就是遞移的檢查。片段依文字快取（`lru_cache`），名稱的正規化也快取。800 個同名概念的合併檢查，從 156 秒降到 0.4 秒；新增一個 2 秒內的測試。

**刪掉的程式**：數值換算、別名表、慣用語清單都刪了。`understand_numbers` 只有本票使用（已 grep 確認）。為了驗證員舊測試的訊息，保留 `quantities()` 和 `grouped()` 兩個很小的相容函式，它們只回傳片段。

**付出的代價（重新量測）**：

- 驗證員的 16 句改寫（`v3/probe_numbers.py`）：**15/16** 被判 INSUFFICIENT。只有「第一章介紹方法」寫法完全相同而通過。其他的數字寫法都不同，例如：
  - 三十分鐘對 30分鐘、四度對 4度、三成對 30%、一個半小時對 1.5小時；
  - 主張或來源有「一般」「一起」「統一」「十分」「之一」「一些」「一定」「一直」「一致」這類含數字字的詞，另一邊沒有；
  - one finding、no one、an hour and a half、one to eight 對 1:8。
- 驗證員的 6 句引文檢查（`probe_cite.py`）：**5/6** 被判 INSUFFICIENT。只有「第 7 週第一次」對「第7週的…第一次」通過。其他是寫法不同：
  - 12 公里對 12 km、十二小時對 12 小時；
  - 「週二需要」「週六的」：漢字後面的字不同；
  - 「一次」不在引文裡；
  - 200 m 本來就不在引文裡，這一條判 INSUFFICIENT 是對的。
- `v6/e2e_label.py` 的 5 組都是 INSUFFICIENT。

驗證員舊測試裡，因為新規則而失敗的（依指示沒有改那些檔案）：

1. `v3/test_v3.py::test_a_full_width_colon_turns_a_count_into_a_ratio`：要求「週二 4 × 400 m」被「週二：4 × 400 m」支持。這是兩種寫法相等：NFKC 之後全形冒號變成 `:`，「二:4」是一個片段，主張的是「二」和「4」，兩者不同。
2. `v4/test_v4.py::test_four_member_mixed_unit_group`：要求「Kept at 25 °C.」併進「The starter.」的群組。兩者的數字原文不同（一個有 25°c，一個沒有數字），新規則不允許合併。

`adv/`、`v2/`、`v3/`、`v4/`、`v5/`、`v6/` 其他所有測試都通過。repo 裡舊的、依數值換算寫的期待已刪除；比例 1:2:2、12–18 小時、日期、比例兩邊都要有數字這些安全期待，改用片段的寫法放回 `test_understand_round8.py`。

## 第七輪：第五次獨立驗證 FAIL 後，改成更簡單、更嚴格的規則

第五位驗證員對 `25bcadb` 判 FAIL。一個個修補例外的做法一直不收斂（例如停用清單把「為期五週」「第五週」「每週兩次」的數字藏起來），所以依協調者的決定，整個換成一條更簡單、更嚴格的規則。驗證員的測試在 scratch 的 `v5/`，沒有改；同樣的檢查寫進 `tests/knowledge/test_understand_round7.py`。

**一個 tokenizer**（`sai/runtime/understand_numbers.py` 的 `tokens()`）：

- 文字裡的每一個數字都是一個 token (數值, key)。數字包括半形與全形阿拉伯數字、小數、千分位、正負號、中文數字（兩、半、一個半）、英文基數與序數詞（twelve、a dozen、fifth、3rd）、百分比（30%、百分之三十、三成）和分數（三分之二、two-thirds）。
- key 是數字後面的單位，或後面的下一個英文字或漢字，經過同一張別名表（h、hr、hours、小時都是 hour）。序數（第五、fifth、3rd）標成 `ordinal:`。數字前面的貨幣符號（$15）就是 key。後面什麼都沒有的數字，key 是空字串。
- 只略過完全沒有數字意思的詞（`IDIOMS`：一般、一些、一定、一直、一致、一起、一樣、萬一、統一、唯一、三明治；十分，但十分鐘不算）。`STOP_BEFORE` 等所有「因為前面的字就丟掉數字」的規則都刪掉了。
- 超過 18 個字的數字串是一個值為 None 的 token：它對不到任何東西，也會擋住合併。所以 5,000 個「一」不會再讓 `int()` 丟例外。
- 空白只容許 0 到 3 個（不再是 `\s*-?\s*`）。200,000 字、每個數字後面接 300 個空白，0.06 秒讀完。

**合併規則**：兩個項目只有在數字的多重集合相同（不看 key）時才能合併。任何一個數字不同，就不合併。主張合併、彙整的 `same`、概念合併、同名自動合併都一樣，群組裡每一個成員都要比。

**引文規則**：只看引文本身，不看段落其他部分。主張的每一個 token，都要在引文裡找到數值相同、key 也相同的 token；沒有單位的數字只對沒有單位的數字。只要有一個對不到，就是 INSUFFICIENT。「數量 1 可以不出現」和「量測單位可以對到沒有單位的數字」這兩條例外都拿掉了。

**付出的代價（正確的改寫被判成 INSUFFICIENT）**：

- 驗證員的 16 句改寫（`v3/probe_numbers.py`）：**5/16**。
  1. 「這是本研究最重要的發現之一」：「之一」現在是數字 1，來源沒有。
  2. 「One finding is that they brew it for 12 hours.」：one 是數字 1（key finding），來源沒有。
  3. 「No one on the panel preferred batch A over batch B.」：one 是數字 1（key on）。
  4. 「Brewing took 1.5 hours.」對「an hour and a half」：an hour and a half 沒有被讀成 1.5。
  5. 「Brew at a ratio of one to eight.」對「1:8」：key 不同（to 對空字串）。
- 驗證員的 6 句引文檢查（`probe_cite.py`）：**3/6**。
  1. 「Week 1 週二需要進行 4 × 400 m 的間歇訓練，每趟之間慢跑 200 m。」：主張的 1 週與「週二需要」的 2，在引文「週二：4 × 400 m 間歇」裡 key 不同；200 m 不在引文裡。
  2. 「週六的長跑距離為 12 公里。」：週六的 6（key 的）不在引文裡（引文是「週六：長跑 12 km」，key 是空字串）。
  3. 「比賽當天每20分鐘補水一次。」：「一次」的 1 不在引文裡。
- `v5/probe.py` 的 40 組「數字不同」：沒有一組誤判 SUPPORTED，也沒有一組被錯誤合併，只有「百分之三十」對「30%」被判相同。這兩個數值本來就相同（都是 30%），不算錯誤。

驗證員舊測試的改變：

- `v4/test_v4.py::test_four_member_mixed_unit_group` 在新規則下失敗。它要求「Kept at 25 °C.」併進「The starter.」的群組，但這兩個項目的數字不同（一個有 25，一個沒有數字），新規則不允許合併。這不是改寫寬鬆度的問題，是新的合併規則本身的結果；這個檔案依指示沒有改。
- 其他 `adv/`、`v2/`、`v3/`、`v4/` 的測試都通過。
- repo 測試裡依舊規則寫的期待，已改成新規則，並各加一行說明：
  - `test_understand_round4.py`：比例與範圍的寫法；
  - `test_understand_round5.py`：無數字成員、IDIOMS、日期、16 句改寫的已知結果；
  - `test_understand_round6.py`：停用清單、無單位數字、數量 1、五個成員的群組。

## 第六輪：第四次獨立驗證 FAIL 後的修正

第四位驗證員確認第五輪的修正都成立（遞移合併、consent 呼叫數、並行保護、白名單），但對 `926b17d` 判 FAIL。根本問題是：封閉的單位清單在出錯時是不安全的。清單外的數量會消失，兩個空集合比較起來又相等，所以「三張」和「五張」會被合併。驗證員的測試在 scratch 的 `v4/test_v4.py`，沒有改；同樣的檢查寫進 `tests/knowledge/test_understand_round6.py`。

設計改成一條規則：**合併時數量讀得很寬，數量不同就絕不合併；引文檢查寧可判 INSUFFICIENT。** 仍然只有一個讀取器 `quantities(text, broad=True)`。

1. **合併不再漏掉清單外的數量（阻擋項）**：
   - 中文數字後面接任何一個漢字，就是以那個字為單位的數量（三張、六位）。阿拉伯數字直接接漢字也一樣（3張）。
   - 英文數字詞後面接名詞，就是以單數名詞為單位的數量（three pages、one meeting）。
   - 數字不是數量的少數情形寫在同一個地方：`STOP_BEFORE`（第、之、統、唯、週、星期、同、單、專、不）、`STOP_WORDS`（一般、一些、一定、一直、一致、一起、十分、千萬、萬一、一樣、三明治等）、`EN_STOP`（of、to、no one 等）。
   - 讀錯一個數量，最多只會讓合併停下來，這是安全的方向。三張／五張、兩本／三本、三種／四種、四項／五項、兩篇／六篇、六位／兩位都不會合併。
   - 「簽核流程」的三位／兩位定義不會自動合併，而且兩個都變成主張。有數字的定義現在一定變成主張，標籤沿用概念自己的標籤，所以沒有引文支持的數字會顯示成 INSUFFICIENT，不會消失。
2. **引文檢查不會誤判 SUPPORTED（應修項）**：主張和引文／段落用同一個寬讀取器。
   - 沒有單位的數字，只能對到沒有單位的數字，絕不對到其他單位下的數字。
   - 時間、長度等量測單位，可以對到來源裡沒有單位的數字（「Week 1」和「1 週」）。
   - 「數量 1 不必出現在來源」只在來源對同一個單位沒有其他數量時才成立。所以「每週澆水一次」對「每週澆水三次」是 INSUFFICIENT，「one meeting」對「three meetings」也是。
3. **字數上限**：每個讀取器只讀前 200,000 字（以前是 20,000 字，驗證員的測試用超過 20,000 字的段落）。引用上限之後數字的項目會變成 INSUFFICIENT。SPEC 寫了這一行。
4. **文件**：SPEC 和兩份手冊的能力表用白話寫最後的規則：合併時數量讀得很寬，數量不同就絕不合併；引文檢查寧可判「證據不足」。

改寫探測重新量測：

- 驗證員的 16 句改寫（`v3/probe_numbers.py`）：**1/16** 被誤判成 INSUFFICIENT。失敗的是「Brew at a ratio of one to eight.」對「Brew at a 1:8 ratio.」：主張裡的 eight 是沒有單位的 8，來源只有比例 1:8。新規則是沒有單位的數字絕不對到其他單位（包括比例），所以判 INSUFFICIENT。這是為了不誤判 SUPPORTED 付出的代價。
- 驗證員的 6 句引文檢查（`probe_cite.py`）：**0/6**。所有對解析器的壓力輸入都沒有丟例外。
- 速度：英文數字詞改成一次走完單字、不回溯的寫法；26 萬字的中文數字串 0.03 秒，40 萬字的英文數字詞 0.1 秒以內。

## 第五輪：第三次獨立驗證 FAIL 後的修正

第三位驗證員對 `7b118bb` 判 FAIL。驗證員的測試在 scratch 的 `v3/test_v3.py`，沒有改；同樣的檢查寫進 `tests/knowledge/test_understand_round5.py`。`adv/` 和 `v2/` 的測試也仍然通過。全部用 mock。

阻擋項：

1. **概念合併不是遞移的**：「The house starter.」、「Fed every 12 hours.」、「Fed every 24 hours.」以前會併成一個概念。現在新成員要和整個群組比：群組裡每個成員的定義（包括已併入的）的每個單位，數字都要一樣，才能加入。彙整的 `same` 也一樣：衝突的成員跳過，留成自己的概念。被併入的概念，名稱、定義和引文都留在 `merged` 裡。

應修項（解析器改得更簡單）：

2. **中文數字只在後面直接接單位時才算**：所有單位寫在同一個地方（`UNITS`、`COUNTED`）。一般、一些、一定、一直、一致、一起、之一、十分重要、千萬不要、三明治、週二需要都沒有數量。英文的 one 只在後面接單位時才算，所以 one of、no one 沒有數量。拿掉了「任何一個中文字都當計量詞」的規則。
3. **全形冒號不是比例**：比例要兩邊都是數字，中間是半形冒號或「比」。週二：4 × 400 m、步驟一：2 杯都沒有比例。
4. **巢狀太深的回答**：解析前先數層數，超過 32 層就當壞回答；也接住 RecursionError。
5. **正負號、日期與其他寫法**：−5 °C 和 5 °C 不同；2024-10-29 和 2024年10月29日是同一個日期；一個半小時是 1.5 小時；三成是 30%。

其他：

6. **consent 的窗格數與呼叫數**：consent 帶了 `windows` 或 `calls` 時，要和新的預覽一樣，否則回 409 `consent_mismatch`，並說明 `windows_changed` 或 `calls_changed`。
7. **定義裡沒有單位的數字**：合併概念時也算（單位是空字串），所以「batch size 12」和「batch size 24」不會合併。

驗證員的 16 句改寫（`v3/probe_numbers.py`）：正確改寫被判成 INSUFFICIENT 的比例是 **0/16**。驗證員的 6 句引文檢查（`probe_cite.py`）：**0/6**。用最後一次量測的 327 個主張檢查，由中文或英文數字字讀出、但不是真正單位的數量：**0 個**。解析器在 26 萬字的中文數字串上 0.003 秒，輸入超過 20,000 字會被截斷。

## 第四輪：第二次獨立驗證 FAIL 後的修正

第二位驗證員確認第三輪的 7 項修正都成立，但對 `dc8e2a0` 判 FAIL。驗證員的測試在 scratch 的 `v2/`，沒有改；同樣的檢查寫進 `tests/knowledge/test_understand_round4.py`。全部用 mock。

阻擋項：

1. **概念上的 because 會丟例外**：彙整回答把概念 id 當成 `because` 的主張時，形狀檢查會通過，套用時丟 KeyError。這個回答被存成可重用，所以每次重跑都會壞。現在 `because` 的目標和每個理由都必須是主張，其他的忽略。套用步驟遇到形狀正確、但指錯對象的回答，不會丟例外。

應修項：

2. **沒有 concepts 也沒有 claims 的回答**：例如 `{"result": {...}}`、`{"answer": "sorry"}`。現在算壞回答：那一格算失敗、結果是 partial，重跑會再問。明確的 `{"concepts": [], "claims": []}` 仍然有效。
3. **不是用阿拉伯數字寫的數字**：新增 `sai/runtime/understand_numbers.py`，只有這個模組使用。它讀出 (單位, 數值)，支援：
   - 中文數字（十二、二十四、一百零五、兩、半）；
   - 英文數字（twelve、twenty-four）；
   - 單位別名（h、hr、hour、hours、小時是同一個單位；min、minute、分鐘；day、天、日）；
   - 連字號（12-hour）、比例（1:2 和 1:5 不同）、範圍（12–18）、百分比（30%、百分之三十）；
   - 1,000 和 1.000 不同。

   數字連同單位整個比對，不再比對數字字串的一部分，所以「every 2 hours」不會因為「12 hours at 1:2:2」而通過。引文檢查、概念合併、主張合併、`_numbers_agree` 和配對都用這個解析器。共用的 `grounding.figures` 沒有改。

其他：

4. **失敗的一次不會蓋掉好的結果**：GET 回傳最新一個至少有一格成功的結果；之後若有全部失敗的一次，用 `newer_failed {at, error}` 說明。失敗那一筆仍然保留在紀錄裡。
5. **合併保留被併入主張的理由與標記**：`because`、`conditions`、`flags` 取聯集；modality 不同時兩個都留在 `modalities`；兩個歧義說明都留下（用 | 連接）。
6. **沒有指定模型時的關閉推理**：先找出 router 會用的模型（provider 設定的模型）再判斷；結果記 `used_model`。找不到時，Qwen 一律送 `enable_thinking: false`。
7. **讀 JSON**：改用 `json.JSONDecoder().raw_decode`，從第一個 `{` 開始讀一個物件。
8. **文件**：SPEC 的重跑階段加上 `pairs`；兩份手冊的能力表寫明壞回答會再問，以及還不能取消、還沒有預算上限（等 LIB-IDEAL-007）。
9. **force 之後的一般重跑**：行為不變，SPEC 加一句說明：一般重跑沿用每個階段最新的好回答；force 拿到的壞回答不會被沿用，所以會用回較舊的好回答。

## 第三輪：獨立驗證 FAIL 後的修正

獨立驗證員對 `5b154b1` 判 FAIL。驗證員的測試在 scratch（`adv/test_adv_understand.py`），沒有改；同樣的檢查寫進 `tests/knowledge/test_understand_round3.py`。全部用 mock，沒有呼叫真模型。

阻擋項：

1. **概念合併藏起不同的數字**：以前同名概念先合併，有數字的定義後來才變成主張，所以「每 12 小時餵一次」和「每 24 小時」只剩 12 小時。現在：
   - 有數字的定義先變成主張，之後才合併概念；
   - 同名概念只在每個單位的數字都一樣時才合併；彙整的 `same` 合併概念也用同一個規則；
   - 12 小時與 24 小時兩個主張都會送到配對步驟。
2. **被截斷的回答不會再問**：以前回答在解析前就存成可重用。現在每個回答都要先通過形狀檢查（JSON，而且每個欄位的型別正確），才會被重用；不通過的回答仍存下，但標 `bad: true`，那一次呼叫記成 `bad_answer`，重跑會再問。彙整和配對的回答也一樣。

應修項：

3. **型別錯的回答會丟例外**：每個欄位都檢查型別（`concepts`、`claims`、`conditions`、`because`、`same`、`contradictions`、`pairs`）。逐格回答型別錯，那一格算失敗；彙整或配對的回答型別錯，什麼都不改。`extract()` 不會因為模型回答而丟例外。
4. **彙整保留模型文字**：`contradictions[].about` 拿掉了，只留 `{ids, via}`，和配對步驟一樣。
5. **預覽的呼叫數**：改成一次執行最多會送的數量：窗格數加彙整加配對。
6. **`extra_body` 可以加任意欄位**：改成白名單，目前只有 `enable_thinking`；`stream`、`tools`、`n`、`max_tokens` 等其他欄位一律丟掉。
7. **同一份來源送兩次 POST 會跑兩次、付兩次錢**：同一個 process 裡，同一份來源同時只跑一次；第二個請求回 409 `already_running`，什麼都不送。這只擋同一個 process，另一個 runtime 開在同一個根目錄時擋不到。

第 8 點（引文在另一段找到時改指那一段；沒有引文是 INFERRED）原本就寫在文件裡，依指示不改。

## 改了哪些檔案

- `sai/runtime/understand.py`（新）：窗格、三個 prompt、本地檢查、彙整套用、跨窗格配對、關閉推理、存檔、預覽、consent。
- `sai/models/base.py`、`sai/models/providers/openai_compatible.py`：`ModelRequest.metadata.extra_body` 會加進送出的 payload，但不會蓋掉 model、messages 等核心欄位。
- `sai/runtime/server.py`：`/v1/library/sources/{id}/understand` 的 GET 和 POST。
- `scripts/eval_long_documents.py`（新）：覆蓋率量測。
- `tests/fixtures/long_documents/gold.yaml`、`L001_halvard_cold_brew_trial.md`（新）：金標和本票自己的長文件。
- `tests/knowledge/test_long_document_understanding.py`、`tests/knowledge/test_eval_long_documents.py`（新）：13 個測試，全部用 mock。
- `docs/reports/lib-ideal-003-measurement-2026-10-29.json`（新）：最後一次量測的完整輸出。
- 文件：SPEC 新增 `long_document_understanding` 段（版本號沒有升）、CURRENT_STATE 的 `knowledge-intake-pipeline` note、zh-TW 與 en 手冊的能力表、LOG。

## 基準集

LIB-IDEAL-001 的分支 `claude/lib-ideal-001-2b944d` 還沒有在 `origin/main`。依指示沒有合併，只用 `git show` 讀它的 `corpus.yaml` 和 `scripts/library_benchmark.py` 到 scratch。

- 量測腳本用 001 的 `render()` 產生 D081 到 D084 四份長文件的原始檔（txt、md、PDF、HTML），再照一般匯入流程切段。D083 是 PDF，所以會測到頁碼。
- 本票自己寫了 L001（英文，8,518 字元，5 章）。它有保留的主張、有條件的主張、一句有歧義的話、第 1 章與第 4 章互相矛盾的時間，和第 5 章引用第 1、2 章理由的結論。
- 金標在 `tests/fixtures/long_documents/gold.yaml`，標 `authored_by: generator`，等 Owner 抽查。
- 001 合併後，`--benchmark` 和 `--corpus` 的預設路徑就是 001 的檔案，不用再指定。001 的 harness 可以直接呼叫 `run()` 和 `score()`。

## 覆蓋率（第一輪程式，Qwen `qwen-max`）

**這些數字是在 001 基準之前量的，要用 001 的測試集重新量測。** Owner 2026-10-29 決定：003 的真模型品質量測，等 LIB-IDEAL-001 的基準報告（測試集、人工評分規則、每一題的基準錯誤）完成後再做。所以第二輪的跨窗格配對和關閉推理，沒有用真模型量測。

在隔離環境量測：SAI_ROOT 是新的暫存資料夾（只有 config 複本和空的 data），`SAI_REQUIRE_ISOLATED_ROOT=1`，所有 `*_API_KEY` 先移除，只放入 `GROQ_API_KEY` 和 `DASHSCOPE_API_KEY`。沒有開 server，也沒有用 port。暫存 config 的 Groq 與 Qwen 逾時改成 180 秒（只改暫存複本）。

| 文件 | 窗格 | 主張覆蓋 | 遺漏 | 概念 | 引文通過 | 頁碼 |
| --- | --- | --- | --- | --- | --- | --- |
| D081 港口記事（中文 txt） | 4 | 4/8 | fire、breakwater_done、unmanned、centenary | 3/4 | 68/68 | 無（非 PDF） |
| D082 烘焙手冊（md） | 6 | 10/10 | 無 | 3/3 | 93/106 | 無 |
| D083 理財指南（PDF） | 5 | 9/9 | 無 | 2/2 | 69/69 | 69/69 |
| D084 跑步計畫（中英 HTML） | 3 | 8/8 | 無 | 3/3 | 56/56 | 無 |
| L001 冷萃試驗（md） | 4 | 6/8 | steep_18（只在概念定義裡）、keeps | 2/2 | 62/62 | 無 |
| **合計** | 22 | **37/43（86%）** | 6 | **13/14** | **348/361（96%）** | 69/69 |

不確定與跨章節：

| 項目 | 結果 |
| --- | --- |
| 保留與條件標記（金標 5 個） | 4/5。漏掉 L001 Mara 那句的歧義 |
| 文件內矛盾（L001 的 18 小時與 12 小時） | 0/1。這次 18 小時只出現在概念定義，沒有變成可比對的主張 |
| 跨章節理由（金標 3 條） | 0/3。前一版程式的一次量測有 1/3 |

成本與時間（最後一次）：27 次呼叫，輸入 54,422 tokens，輸出 37,949 tokens，模型時間合計 664 秒（平均每次約 25 秒），每份文件 1.5 到 3 分鐘。Sai 沒有 qwen-max 的價目表；以 USD 1.6／6.4 每百萬 tokens（輸入／輸出）估算，約 USD 0.33。這個單價是我記得的國際區牌價，沒有查證。本票全部量測（含失敗與調整中的回合）大約用了 qwen-max 5 次完整量測，估計 USD 2 以下。

同一模型重跑，數字會變：qwen-max 在不同版本的程式上跑了 4 次，主張覆蓋是 38、31、29、37（共 43）。D081 有一次是 8/8，最後一次是 4/8。所以單次數字只是參考。

## 其他模型的結果

- **Groq `openai/gpt-oss-120b`**：這個組織 on_demand 等級的每日 token 額度已用完，一次都沒有回答。
- **Groq `openai/gpt-oss-20b`**：只完成 L001（舊版程式，窗格 3,500 字元）：主張 8/8、標記 2/3，但每分鐘 token 上限讓彙整一直失敗，結果是 partial。之後全部文件的量測一直被限流，停掉了。tokens：輸入 7,360，輸出 18,372（推理 token 佔很多，有 2 次被截斷），以 001 的牌價約 USD 0.006。
- **Groq `qwen/qwen3.8-27b`**：`max_tokens` 超過它每分鐘輸出上限（Request too large），只回答過 1 格。
- **Qwen `qwen-plus`、`qwen-plus-latest`**：額度用完（QUOTA_EXHAUSTED），依 Owner 指示換下一個模型。
- **Qwen `qwen3.5-plus-2026-02-15`、`qwen3.8-max`**：是推理模型。一格要 140 秒以上（推理 6,000 tokens 以上），超過產品設定的 60 秒逾時；暫存 config 改成 180 秒後，`qwen3.8-max` 仍然逾時。
- **Qwen `qwen-turbo`**：限流。`qwen-flash`：單格 21 秒可用，沒有做完整量測。

## 量測時發現並修正的問題

1. 模型把數字不同的兩個主張併成一個，矛盾因此消失。現在數字不同就不合併。
2. 合併後被併入的文字消失。現在保留在 `merged`。
3. 數字規則太嚴：模型的引文常常不含那一行的年份。現在數字在引文或該段即可。引文通過率從 37%（133/364）升到 96%。
4. 模型把整章的事實只放進概念定義。現在有數字的定義也算主張，prompt 也說明概念和主張的差別。
5. 一格 6,000 字元時，Qwen 會逾時，Groq 會超過每分鐘上限。改成 3,500 字元、每次最多 4,000 tokens。

## 測試

全部用 mock。

- 新測試：`tests/knowledge/test_long_document_understanding.py`（11 個）、`tests/knowledge/test_eval_long_documents.py`（2 個）：`13 passed`。內容包括：
  - 每個 segment 只在一個窗格裡、順序不變；
  - 引文、頁碼、章節；
  - 矛盾兩邊都保留，而且數字不同的 `same` 不合併；
  - 保留與條件標記；
  - 跨章節理由；
  - 重跑只送失敗的窗格、沒變就不送、`force` 全送（含彙整與配對）；
  - 假引文是 INSUFFICIENT，注入文字不能讓它通過；
  - 只寫 `understand.jsonl`；
  - PDF 頁碼；
  - consent、409、404 和 HTTP 路由；
  - 第二輪：固定文件上，mock 對一組矛盾配對回答 contradicts、對一組跨章節配對回答 because。兩者都進到結果（`contradicted_by`、`because`、`cross_chapter`），引文仍是原來的段落；回答裡的文字沒有進到結果，不認得的配對 id 被忽略，所有主張文字都是原文；
  - 第二輪：配對只跨窗格、沒有共同主題不配、同單位不同數字排第一；
  - 第二輪：推理系列送出 `enable_thinking: false`，`qwen-max` 和 Groq 不送；`extra_body` 不會蓋掉 `model`。
- `python -m pytest -q`（第二輪最後的程式）：`3428 passed, 1 skipped in 968.06s (0:16:08)`。
- 第三輪：`tests/knowledge/test_understand_round3.py` 18 個測試，加上前兩輪的 13 個：`31 passed`。驗證員的 `adv/test_adv_understand.py` 在第三輪的程式上：`9 passed`。
- `python -m pytest -q`（第三輪最後的程式）：`3446 passed, 1 skipped in 924.11s (0:15:24)`。
- 第三輪的 UI 檢查（同一個 wrapper config，cacheDir 在 scratch）：vitest `Test Files  39 passed (39)`、`Tests  229 passed (229)`；`tsc` app 與 node 都是 exit 0；`vite build` `✓ built in 816ms`。
- 第四輪：`tests/knowledge/test_understand_round4.py` 47 個測試；本票全部測試 `78 passed`。驗證員 `v2/` 的 3 個檔案在第四輪的程式上：`21 passed`。
- `python -m pytest -q`（第四輪最後的程式）：`3493 passed, 1 skipped in 1104.76s (0:18:24)`。
- 第四輪的 UI 檢查（wrapper config 另外排除 `e2e/**`，cacheDir 在 scratch）：vitest `Test Files  39 passed (39)`、`Tests  229 passed (229)`；`tsc` app 與 node 都是 exit 0；`vite build` `✓ built in 11.28s`。
- 第五輪：`tests/knowledge/test_understand_round5.py` 55 個測試；本票全部 repo 測試，加上驗證員 `adv/`、`v2/`、`v3/` 的測試：`113 passed`（第五輪新測試加入前）與 `55 passed`（第五輪新測試）。
- `python -m pytest -q`（第五輪最後的程式）：`3548 passed, 1 skipped in 1010.05s (0:16:50)`。
- 第五輪的 UI 檢查（同一個 wrapper config，排除 `e2e/**`）：vitest `Test Files  39 passed (39)`、`Tests  229 passed (229)`；`tsc` app 與 node 都是 exit 0；`vite build` `✓ built in 9.86s`。
- 第六輪：`tests/knowledge/test_understand_round6.py` 新增；本票全部 repo 測試加上驗證員 `adv/`、`v2/`、`v3/`、`v4/` 的測試：`265 passed`。
- `python -m pytest -q`（第六輪最後的程式）：`3612 passed, 1 skipped in 1096.27s (0:18:16)`。
- rebase 到 `origin/main` 的 `289c383`（只改了文件與 UI 文件頁）之後重跑：`1 failed, 3611 passed, 1 skipped in 1125.76s (0:18:45)`。失敗的是 `tests/test_living_004b1_security.py::test_late_model_result_changes_nothing[answer]`，一個等 5 秒的計時測試，和本票無關；單獨重跑 3 次都是 `3 passed`。rebase 後 vitest `229 passed`、`tsc` app 與 node exit 0、`vite build` `✓ built in 1.02s`、`validate_docs: PASS`。
- 第七輪：`tests/knowledge/test_understand_round7.py` 69 個測試；本票全部 repo 測試 `247 passed`（第七輪新測試 69 個加上更新後的舊測試 178 個）。驗證員測試：`v5/` 全部通過；`adv/`、`v2/`、`v3/`、`v4/` 只有 `v4/test_v4.py::test_four_member_mixed_unit_group` 失敗（原因見第七輪一節）。
- `python -m pytest -q`（第七輪最後的程式）：`3662 passed, 1 skipped in 1310.20s (0:21:50)`。
- 第七輪的 UI 檢查：vitest `Test Files  39 passed (39)`、`Tests  229 passed (229)`；`tsc` app 與 node（`--noEmit --incremental false`）都是 exit 0；`vite build` `✓ built in 960ms`。
- 第八輪：`tests/knowledge/test_understand_round8.py` 86 個測試；本票 repo 測試加上驗證員 `adv/`、`v2/` 到 `v6/` 的測試：`378 passed`，只有 `v3::test_a_full_width_colon_turns_a_count_into_a_ratio` 和 `v4::test_four_member_mixed_unit_group` 兩個依新規則失敗（原因見第八輪一節）。
- `python -m pytest -q`（第八輪最後的程式）：`3633 passed, 1 skipped in 1707.90s (0:28:27)`。
- 第八輪的 UI 檢查：vitest `Test Files  39 passed (39)`、`Tests  229 passed (229)`；`tsc` app 與 node（`--noEmit --incremental false`）都是 exit 0；`vite build` `✓ built in 13.20s`。
- 第九輪：`tests/knowledge/test_understand_round9.py` 新增；本票 repo 測試加上驗證員 `adv/`、`v2/` 到 `v6/` 的測試：`398 passed`，只有 `v3` 全形冒號和 `v4` 五成員群組兩個依規則失敗；`v7/test_v7.py`：`19 passed`。
- `python -m pytest -q`（第九輪最後的程式）：`3653 passed, 1 skipped in 1418.43s (0:23:38)`。
- 第九輪的 UI 檢查：vitest `Test Files  39 passed (39)`、`Tests  229 passed (229)`；`tsc` app 與 node（`--noEmit --incremental false`）都是 exit 0；`vite build` `✓ built in 2.34s`。
- 第十輪：`tests/knowledge/test_understand_round10.py`（含 300 個以上的 Unicode 數值字元樣本）；本票 repo 測試加上驗證員 `adv/`、`v2/` 到 `v6/` 的測試：`706 passed`，只有 `v3` 全形冒號和 `v4` 五成員群組兩個依規則失敗；`v7/` 與 `v8/`：`42 passed`。
- `python -m pytest -q`（第十輪最後的程式）：`3961 passed, 1 skipped in 1045.65s (0:17:25)`。
- rebase 到 `origin/main` 的 `0b039ea` 之後（`LOG.jsonl` 的衝突依時間順序保留兩邊）：`python -m pytest -q` `3963 passed, 1 skipped in 1069.36s (0:17:49)`；vitest `Test Files  41 passed (41)`、`Tests  242 passed (242)`；`tsc` app 與 node exit 0；`vite build` `✓ built in 1.34s`；驗證員 `adv/`、`v2/`–`v6/` `160 passed`、2 個依規則失敗，`v7/` 與 `v8/` `42 passed`。
- 第十一輪，rebase 到 `origin/main` 的 `0fdcbc5`（包含 `c1ef385`；`LOG.jsonl` 依時間順序保留兩邊）之後：
  - `python -m pytest -q`：`3986 passed, 1 skipped in 1325.11s (0:22:05)`；
  - 驗證員 `v7/`、`v8/`、`v9/`：`54 passed`；
  - 驗證員 `adv/`、`v2/`–`v6/`：`160 passed`，2 個依規則失敗；
  - vitest：`Test Files  41 passed (41)`、`Tests  242 passed (242)`；`tsc` app 與 node（`--noEmit --incremental false`）都是 exit 0；`vite build`：`✓ built in 3.34s`；`validate_docs: PASS`。
- 第十三輪：`tests/knowledge/test_understand_round13.py` 新增；本票 repo 測試 `605 passed`。驗證員 `v11/test_v11.py`：兩個阻擋項（3 個羅馬數字參數、`test_roman_numerals_never_merge`、`test_concept_name_number_is_checked`）通過，`7 passed`；4 個依驗證員標成後續處理的隱藏字元測試仍失敗。rebase 到 `origin/main` 的 `083ee2f`（`LOG.jsonl` 依時間順序保留兩邊，CURRENT_STATE 的註記是 main 的文字再加本票的句子）之後：
  - `python -m pytest -q`：`4084 passed, 1 skipped in 1368.98s (0:22:48)`；
  - 驗證員 `v9/`、`v10/`：`29 passed`；`adv/`、`v2/`–`v8/`：`202 passed`，2 個依規則失敗；
  - vitest：`Test Files  41 passed (41)`、`Tests  242 passed (242)`；`tsc` app 與 node（`--noEmit --incremental false`）都是 exit 0；`vite build`：`✓ built in 1.35s`；`validate_docs: PASS`。
- 第十二輪：`tests/knowledge/test_understand_round12.py` 28 個測試；本票 repo 測試 `594 passed`（第十一輪的兩個舊測試依新規則更新：x₂ 是 `_2`，tense 改成清單裡的 tenant）。rebase 到 `origin/main` 的 `58a3e07`（包含 `caa232d`；`LOG.jsonl` 依時間順序保留兩邊，CURRENT_STATE 的註記是 main 的文字再加本票的句子）之後：
  - `python -m pytest -q`：`4047 passed, 1 skipped in 1104.67s (0:18:24)`；
  - 驗證員 `v9/test_v9.py`、`v10/test_v10.py`：`29 passed`；
  - 驗證員 `adv/`、`v2/`–`v8/`：`202 passed`，2 個依規則失敗；
  - vitest：`Test Files  41 passed (41)`、`Tests  242 passed (242)`；`tsc` app 與 node（`--noEmit --incremental false`）都是 exit 0；`vite build`：`✓ built in 2.25s`；`validate_docs: PASS`。
- 第十輪的 UI 檢查：vitest `Test Files  39 passed (39)`、`Tests  229 passed (229)`；`tsc` app 與 node（`--noEmit --incremental false`）都是 exit 0；`vite build` `✓ built in 1.11s`。
- 第六輪的 UI 檢查：vitest `Test Files  39 passed (39)`、`Tests  229 passed (229)`；`tsc -p tsconfig.app.json --noEmit --incremental false` 和 `tsc -p tsconfig.node.json --noEmit --incremental false` 都是 exit 0；`vite build` `✓ built in 1.17s`。
- `ui/node_modules` 是協調者加的 junction，沒有刪、沒有改名，也沒有安裝東西進去。vite 和 vitest 透過 scratch 裡的 wrapper config 跑，cacheDir 和 outDir 都在 scratch：
  - `npx vitest run --dir src`：`Test Files  39 passed (39)`、`Tests  229 passed (229)`
  - `tsc -p tsconfig.app.json --noEmit` 和 `tsc -p tsconfig.node.json --noEmit`（buildinfo 放在 scratch）：都是 exit 0
  - `vite build`：`✓ built in 901ms`
- `python scripts/validate_docs.py`：`validate_docs: PASS`。
- Docs/Roadmap impact check：SPEC、CURRENT_STATE、兩份手冊能力表和 LOG 已更新。`ROADMAP.yaml` 是受保護路徑，沒有改；LIB-IDEAL 系列的進度由首席架構師更新。

## 金鑰怎麼進到隔離環境

provider 從 process 環境或 `SAI_ROOT/.env.local` 讀金鑰（`sai/models/secrets.py`）。金鑰不在 `data/`。`--sandbox` 會清掉所有金鑰並封鎖網路（ADR-069），所以不能用 sandbox 量真模型；這和 001 的 harness 相同。量測腳本用 `--env-file` 讀 Owner 主 checkout 的 `.env.local`（只讀，不改），只取兩個金鑰放進子程序的環境。金鑰沒有寫進任何檔案或 log；輸出已檢查沒有金鑰字樣。

## 沒做什麼

- 沒有畫面。結果只能從 API 取得。
- 不是 Library Job：不能中途取消，也沒有預算上限。這兩項等 LIB-IDEAL-007。
- 第二輪的跨窗格配對和關閉推理，沒有用真模型量測（等 001 基準）。
- 沒有「把某一項提為候選」的按鈕。Owner 要確認，得透過既有的知識治理流程。
- 沒有跨文件彙整，也沒有 OCR。
- sandbox 的 demo provider 沒有這個 prompt 的回答。
- 沒有呼叫 001 的 HTTP harness；量測在同一個 process 裡呼叫 `extract()`。
- 沒有改產品的 provider 逾時。

## 要人決定什麼

協調者第二輪已決定：推理模型關閉推理、不改 60 秒逾時；多次呼叫的 Library Job 交給 LIB-IDEAL-007；加上跨窗格配對；真模型量測等 001 基準。

1. 等 001 基準完成後，用 001 的測試集和評分規則重新量測。協調者給的目標（qwen-max 或下一個可用的非推理模型，3 次的中位數）：文件內矛盾至少 1/1、跨章節理由至少 2/3、主張覆蓋至少 80%、引文通過至少 95%。
2. SPEC 版本號照 `spec_change_policy` 維持不變，`long_document_understanding` 段待首席架構師審核。
