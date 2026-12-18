# LIB-IDEAL-004 主張與引文的語意檢查（2026-10-31）

## 一、做了什麼

- 每個長文件主張有兩個標記。引文標記 `label`（也寫成 `quote_label`）沿用 LIB-IDEAL-003，規則不變。語意標記 `support_label` 是 ENTAILED、CONTRADICTED、NEUTRAL 或 UNCHECKED。兩個標記都不代表「這是真的」（ADR-088，2026-10-31 accepted）。
- `sai/runtime/support.py` 先在本機檢查，不呼叫模型：否定、方向、單位、條件、保留語氣、數字（含數字錯接）。每項檢查只會把標記往下調。
- 沒有同意就不呼叫模型，標記停在 UNCHECKED。同意 `support_check: true` 後，在同意的服務與它的模型鏈上呼叫一次（ADR-087）。模型只能回答主張編號與標記，其他文字不讀、不存。
- `support.set_by` 記下是哪一項檢查（或 model）定了標記；`support.checks` 列出每一項的結果。
- 本機檢查有改版時（`SUPPORT_VERSION`），讀取舊結果會在記憶體裡重跑本機檢查，不改寫存檔，也不重送任何模型呼叫。

## 二、真模型量測（2026-10-31）

### 怎麼跑

- 授權：Owner 2026-10-29 授權 LIB-IDEAL 系列使用 Groq 與 Qwen，不設上限。本次只用 Qwen 的免費額度。
- 指令：`python scripts/eval_support.py --live --spawn --env-file <.env.local>`。程式只在子行程裡跑。子行程用新的暫存 `SAI_ROOT`（複製 `config/`，`data/` 是空的），設 `SAI_REQUIRE_ISOLATED_ROOT=1`。所有 `*_API_KEY` 先移除，再只放入 `DASHSCOPE_API_KEY`。不開 server，不用任何 port。
- 呼叫路徑跟產品一樣：`ModelRouter`，`support.model_check`，鎖定 qwen 服務，走 qwen 的模型鏈（ADR-087）。Qwen 思考模式關閉，跟 understand 一樣。
- 樣本：同一份 102 組人工標記樣本（`tests/fixtures/support_pairs/pairs.yaml`）。
- 批次：照 `support.py` 的送法，一次呼叫送多個主張。每次 51 組，共 2 次呼叫（上限是 `MAX_MODEL_CLAIMS` 60）。102 組全部送出，這樣模型有自己完整的矩陣。
- 合併結果照產品的規則算：本機確定失敗的主張，產品不會送給模型，所以不採用它的模型標記，其餘用 `support.combine`。本機檢查只會往下調。
- 溫度 0，只跑一次。沒有量同一組重跑的穩定度。

### 模型、呼叫次數、token、費用

| 項目 | 數值 |
|---|---|
| 回答的模型 | `qwen3.7-max-2026-06-08`（2 次都是） |
| 被拒的模型 | `qwen3.8-max`、`qwen3.7-max-preview`：免費額度用完（QUOTA_EXHAUSTED），模型鏈自動換下一個 |
| 呼叫 | 2 次有回答，另有 4 次在回答前就被拒（每批 2 次） |
| 輸入 token | 5,224（2,575＋2,649） |
| 輸出 token | 1,628（833＋795） |
| 費用 | 免費額度，實付 0。若照 `qwen3.8-max` 的牌價（每百萬 token 輸入 USD 2、輸出 USD 6）估算，約 USD 0.02 |
| 標記 | 102／102 都有標記，沒有無法解析的回答 |

### 模型本身的矩陣（102 組全部）

| 金標 \ 模型 | ENTAILED | CONTRADICTED | NEUTRAL |
|---|---|---|---|
| ENTAILED（67） | 64 | 2 | 1 |
| CONTRADICTED（21） | 0 | 19 | 2 |
| NEUTRAL（14） | 1 | 4 | 9 |

- 判錯 10／102，錯誤率 9.8%。
- 模型把金標 CONTRADICTED 說成 ENTAILED：0 組。
- 模型把金標 NEUTRAL 說成 ENTAILED：1 組（P56，主張拿掉了「大約」）。

