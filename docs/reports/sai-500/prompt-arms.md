# SAI-500 prompt arms (Qwen/Qwen3-Embedding-0.6B + Qwen/Qwen3-Reranker-0.6B at http://127.0.0.1:18871/v1)

RELEVANCE_MIN = 0.5. Arm = query prompt / passage prompt.

## Embedding alone (top 20 by cosine, before fusion and rerank)

| arm | group | n | recall@1 | recall@8 | recall@20 | MRR |
|---|---|---|---|---|---|---|
| none/none | all | 34 | 31 | 33 | 33 | 0.925 |
| none/none | cross_language | 6 | 4 | 5 | 5 | 0.700 |
| none/none | zh_zh | 10 | 10 | 10 | 10 | 1.000 |
| none/none | synonym | 5 | 5 | 5 | 5 | 1.000 |
| none/none | multi_step | 7 | 7 | 7 | 7 | 1.000 |
| query/none | all | 34 | 31 | 33 | 33 | 0.926 |
| query/none | cross_language | 6 | 4 | 5 | 5 | 0.690 |
| query/none | zh_zh | 10 | 10 | 10 | 10 | 1.000 |
| query/none | synonym | 5 | 5 | 5 | 5 | 1.000 |
| query/none | multi_step | 7 | 7 | 7 | 7 | 1.000 |
| query/query | all | 34 | 31 | 33 | 34 | 0.928 |
| query/query | cross_language | 6 | 4 | 5 | 6 | 0.702 |
| query/query | zh_zh | 10 | 10 | 10 | 10 | 1.000 |
| query/query | synonym | 5 | 5 | 5 | 5 | 1.000 |
| query/query | multi_step | 7 | 7 | 7 | 7 | 1.000 |

## Reranker scores in the pool (gold = from a support document)

| arm | gold scores | gold >= floor | other scores | other >= floor | abstain top score (median) |
|---|---|---|---|---|---|
| none/none | 249 | 184 | 431 | 38 | 0.992 |
| query/none | 258 | 186 | 422 | 39 | 0.994 |
| query/query | 258 | 193 | 422 | 37 | 0.994 |

# 對話檢索量尺：

- 版本：`45cebc3b`
- 日期：2026-11-22
- 圖書館：synthetic（98 份來源）
- 對話上限：8 個段落、5 個來源、1500 字
- 檢索引擎：Qwen/Qwen3-Embedding-0.6B
- 指令：`python docs/reports/sai-500/prompt_arms.py . <out-dir> none/none query/none query/query none/none`（2026-11-22；實際跑四個，最後一個 none/none 是重複的健全檢查，沿用同一個索引，結果相同；，main 45cebc3b，RTX 3060 Ti，伺服器在 127.0.0.1:18871）

recall@k = 第一份支持文件在提示的知識區塊前 k 個段落內的題數。MRR = 1/排名的平均（沒進提示算 0）。全部支持 = 每一份支持文件都進了提示。引文 = 至少一段金標引文完整出現在提示裡（字數上限會影響它）。

## none/none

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

## query/none

| 組別 | 題數 | recall@1 | recall@5 | recall@8 | MRR | 全部支持 | 引文 |
|---|---|---|---|---|---|---|---|
| 中文問中文 | 10 | 10 | 10 | 10 | 1.0 | 10 | 10 |
| 跨語言（Q26–Q31） | 6 | 4 | 5 | 5 | 0.708 | 5 | 5 |
| 同義詞 | 5 | 5 | 5 | 5 | 1.0 | 5 | 5 |
| 多步關聯（synthesis） | 7 | 7 | 7 | 7 | 1.0 | 7 | 7 |
| 全部（不含無答案題） | 34 | 30 | 33 | 33 | 0.912 | 33 | 33 |

無答案題的提示是空的：0/6。提示字數平均 462、最多 1500。

相關性門檻（`RELEVANCE_MIN` 用這張表選）：

| 門檻 | 支持文件進提示 | 全部支持 | 段落來自支持文件 | 無答案題的提示是空的 |
|---|---|---|---|---|
| 0.1 | 33/34 | 33/34 | 77%（216 段） | 0/6 |
| 0.2 | 33/34 | 33/34 | 78%（206 段） | 0/6 |
| 0.3 | 33/34 | 33/34 | 79%（194 段） | 0/6 |
| 0.4 | 33/34 | 33/34 | 81%（188 段） | 0/6 |
| 0.5（目前的 RELEVANCE_MIN） | 33/34 | 33/34 | 83%（185 段） | 0/6 |
| 0.6 | 33/34 | 33/34 | 83%（185 段） | 0/6 |
| 0.7 | 33/34 | 33/34 | 83%（185 段） | 0/6 |

## query/query

| 組別 | 題數 | recall@1 | recall@5 | recall@8 | MRR | 全部支持 | 引文 |
|---|---|---|---|---|---|---|---|
| 中文問中文 | 10 | 10 | 10 | 10 | 1.0 | 10 | 10 |
| 跨語言（Q26–Q31） | 6 | 4 | 5 | 5 | 0.708 | 5 | 5 |
| 同義詞 | 5 | 5 | 5 | 5 | 1.0 | 5 | 5 |
| 多步關聯（synthesis） | 7 | 7 | 7 | 7 | 1.0 | 7 | 7 |
| 全部（不含無答案題） | 34 | 30 | 33 | 33 | 0.912 | 33 | 33 |

無答案題的提示是空的：0/6。提示字數平均 461、最多 1500。

相關性門檻（`RELEVANCE_MIN` 用這張表選）：

