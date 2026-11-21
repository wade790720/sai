# 對話檢索量尺：2026-11-21

- 版本：`92478b9f`
- 日期：2026-11-21
- 圖書館：built here from tests/fixtures/library_benchmark（98 份來源）
- 對話上限：8 個段落、5 個來源、1500 字
- 檢索引擎：local_retrieval at 127.0.0.1: Qwen/Qwen3-Embedding-0.6B (1024) + Qwen/Qwen3-Reranker-0.6B
- 指令：`python scripts/library_retrieval_eval.py --settings lexical,hybrid`

recall@k = 第一份支持文件在提示的知識區塊前 k 個段落內的題數。MRR = 1/排名的平均（沒進提示算 0）。全部支持 = 每一份支持文件都進了提示。引文 = 至少一段金標引文完整出現在提示裡（字數上限會影響它）。

## lexical

| 組別 | 題數 | recall@1 | recall@5 | recall@8 | MRR | 全部支持 | 引文 |
|---|---|---|---|---|---|---|---|
| 中文問中文 | 10 | 10 | 10 | 10 | 1.0 | 6 | 10 |
| 跨語言（Q26–Q31） | 6 | 0 | 0 | 0 | 0.0 | 0 | 0 |
| 同義詞 | 5 | 5 | 5 | 5 | 1.0 | 4 | 5 |
| 多步關聯（synthesis） | 7 | 5 | 5 | 5 | 0.714 | 4 | 5 |
| 全部（不含無答案題） | 34 | 23 | 25 | 25 | 0.701 | 18 | 24 |

無答案題的提示是空的：0/6。提示字數平均 521、最多 1500。

## hybrid

| 組別 | 題數 | recall@1 | recall@5 | recall@8 | MRR | 全部支持 | 引文 |
|---|---|---|---|---|---|---|---|
| 中文問中文 | 10 | 10 | 10 | 10 | 1.0 | 9 | 10 |
| 跨語言（Q26–Q31） | 6 | 4 | 5 | 5 | 0.708 | 5 | 5 |
| 同義詞 | 5 | 5 | 5 | 5 | 1.0 | 5 | 5 |
| 多步關聯（synthesis） | 7 | 7 | 7 | 7 | 1.0 | 7 | 7 |
| 全部（不含無答案題） | 34 | 30 | 33 | 33 | 0.912 | 32 | 33 |

無答案題的提示是空的：0/6。提示字數平均 426、最多 1500。

相關性門檻（`RELEVANCE_MIN` 用這張表選）：

| 門檻 | 支持文件進提示 | 全部支持 | 段落來自支持文件 | 無答案題的提示是空的 |
|---|---|---|---|---|
| 0.1 | 33/34 | 32/34 | 78%（211 段） | 0/6 |
| 0.2 | 33/34 | 32/34 | 80%（200 段） | 0/6 |
| 0.3 | 33/34 | 32/34 | 81%（190 段） | 0/6 |
| 0.4 | 33/34 | 32/34 | 82%（185 段） | 0/6 |
| 0.5（目前的 RELEVANCE_MIN） | 33/34 | 32/34 | 83%（183 段） | 0/6 |
| 0.6 | 33/34 | 32/34 | 83%（183 段） | 0/6 |
| 0.7 | 33/34 | 32/34 | 83%（182 段） | 0/6 |

## 每一題

排名：第一份支持文件在提示的第幾個段落；— 表示沒進提示。原因：not_found 檢索沒找到、below_floor 重排分數低於門檻、ranked_low 找到但排太後面、cut_by_budget 被字數上限截掉、quote_elsewhere 排第一但金標引文不在那一段。

| 題 | 類型 | 組別 | lexical 排名 | lexical 原因 | hybrid 排名 | hybrid 原因 |
|---|---|---|---|---|---|---|
| Q01 | recall | zh_zh | 1 |  | 1 |  |
| Q02 | recall |  | 1 |  | 1 |  |
| Q03 | recall | synonym | 1 |  | 1 |  |
| Q04 | recall | zh_zh | 1 |  | 1 |  |
| Q05 | recall | synonym | 1 |  | 1 |  |
| Q06 | recall | zh_zh | 1 |  | 1 |  |
| Q07 | recall |  | 1 |  | 1 |  |
| Q08 | recall | zh_zh, synonym | 1 |  | 1 |  |
| Q09 | recall |  | 2 | ranked_low | 1 |  |
| Q10 | recall_long | zh_zh | 1 |  | 1 |  |
| Q11 | recall_long |  | 3 | ranked_low | 1 |  |
| Q12 | recall_long |  | 1 |  | 1 |  |
| Q13 | synthesis | synonym, multi_step | 1 |  | 1 |  |
| Q14 | synthesis | zh_zh, multi_step | 1 |  | 1 |  |
| Q15 | synthesis | synonym, multi_step | 1 |  | 1 |  |
| Q16 | synthesis | multi_step | 1 |  | 1 |  |
| Q17 | synthesis | multi_step | — | ranked_low | 1 |  |
| Q18 | synthesis | zh_zh, multi_step | 1 |  | 1 |  |
| Q19 | synthesis | multi_step | — | ranked_low | 1 |  |
| Q20 | conflict | zh_zh | 1 |  | 1 |  |
| Q21 | conflict |  | 1 |  | 1 |  |
| Q22 | conflict | zh_zh | 1 |  | 1 |  |
| Q23 | conflict |  | 1 |  | 1 |  |
| Q24 | conflict | zh_zh | 1 |  | 1 |  |
| Q25 | conflict |  | 1 |  | 1 |  |
| Q26 | cross_language | cross_language | — | ranked_low | 1 |  |
| Q27 | cross_language | cross_language | — | not_found | 1 |  |
| Q28 | cross_language | cross_language | — | not_found | — | not_found |
| Q29 | cross_language | cross_language | — | not_found | 1 |  |
| Q30 | cross_language | cross_language | — | not_found | 1 |  |
| Q31 | cross_language | cross_language | — | not_found | 4 | ranked_low |
| Q32 | duplicate |  | 1 |  | 2 | ranked_low |
| Q33 | duplicate |  | 1 | quote_elsewhere | 1 |  |
| Q34 | misleading |  | — | not_found | 4 | ranked_low |
| Q35 | abstain |  | — |  | — |  |
| Q36 | abstain |  | — |  | — |  |
| Q37 | abstain |  | — |  | — |  |
| Q38 | abstain |  | — |  | — |  |
| Q39 | abstain |  | — |  | — |  |
| Q40 | abstain |  | — |  | — |  |

## 命中率最差的五題

依兩種設定 1/排名 的和由低到高。

- Q28（cross_language）：lexical：排名 —，檢索池排名 —，not_found；hybrid：排名 —，檢索池排名 —，not_found
- Q31（cross_language）：lexical：排名 —，檢索池排名 —，not_found；hybrid：排名 4，檢索池排名 4，ranked_low
- Q34（misleading）：lexical：排名 —，檢索池排名 —，not_found；hybrid：排名 4，檢索池排名 4，ranked_low
- Q17（synthesis）：lexical：排名 —，檢索池排名 9，ranked_low；hybrid：排名 1，檢索池排名 1，ok
- Q19（synthesis）：lexical：排名 —，檢索池排名 20，ranked_low；hybrid：排名 1，檢索池排名 1，ok