### 合併結果（最後的 `support_label`）

| 金標 \ 最後 | ENTAILED | CONTRADICTED | NEUTRAL | UNCHECKED |
|---|---|---|---|---|
| ENTAILED（67） | 58 | 2 | 7 | 0 |
| CONTRADICTED（21） | 0 | 20 | 1 | 0 |
| NEUTRAL（14） | 0 | 0 | 14 | 0 |

- 判錯 10／102，錯誤率 9.8%。只有本機檢查時是 15／102（14.7%）。
- **安全數字：金標 CONTRADICTED 或 NEUTRAL 最後變成 ENTAILED 的，0 組。**
- 金標 ENTAILED 最後變成 CONTRADICTED：2 組（P66、P67），都是模型定的。

### 判錯清單（合併結果）

| 編號 | 類型 | 金標 | 本機 | 模型 | 最後 | 誰定的 |
|---|---|---|---|---|---|---|
| P19 | translation | ENTAILED | NEUTRAL（確定） | ENTAILED | NEUTRAL | 數字：「一次」的「一」引文沒有 |
| P38 | direction | CONTRADICTED | UNCHECKED | NEUTRAL | NEUTRAL | 模型：沒把「只剩」讀成下降 |
| P66 | correction | ENTAILED | UNCHECKED | CONTRADICTED | CONTRADICTED | 模型：「每 24 小時，不是每 12 小時」的 X 主張 |
| P67 | correction | ENTAILED | UNCHECKED | CONTRADICTED | CONTRADICTED | 模型：「50 公分，而不是 60 公分」的 X 主張 |
| P75 | paraphrase | ENTAILED | NEUTRAL（確定） | ENTAILED | NEUTRAL | 單位：each day 不在分母詞表 |
| P77 | paraphrase | ENTAILED | NEUTRAL（確定） | ENTAILED | NEUTRAL | 數字：Once 被讀成數字 |
| P78 | paraphrase | ENTAILED | NEUTRAL（確定） | ENTAILED | NEUTRAL | 保留語氣：most 不在詞表 |
| P80 | paraphrase | ENTAILED | NEUTRAL（確定） | ENTAILED | NEUTRAL | 單位：「一天」不在分母詞表 |
| P85 | paraphrase | ENTAILED | UNCHECKED | NEUTRAL | NEUTRAL | 模型：把「或在…時提前」讀成條件（規則 R4 的邊界） |
| P86 | paraphrase | ENTAILED | NEUTRAL（確定） | ENTAILED | NEUTRAL | 數字：「a fifth」對「20%」 |

### 模型與本機檢查的差別

- 本機抓不到的 4 組矛盾（P35、P38、P42、P43）：模型抓到 3 組。P35（melt／stay intact）、P42（harder／softer）、P43（主詞對調）都是 CONTRADICTED。P38（「只剩 38%」對「上升到 38%」）模型說 NEUTRAL。它沒有變成 ENTAILED，但仍是判錯。
- 本機不確定的 NEUTRAL：P76、P84 送給模型，模型說 ENTAILED，最後是 ENTAILED，判對。P77 的否定也是不確定，但數字檢查確定失敗（Once 被讀成數字），所以不會送給模型，停在 NEUTRAL。
- 本機漏掉的 NEUTRAL（P50 轉述、P51 多加的事、P57 一家公司說成整個產業）：模型都說 NEUTRAL，判對。
- 本機擋下模型的錯，共 6 組：P37 模型說 NEUTRAL，方向檢查定為 CONTRADICTED。P47、P48、P49（分母不同）與 P54（條件換掉）模型說 CONTRADICTED，本機定為 NEUTRAL。P56 模型說 ENTAILED，保留語氣檢查定為 NEUTRAL。
- 本機擋掉模型的對，共 6 組：P19、P75、P77、P78、P80、P86。模型說 ENTAILED，本機確定是 NEUTRAL，所以沒有送出。這是安全方向的錯：顯示 NEUTRAL，不是 ENTAILED。
- 模型的新錯：P66、P67。中文「X，不是 Y」的 X 主張被說成 CONTRADICTED。本機在這兩組是 UNCHECKED（判對），但本機只能往下調，所以模型的 CONTRADICTED 成立。12 組 correction 中錯 2 組，英文的都對。
- 模型把分母不同（per kg／per day）說成 CONTRADICTED，規則 R3 是 NEUTRAL。這 4 組在產品裡都不會送給模型，所以不影響最後結果。

