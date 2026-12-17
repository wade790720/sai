# 一次真實基準

日期是 2026-12-18。這一輪是 `real_provider`，只送出 1 回合本質萃取，題目是 `e01`。

服務商順序用 Settings 裡存的那一列。第一個答得出來的服務商就回答了，沒有改走下一家。

| 項目 | 值 |
| --- | --- |
| provider | codex_subscription |
| model | codex-default |
| ok | true |
| turns | 1 |
| tokens_per_turn | 12833 |
| 牆鐘延遲 | 16824.7 毫秒 |
| 模型回報的延遲 | 11043.4 毫秒 |
| 嘗試次數 | 1 |

## 怎麼讀 12833

12833 是這一次呼叫裡，服務商回報的 total tokens。嘗試只有 1 次，所以數字裡沒有被拒絕的服務商。這次沒有把 input 和 output 分開存下來，因此不能把 12833 拆成提示和回答各多少。題目是三句短文，字數遠少於 12833，所以多數 token 不在題目正文裡。拆分沒有量到。

只跑了 1 次，沒有第二次可以看落差。下一次同一題的 token 會動。門檻因此不釘在 12833，而放在 26000，約是這次的兩倍。平常的晃動過得去。提示大約變兩倍時，`cost.tokens_per_turn` 會讓 FLOORS 失敗。

離線套件沒有這個數字。`when_present` 讓離線執行不因為缺少 token 而失敗。

## 離線卡

同一支 `scripts/run_evals.py`，lexical、本機支持度、mock 本質萃取。lexical 的「全部」是 34 題。

| 指標 | 值 | 是否 FLOOR |
| --- | --- | --- |
| recall@1 | 23 | 是 |
| recall@5 | 26 | 是 |
| recall@8 | 27 | 是 |
| MRR | 0.719 | 是 |
| 引文在提示裡 | 25 | 是 |
| 支持度 CONTRADICTED 對上 gold CONTRADICTED | 17 / 102 | 否 |
| 本質萃取 mock ok | 10 / 10 | 否 |

支持度和 mock 的 ok 寫進 scorecard，不當門檻。Judge 分數這次沒有。
