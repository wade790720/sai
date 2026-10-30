# LIB-IDEAL-004 主張與引文的語意檢查（2026-10-31）

## 一、做了什麼

- 每個長文件主張有兩個標記。引文標記 `label`（也寫成 `quote_label`）沿用 LIB-IDEAL-003，規則不變。語意標記 `support_label` 是 ENTAILED、CONTRADICTED、NEUTRAL 或 UNCHECKED。兩個標記都不代表「這是真的」（ADR-088 proposed）。
- `sai/runtime/support.py` 先在本機檢查，不呼叫模型：否定、方向、單位、條件、保留語氣、數字（含數字錯接）。每項檢查只會把標記往下調。
- 沒有同意就不呼叫模型，標記停在 UNCHECKED。同意 `support_check: true` 後，在同意的服務與它的模型鏈上呼叫一次（ADR-087）。模型只能回答主張編號與標記，其他文字不讀、不存。
- `support.set_by` 記下是哪一項檢查（或 model）定了標記；`support.checks` 列出每一項的結果。
- 本機檢查有改版時（`SUPPORT_VERSION`），讀取舊結果會在記憶體裡重跑本機檢查，不改寫存檔，也不重送任何模型呼叫。

## 二、第二輪修正（support/2，驗證者的阻擋項目）

驗證者發現：引文是「X，不是 Y」時，正確的 X 主張被判成 CONTRADICTED，而且不會再送給模型。原因是否定檢查讀了所有跟主張有共同字詞的子句。

- 線索檢查只讀跟主張最相符的子句（共同字詞最多的那一句）。主張可能跨兩句，所以共同字詞超過最高分一半的子句也一起看。
- 只說「不是什麼」的子句不算：「X, not Y」、「rather than Y」、「，不是 Y」、「而不是 Y」、「並非 Y，而是 X」、「不從 Y」。數字檢查也不讀這種子句，所以「18 小時」對「12 小時，不是 18 小時」仍是 CONTRADICTED。
- 不算否定的詞：不只、不僅、不錯、不斷、非常、非但、無論、無疑、毫無疑問、毋庸置疑、避免、以免、不能不、not only、no doubt、without a doubt、never mind、no matter、nothing but、cannot be anything but、雙重否定（not untrue）。
- 「without」、「無」、「非」多半是構詞（without notice、無人看守、非洲），只有它們不一致時，結果是「不確定」。
- 不確定的否定：最相符的幾句彼此不一致，或主張被否定的那一段對不到引文的任何子句。結果是 NEUTRAL，標 `uncertain`，主張仍會送給模型；模型回答後，以模型的標記為準。確定的失敗不會送給模型，因為模型無法把它往上調。
- 單位檢查只讀最相符的子句。條件檢查讀最相符的子句，加上它前面的條件子句（「If …，…」）。
- `combine` 只有在模型說 ENTAILED 時才會回 ENTAILED，否則丟出錯誤；測試逐一檢查全部 86 組。

### 「when／once／after」與「有／只有」（驗證者附註 4）

- 「once」只有接 it、the、you、they 這類主詞時才算條件（once it doubles）；「once a month」不算。
- 「只有」只有後面同一句有「才」時才算條件（只有…才）；「只有一個缺點」不算。
- 「when it comes to」、「if you ask me」、「如果你問我的話」不算條件。
- 沒有改的：「after」仍只是時間方向，不是條件；「有」不是條件。不確定的寫法留給模型。

### P25（驗證者附註 7）

P25 維持 ENTAILED。規則 R4：主張保留兩個選項之一時，對那個選項算蘊含。引文說了「每年一月」，「或在…時提前」只是多一個時機，主張沒有否認它。改成 NEUTRAL 就要改 R4，而 P22 與 P25 是為了測 R4 寫的。

## 三、人工標記樣本