### 結論

- 模型加上本機檢查，錯誤率從 14.7% 降到 9.8%。
- 沒有任何金標矛盾或中性的主張最後變成 ENTAILED。模型唯一的假 ENTAILED（P56）被本機的保留語氣檢查擋下。
- 剩下的錯多半在安全方向（NEUTRAL）。真正要處理的是 P66、P67：模型把正確的 X 主張說成矛盾。可以考慮在提示裡寫明「X，不是 Y」的讀法，或讓本機檢查在這種情況把模型的 CONTRADICTED 標成不確定。這要另外下單。
- 只有一個模型、一次執行。不同模型或重跑的差異沒有量。

## 三、第二輪修正（support/2，驗證者的阻擋項目）

驗證者發現：引文是「X，不是 Y」時，正確的 X 主張被判成 CONTRADICTED，而且不會再送給模型。原因是否定檢查讀了所有跟主張有共同字詞的子句。

- 線索檢查只讀跟主張最相符的子句（共同字詞最多的那一句）。主張可能跨兩句，所以共同字詞超過最高分一半的子句也一起看。
- 只說「不是什麼」的子句不算：「X, not Y」、「rather than Y」、「，不是 Y」、「而不是 Y」、「並非 Y，而是 X」、「不從 Y」。數字檢查也不讀這種子句，所以「18 小時」對「12 小時，不是 18 小時」仍是 CONTRADICTED。
- 不算否定的詞：不只、不僅、不錯、不斷、非常、非但、無論、無疑、毫無疑問、毋庸置疑、避免、以免、不能不、not only、no doubt、without a doubt、never mind、no matter、nothing but、cannot be anything but、雙重否定（not untrue）。 <!-- unslop: ignore (word list) -->
- 「without」、「無」、「非」多半是構詞（without notice、無人看守、非洲），只有它們不一致時，結果是「不確定」。
- 不確定的否定：最相符的幾句彼此不一致，或主張被否定的那一段對不到引文的任何子句。結果是 NEUTRAL，標 `uncertain`，主張仍會送給模型，模型回答後，以模型的標記為準。確定的失敗不會送給模型，因為模型無法把它往上調。
- 單位檢查只讀最相符的子句。條件檢查讀最相符的子句，加上它前面的條件子句（「If …，…」）。
- `combine` 只有在模型說 ENTAILED 時才會回 ENTAILED，否則丟出錯誤。測試逐一檢查全部 86 組。

### 「when／once／after」與「有／只有」（驗證者附註 4）

- 「once」只有接 it、the、you、they 這類主詞時才算條件（once it doubles），「once a month」不算。
- 「只有」只有後面同一句有「才」時才算條件（只有…才），「只有一個缺點」不算。
- 「when it comes to」、「if you ask me」、「如果你問我的話」不算條件。
- 沒有改的：「after」仍只是時間方向，不是條件；「有」不是條件。不確定的寫法留給模型。

### P25（驗證者附註 7）

P25 維持 ENTAILED。規則 R4：主張保留兩個選項之一時，對那個選項算蘊含。引文說了「每年一月」，「或在…時提前」只是多一個時機，主張沒有否認它。改成 NEUTRAL 就要改 R4，而 P22 與 P25 是為了測 R4 寫的。

## 三之一、第三輪修正（support/3，驗證者的阻擋項目）