| 門檻 | 支持文件進提示 | 全部支持 | 段落來自支持文件 | 無答案題的提示是空的 |
|---|---|---|---|---|
| 0.1 | 33/34 | 33/34 | 79%（214 段） | 0/6 |
| 0.2 | 33/34 | 33/34 | 80%（205 段） | 0/6 |
| 0.3 | 33/34 | 33/34 | 81%（194 段） | 0/6 |
| 0.4 | 33/34 | 33/34 | 83%（187 段） | 0/6 |
| 0.5（目前的 RELEVANCE_MIN） | 33/34 | 33/34 | 84%（184 段） | 0/6 |
| 0.6 | 33/34 | 33/34 | 84%（184 段） | 0/6 |
| 0.7 | 33/34 | 33/34 | 84%（184 段） | 0/6 |

## 每一題

排名：第一份支持文件在提示的第幾個段落；— 表示沒進提示。原因：not_found 檢索沒找到、below_floor 重排分數低於門檻、ranked_low 找到但排太後面、cut_by_budget 被字數上限截掉、quote_elsewhere 排第一但金標引文不在那一段。

| 題 | 類型 | 組別 | none/none 排名 | none/none 原因 | query/none 排名 | query/none 原因 | query/query 排名 | query/query 原因 |
|---|---|---|---|---|---|---|---|---|
| Q01 | recall | zh_zh | 1 |  | 1 |  | 1 |  |
| Q02 | recall |  | 1 |  | 1 |  | 1 |  |
| Q03 | recall | synonym | 1 |  | 1 |  | 1 |  |
| Q04 | recall | zh_zh | 1 |  | 1 |  | 1 |  |
| Q05 | recall | synonym | 1 |  | 1 |  | 1 |  |
| Q06 | recall | zh_zh | 1 |  | 1 |  | 1 |  |
| Q07 | recall |  | 1 |  | 1 |  | 1 |  |
| Q08 | recall | zh_zh, synonym | 1 |  | 1 |  | 1 |  |
| Q09 | recall |  | 1 |  | 1 |  | 1 |  |
| Q10 | recall_long | zh_zh | 1 |  | 1 |  | 1 |  |
| Q11 | recall_long |  | 1 |  | 1 |  | 1 |  |
| Q12 | recall_long |  | 1 |  | 1 |  | 1 |  |
| Q13 | synthesis | synonym, multi_step | 1 |  | 1 |  | 1 |  |
| Q14 | synthesis | zh_zh, multi_step | 1 |  | 1 |  | 1 |  |
| Q15 | synthesis | synonym, multi_step | 1 |  | 1 |  | 1 |  |
| Q16 | synthesis | multi_step | 1 |  | 1 |  | 1 |  |
| Q17 | synthesis | multi_step | 1 |  | 1 |  | 1 |  |
| Q18 | synthesis | zh_zh, multi_step | 1 |  | 1 |  | 1 |  |
| Q19 | synthesis | multi_step | 1 |  | 1 |  | 1 |  |
| Q20 | conflict | zh_zh | 1 |  | 1 |  | 1 |  |
| Q21 | conflict |  | 1 |  | 1 |  | 1 |  |
| Q22 | conflict | zh_zh | 1 |  | 1 |  | 1 |  |
| Q23 | conflict |  | 1 |  | 1 |  | 1 |  |
| Q24 | conflict | zh_zh | 1 |  | 1 |  | 1 |  |
| Q25 | conflict |  | 1 |  | 1 |  | 1 |  |
| Q26 | cross_language | cross_language | 1 |  | 1 |  | 1 |  |
| Q27 | cross_language | cross_language | 1 |  | 1 |  | 1 |  |
| Q28 | cross_language | cross_language | — | not_found | — | not_found | — | not_found |
| Q29 | cross_language | cross_language | 1 |  | 1 |  | 1 |  |
| Q30 | cross_language | cross_language | 1 |  | 1 |  | 1 |  |
| Q31 | cross_language | cross_language | 4 | ranked_low | 4 | ranked_low | 4 | ranked_low |
| Q32 | duplicate |  | 2 | ranked_low | 2 | ranked_low | 2 | ranked_low |
| Q33 | duplicate |  | 1 |  | 1 |  | 1 |  |
| Q34 | misleading |  | 4 | ranked_low | 4 | ranked_low | 4 | ranked_low |
| Q35 | abstain |  | — |  | — |  | — |  |
| Q36 | abstain |  | — |  | — |  | — |  |
| Q37 | abstain |  | — |  | — |  | — |  |
| Q38 | abstain |  | — |  | — |  | — |  |
| Q39 | abstain |  | — |  | — |  | — |  |
| Q40 | abstain |  | — |  | — |  | — |  |

## 命中率最差的五題

依兩種設定 1/排名 的和由低到高。

- Q28（cross_language）：none/none：排名 —，檢索池排名 —，not_found；query/none：排名 —，檢索池排名 —，not_found；query/query：排名 —，檢索池排名 —，not_found
- Q31（cross_language）：none/none：排名 4，檢索池排名 4，ranked_low；query/none：排名 4，檢索池排名 4，ranked_low；query/query：排名 4，檢索池排名 4，ranked_low
- Q34（misleading）：none/none：排名 4，檢索池排名 4，ranked_low；query/none：排名 4，檢索池排名 4，ranked_low；query/query：排名 4，檢索池排名 4，ranked_low
- Q32（duplicate）：none/none：排名 2，檢索池排名 2，ranked_low；query/none：排名 2，檢索池排名 2，ranked_low；query/query：排名 2，檢索池排名 2，ranked_low
- Q01（recall）：none/none：排名 1，檢索池排名 1，ok；query/none：排名 1，檢索池排名 1，ok；query/query：排名 1，檢索池排名 1，ok
