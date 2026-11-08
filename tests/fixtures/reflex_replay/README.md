# Reflex／Jev 重播評估集（SAI-319）

這個資料夾是量 Jev 與現行路徑的共用評估集。內容全部是合成文字，不含 Owner 的 Personal Context、對話紀錄或圖書館內容。

| 檔案 | 筆數 | 組成 |
|---|---|---|
| `model_route.jsonl` | 210 | 五種路由各 42 筆；zh-TW 125、en 85；每類約四分之一是字面誤導的難題 |
| `evidence.jsonl` | 210 | SUPPORTS、CONTRADICTS、INSUFFICIENT 各 70 筆；zh-TW 126、en 84；`shape` 記錄案例類型 |
| `domain_placement.jsonl` | 210 | `turn_shape`：exact 84、over 63、under 42、disjoint 21；20 筆沒有相關 Domain；每筆都是 3 個 Domain，沒有測更多選項 |

欄位：`expected` 是預期答案。`domain_placement` 的 `touched` 是同一輪對話提到的 Domain，模擬的現行路徑假設 Concept 被放進每一個 `touched`（見使用限制）。

## 標註來源

由三個獨立的執行者依 `sai/runtime/reflex.py` 的標籤定義寫成。寫的時候沒有看 `classify_capability` 的規則、研究帳本的 prompt 或任何程式。標註者仍是模型，不是人。標註者用的判準，和 Jev 收到的判準是同一份（`reflex.py` 的標籤定義），所以 Jev 的準確率有一部分是「同一份定義的兩種讀法」一致，不是獨立驗證。Owner 抽查前，標註只算候選答案。

## 使用限制

- `domain_placement` 的「現行路徑」是模擬值：答案就是題目作者寫的 `touched` 欄位，沒有執行任何現行的放置程式（真實路徑在 `sai/runtime/domain_formation.py`，和 `touched` 不同）。報告把它標成 `current_simulated_from_turn_shape`（模擬，由 turn_shape 決定），一致率與正確率都由 `turn_shape` 的比例決定，不是量測值，也不是真實使用的分歧率。能量測的只有 Jev 對預期答案。
- `labels.csv` 裡 `domain_placement` 的列，比的是 Jev 與這個作者寫的欄位，不是 Jev 與現行路徑。Owner 標這幾列時，`current` 代表「作者寫的欄位對」。
- `model_route` 的集合只有 20% 是 GENERAL，而現行路徑幾乎都答 GENERAL，所以現行路徑的總準確率隨 GENERAL 比例而變。報告的 `class_mix` 給兩類各自的召回，以及 GENERAL 占 50%、70% 時重算的準確率。
- 評估集不代表真實流量。中文比例、難題比例都是設定值。

## 怎麼跑

```bash
python scripts/reflex_agreement.py --replay --out <資料夾>
python scripts/reflex_agreement.py --replay-report <資料夾>
```

第一行會把這裡的文字送到 TypeSafe，手動執行，不進 CI。第二行不呼叫模型。`<資料夾>` 不能在真的 `data/` 底下。標註檔是輸出資料夾裡的 `labels.csv`，Owner 在 `who_right` 填 `jev`、`current`、`both` 或 `neither`。