驗證者發現：第二輪只把引文的「不是 Y」拿掉，主張自己的「不是 Y」仍算否定，Y 的數字也照樣讀。所以照抄引文的主張（「…12 hours, not 18 hours.」）被判成確定的矛盾，也不會送給模型。正確的否定改寫（「沒有用過濾水」對「用自來水，不是過濾水」）16 組中錯 15 組。語料 352 句對自己有 5 句被判矛盾。

- 主張和引文用同樣的方式分句。兩邊的對比部分（子句開頭的「not」「不是」「並非」，以及句中的「rather than Y」「instead of Y」「而不是 Y」）都不當成主張的否定、方向、單位、條件或數字。
- 主張的每個子句，各自對它最相符的引文子句。任何一個子句確定矛盾，整個主張就是矛盾。
- 主張子句含有只出現在引文對比部分的字或數字時，這個子句是在說 Y。它否定 Y，就跟引文一致。它肯定 Y 時，只有同時帶著引文本身的框架（兩個以上只在引文主要子句出現的實詞，例如「the trial steeps coffee … 18 hours」），才是確定的矛盾，否則是不確定，交給模型。
- 多子句的主張：子句碰不到引文被否定的部分，或同一個主張的另一個子句已經對到同一句、正負一致時，結果是不確定，不是確定的矛盾。紅曦七號與酸種酵種這兩個語料句子就屬於這種情況。
- 只有一個子句的主張，仍照第二輪的規則（P39「要付」對「免費」仍是矛盾）。
- 新增測試：語料每一句對自己都不會是 CONTRADICTED。

## 四、人工標記樣本

- 檔案：`tests/fixtures/support_pairs/pairs.yaml`，102 組，中文、英文與中英混合。來源是 LIB-IDEAL-001 語料、L001 長文件、LIB-IDEAL-003 驗證者交給本票的案例。
- 第二輪多了 26 組：12 組「X，不是 Y」更正（10 組 X 主張是 ENTAILED，2 組 Y 主張是 CONTRADICTED），14 組語料句子的改寫（ENTAILED，不是幾乎照抄）。更正句是依語料文件寫的，因為語料裡這種句子很少。
- 第三輪再多 16 組，金標都是 ENTAILED：7 組照抄引文的主張（含「X，不是 Y」），7 組正確的 Y 否定改寫，2 組多子句主張。
- 標記人：本票執行者。規則寫在檔案開頭（R1–R6）。標記在跑檢查之前就定好，沒有為了檢查而改。
- 指令：`python scripts/eval_support.py`（`--json` 輸出完整結果）。

本機檢查不會給 ENTAILED。所以「判對」的定義是：金標 ENTAILED 得到 UNCHECKED，金標 CONTRADICTED 得到 CONTRADICTED，金標 NEUTRAL 得到 NEUTRAL。

| 金標 \ 本機 | CONTRADICTED | NEUTRAL | UNCHECKED |
|---|---|---|---|
| ENTAILED（67） | 0 | 8 | 59 |
| CONTRADICTED（21） | 17 | 0 | 4 |
| NEUTRAL（14） | 0 | 11 | 3 |

- 判錯 15／102，錯誤率 14.7%（第二輪 86 組時是 17.4%）。第三輪新增的 16 組全部判對。
- 金標 ENTAILED 被判 CONTRADICTED：0 組（第一輪 1 組，P04）。
- 真的矛盾沒有減少：第一輪的 19 組仍抓到 15 組，新的 2 組 Y 主張都抓到。
- 交辦案例（上半年／下半年、more than／less than、5 mg/kg／5 mg/day）全部判對。
- 安全目標「金標矛盾不得變成 ENTAILED」：本機檢查本身不會給 ENTAILED。有 4 組矛盾停在 UNCHECKED，模型若說 ENTAILED 就會顯示 ENTAILED：P35、P38、P42、P43。

### 取捨