- 檔案：`tests/fixtures/support_pairs/pairs.yaml`，86 組，中文、英文與中英混合。來源是 LIB-IDEAL-001 語料、L001 長文件、LIB-IDEAL-003 驗證者交給本票的案例。
- 第二輪多了 26 組：12 組「X，不是 Y」更正（10 組 X 主張是 ENTAILED，2 組 Y 主張是 CONTRADICTED），14 組語料句子的改寫（ENTAILED，不是幾乎照抄）。更正句是依語料文件寫的，因為語料裡這種句子很少。
- 標記人：本票執行者。規則寫在檔案開頭（R1–R6）。標記在跑檢查之前就定好，沒有為了檢查而改。
- 指令：`python scripts/eval_support.py`（`--json` 輸出完整結果）。

本機檢查不會給 ENTAILED。所以「判對」的定義是：金標 ENTAILED 得到 UNCHECKED，金標 CONTRADICTED 得到 CONTRADICTED，金標 NEUTRAL 得到 NEUTRAL。

| 金標 \ 本機 | CONTRADICTED | NEUTRAL | UNCHECKED |
|---|---|---|---|
| ENTAILED（51） | 0 | 8 | 43 |
| CONTRADICTED（21） | 17 | 0 | 4 |
| NEUTRAL（14） | 0 | 11 | 3 |

- 判錯 15／86，錯誤率 17.4%。第一輪的 60 組：判錯 8／60（13.3%，第一輪是 15%）。
- 金標 ENTAILED 被判 CONTRADICTED：0 組（第一輪 1 組，P04）。
- 真的矛盾沒有減少：第一輪的 19 組仍抓到 15 組，新的 2 組 Y 主張都抓到。
- 交辦案例（上半年／下半年、more than／less than、5 mg/kg／5 mg/day）全部判對。
- 安全目標「金標矛盾不得變成 ENTAILED」：本機檢查本身不會給 ENTAILED。有 4 組矛盾停在 UNCHECKED，模型若說 ENTAILED 就會顯示 ENTAILED：P35、P38、P42、P43。

### 取捨

- 改寫的假警報是 NEUTRAL，不是 CONTRADICTED：51 組 ENTAILED 中有 8 組。其中 2 組是「不確定」，仍會送給模型。
- 第一輪 P29（「More than 12 tasters」對「only 12 tasters」）是碰巧抓到的：當時讀到別的子句的「less bitter」。改成只讀最相符的子句後就抓不到了，所以把「only 數字」、「只有 數字」、「僅 數字」加進「少於」的方向線索。
- 「無」、「非」改成弱線索：「無人看守」對「自動化」不再判矛盾；代價是「無」造成的真矛盾只會是不確定的 NEUTRAL，要靠模型。樣本裡沒有這種矛盾。「免」仍是強線索（P39 的「免費」）。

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
| P76 | paraphrase | ENTAILED | NEUTRAL（不確定） | 主張跨兩句，一句有 never |
| P77 | paraphrase | ENTAILED | NEUTRAL | 「once」被數字讀取器讀成數字（一次） |
| P78 | paraphrase | ENTAILED | NEUTRAL | 引文有 usually，主張的 most 不在保留詞表裡 |
| P80 | paraphrase | ENTAILED | NEUTRAL | 「一天」不在分母詞表裡（每天才算） |
| P84 | paraphrase | ENTAILED | NEUTRAL（不確定） | 只有引文有 without（without notice） |
| P86 | paraphrase | ENTAILED | NEUTRAL | 「a fifth」對「20%」，數字寫法不同 |

## 四、驗證者的探針（support/2）

- 語料裡沒有否定的子句當主張：65 組中 0 組 CONTRADICTED（第一輪 5／66）。
- 手寫改寫：28 組中 0 組 CONTRADICTED，8 組 NEUTRAL（第一輪 13／28 有假警報，其中有 CONTRADICTED）。
- 不算否定的線索：33 組中 32 組 UNCHECKED；1 組 NEUTRAL 是主張拿掉了「大約」，依規則 R3 是對的。
- 方向與條件在別的子句：17 組全部 UNCHECKED。

## 五、還沒做

- 真模型的語意標記量測（同一份樣本，另外下單）。
- 畫面：understand 還沒有畫面。
- 本機檢查是固定的中英詞表。用別的說法講的矛盾，要靠模型。
