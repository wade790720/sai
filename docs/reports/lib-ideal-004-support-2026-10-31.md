# LIB-IDEAL-004 主張與引文的語意檢查（2026-10-31）

## 一、做了什麼

- 每個長文件主張有兩個標記。引文標記 `label`（也寫成 `quote_label`）沿用 LIB-IDEAL-003，規則不變。語意標記 `support_label` 是 ENTAILED、CONTRADICTED、NEUTRAL 或 UNCHECKED。兩個標記都不代表「這是真的」（ADR-088 proposed）。
- `sai/runtime/support.py` 先在本機檢查，不呼叫模型：否定、方向、單位、條件、保留語氣、數字（含數字錯接）。每項檢查只會把標記往下調。
- 沒有同意就不呼叫模型，標記停在 UNCHECKED。同意 `support_check: true` 後，在同意的服務與它的模型鏈上呼叫一次（ADR-087）。模型只能回答主張編號與標記，其他文字不讀、不存。
- `support.set_by` 記下是哪一項檢查（或 model）定了標記；`support.checks` 列出每一項的結果。
- 本機檢查有改版時（`SUPPORT_VERSION`），讀取舊結果會在記憶體裡重跑本機檢查，不改寫存檔，也不重送任何模型呼叫。

## 二、人工標記樣本

- 檔案：`tests/fixtures/support_pairs/pairs.yaml`，60 組，中文、英文與中英混合。來源是 LIB-IDEAL-001 語料、L001 長文件，以及 LIB-IDEAL-003 驗證者交給本票的案例。
- 標記人：本票執行者。標記規則寫在檔案開頭（R1–R6），標記在跑檢查之前就定好，沒有為了檢查而改。
- 指令：`python scripts/eval_support.py`（`--json` 輸出完整結果）。

本機檢查不會給 ENTAILED。所以「判對」的定義是：金標 ENTAILED 得到 UNCHECKED、金標 CONTRADICTED 得到 CONTRADICTED、金標 NEUTRAL 得到 NEUTRAL。

| 金標 \ 本機 | CONTRADICTED | NEUTRAL | UNCHECKED |
|---|---|---|---|
| ENTAILED（27） | 1 | 1 | 25 |
| CONTRADICTED（19） | 15 | 0 | 4 |
| NEUTRAL（14） | 0 | 11 | 3 |

- 判錯 9／60，錯誤率 15%。
- 交辦案例（上半年／下半年、more than／less than、5 mg/kg／5 mg/day）全部判對，不會是 ENTAILED。
- 安全目標「金標矛盾不得變成 ENTAILED」：本機檢查本身不會給 ENTAILED。但有 4 組矛盾停在 UNCHECKED，若模型說 ENTAILED，就會顯示 ENTAILED：P35、P38、P42、P43。

### 判錯清單

| 編號 | 類型 | 金標 | 本機 | 原因 |
|---|---|---|---|---|
| P04 | plain | ENTAILED | CONTRADICTED | 同一句的「日照不足」算成否定 |
| P19 | translation | ENTAILED | NEUTRAL | 「餵一次」的「一」在英文引文裡沒有 |
| P35 | swap | CONTRADICTED | UNCHECKED | melt 對 stay intact，不在詞表裡 |
| P38 | direction | CONTRADICTED | UNCHECKED | 「只剩」表示下降，不在詞表裡 |
| P42 | swap | CONTRADICTED | UNCHECKED | harder 對 softer，不在詞表裡 |
| P43 | swap | CONTRADICTED | UNCHECKED | 兩個主詞對調，本機看不出來 |
| P50 | framed | NEUTRAL | UNCHECKED | 「網路流傳」是轉述，本機不讀 |
| P51 | added | NEUTRAL | UNCHECKED | 主張多了引文沒說的事（rye flour） |
| P57 | added | NEUTRAL | UNCHECKED | 主張把一家公司的數字說成整個產業 |

## 三、還沒做

- 真模型的語意標記量測（同一份樣本，另外下單）。
- 畫面：understand 還沒有畫面。
- 本機檢查是固定的中英詞表。用別的說法講的矛盾，要靠模型。