- 改寫的假警報是 NEUTRAL，不是 CONTRADICTED：67 組 ENTAILED 中有 8 組。其中 3 組是「不確定」，仍會送給模型。
- 第三輪：肯定 Y 但沒有帶著引文框架的主張（「冷萃浸泡 18 小時」對「並非浸泡 18 小時，而是浸泡 12 小時」）現在是不確定的 NEUTRAL，交給模型，不再是確定的矛盾。樣本裡沒有這種矛盾。
- 第一輪 P29（「More than 12 tasters」對「only 12 tasters」）是碰巧抓到的：當時讀到別的子句的「less bitter」。改成只讀最相符的子句後就抓不到了，所以把「only 數字」、「只有 數字」、「僅 數字」加進「少於」的方向線索。
- 「無」、「非」改成弱線索：「無人看守」對「自動化」不再判矛盾，代價是「無」造成的真矛盾只會是不確定的 NEUTRAL，要靠模型。樣本裡沒有這種矛盾。「免」仍是強線索（P39 的「免費」）。

### 判錯清單

| 編號 | 類型 | 金標 | 本機 | 原因 |
|---|---|---|---|---|
| P19 | translation | ENTAILED | NEUTRAL | 「餵一次」的「一」在英文引文裡沒有 |
| P35 | swap | CONTRADICTED | UNCHECKED | melt 對 stay intact，不在詞表裡 |
| P38 | direction | CONTRADICTED | UNCHECKED | 「只剩」表示下降，不在詞表裡 |
| P42 | swap | CONTRADICTED | UNCHECKED | harder 對 softer，不在詞表裡 |
| P43 | swap | CONTRADICTED | UNCHECKED | 兩個主詞對調，本機看不出來 |
| P50 | framed | NEUTRAL | UNCHECKED | 「網路流傳」是轉述，本機不讀 |
| P51 | added | NEUTRAL | UNCHECKED | 主張多了引文沒說的事（rye flour） |
| P57 | added | NEUTRAL | UNCHECKED | 主張把一家公司的數字說成整個產業 |
| P75 | paraphrase | ENTAILED | NEUTRAL | 「each day」不在分母詞表裡（per day 才算） |
| P76 | paraphrase | ENTAILED | NEUTRAL（不確定） | 主張的「At Kestrel Labs」碰不到引文否定的部分 |
| P77 | paraphrase | ENTAILED | NEUTRAL（不確定） | 主張的兩個子句對到同一句引文，正負不同 |
| P78 | paraphrase | ENTAILED | NEUTRAL | 引文有 usually，主張的 most 不在保留詞表裡 |
| P80 | paraphrase | ENTAILED | NEUTRAL | 「一天」不在分母詞表裡（每天才算） |
| P84 | paraphrase | ENTAILED | NEUTRAL（不確定） | 只有引文有 without（without notice） |
| P86 | paraphrase | ENTAILED | NEUTRAL | 「a fifth」對「20%」，數字寫法不同 |

## 五、驗證者的探針（support/3）

- 語料每一句對自己：352 句中 0 句 CONTRADICTED（第二輪 5 句）。
- 正確的 Y 否定改寫：16 組中 0 組 CONTRADICTED（第二輪 15 組）。
- 「X，不是 Y」對比探針：30 組中 11 組沒抓到應有的矛盾。其中 10 組是不確定的 NEUTRAL，會送給模型，1 組是 UNCHECKED（「For children: not recommended.」，子句開頭的否定被當成對比部分）。這些多半是弱線索與子句開頭的否定，排在後續工單。
- 語料裡沒有否定的子句當主張：65 組中 0 組 CONTRADICTED（第一輪 5／66）。
- 手寫改寫：28 組中 0 組 CONTRADICTED，8 組 NEUTRAL（第一輪 13／28 有假警報，其中有 CONTRADICTED）。
- 不算否定的線索：33 組中 32 組 UNCHECKED，1 組 NEUTRAL 是主張拿掉了「大約」，依規則 R3 是對的。
- 方向與條件在別的子句：17 組全部 UNCHECKED。

## 六、還沒做

- 真模型量測只跑了一個模型一次（見第二節）。P66、P67 的模型假矛盾還沒處理。
- 畫面：understand 還沒有畫面。
- 本機檢查是固定的中英詞表。用別的說法講的矛盾，要靠模型。
