# SAI-418：提煉 refine/2 的設計與量測基準

日期：2026-11-13
狀態：**Blocked**。設計、規則、測試資料、評分表與腳本已完成。`refine/1` 的基準分數沒有跑出來：唯一允許的模型 `qwen-plus-2025-12-01` 免費額度已用完（見〈基準〉）。

## 結論

- 提煉稿改成「節 → 區塊」。區塊有三種：段落、清單、表格。每個區塊照舊帶引用，照舊做引文與數字檢查。最上方加 3 到 5 個重點，每個都有引用。
- 在呼叫模型之前，先用一條純函式判斷來源是不是已經有清楚結構。規則：**至少 3 個標題，而且每 1000 字至少 1.0 個「標題＋表格」**。
- Owner 檔案庫的 21 份來源全部在門檻之上（2.14 到 4.52），5 份測試資料中 2 份完成的文件在門檻之上（11.89、12.52），3 份雜亂的來源都是 0。
- 有清楚結構的來源走「保留」：標題、清單、表格由本機從分段直接帶入，模型只整理段落並寫重點。其餘走「重建」：模型自己分節。
- 模型呼叫次數不變：每個視窗一次。SAI-420 若加整份大綱，再多 1 次。
- `refine/1` 在兩份完成的文件上，R1 結構保留由程式碼就可以確定不通過，R2 重點一定是 0 分。R3、R4 需要模型輸出，這次沒有。

## 一、匯入後留下哪些結構

我讀了 `sai/knowledge/ingestion/segment.py` 與 `normalize.py`，再拿真實檔案驗證。

| 結構 | 存下來了嗎 | 在哪裡 |
|---|---|---|
| 標題文字 | 有 | 每個分段的 `heading` 欄位，是它上方最近的 markdown 標題 |
| 標題層級（# 的數量） | **沒有** | `segment_text` 只留 `m.group(2)`，丟掉 `#` |
| 只有標題、底下直接是子標題 | 有 | 另存一個分段，`text` 等於 `heading` |
| 清單項目 | 有 | 留在分段文字裡，每行開頭的 `-`、`1.` 不變 |
| 表格 | 有 | 一整個表格通常是一個分段，每一列是一行 `| … |`，分隔列 `|---|` 也在 |
| 空行 | 用來切分段 | 空行隔開的清單會變成好幾個分段 |

`normalize_text` 只做 NFC、換行統一、去掉行尾空白、壓縮多個空行，不動 markdown 記號。

所以來源的結構可以從分段算出來。`refine/1` 卻在 `parse_window` 用 `" ".join(text.split())` 壓掉換行，清單與表格在輸出時一定變成一句話。

### 怎麼數

`scripts/refine_structure.py` 的 `structure_counts(segments)`，輸入是 Sai 存下的分段（`library.segments(source_id)` 的結果）：

- **標題**：沿著分段順序，`heading` 每換一次算 1 個。
- **清單**：一行開頭是 `-`、`*`、`+`、`•`、`1.`、`1)`、`1、` 算一個項目。連續的項目算 1 個清單；中間隔著別的文字就算新的清單。同一個標題下，被空行切開的清單仍算 1 個。
- **表格**：連續 2 行以上以 `|` 開頭，而且其中有一行分隔列，算 1 個表格；列數不含分隔列。
- **字數**：分段文字的字元數總和。

### Owner 案例

來源 `col_6000f5e6a71a6bd45504-0000` 存下的分段：37 個分段、15 個標題（含小節）、8 個清單、4 個表格、5146 字、2 個視窗。工單寫的是「9 節、5 個表格」，是從原件讀的。分段裡我只找到 4 個管線表格，差的 1 個沒有查證（可能原件不是 markdown 表格）。

## 二、「已經有清楚結構」的規則

```python
MIN_HEADINGS = 3
MIN_SECTIONS_PER_1K = 1.0

def structure_counts(segments: list[Any]) -> dict[str, Any]: ...
def sections_per_1k(counts: dict[str, Any]) -> float:
    """(headings + tables) * 1000 / chars"""
def has_clear_structure(segments: list[Any]) -> bool:
    return counts["headings"] >= MIN_HEADINGS and sections_per_1k(counts) >= MIN_SECTIONS_PER_1K
```

程式在 `scripts/refine_structure.py`。SAI-419 把它原樣搬進產品程式。

為什麼不算清單：零散筆記與對話紀錄也常有條列。測試資料 `loose_notes.md` 有 2 個清單，若把清單算進去，它每 1000 字有 2.99 個記號，會超過門檻。只算標題與表格，它是 0。

### 用真實檔案定門檻

| 檔案群 | 份數 | 每 1000 字的標題＋表格 | 標題數 | 判為有結構 |
|---|---|---|---|---|
| Owner 檔案庫來源（`data/`，唯讀，只取數字） | 21 | 2.14 到 4.52 | 9 到 15 | 21 / 21 |
| `docs/handbook/*.md` | 8 | 2.24 到 5.93 | 6 到 12 | 8 / 8 |
| `docs/reports/2026-11-1*.md` | 12 | 1.45 到 3.71 | 1 到 33 | 11 / 12 |
| 測試資料：完成的文件 | 2 | 11.89、12.52 | 6、12 | 2 / 2 |
| 測試資料：雜亂來源 | 3 | 0.0、0.0、0.0 | 0、0、0 | 0 / 3 |

- Owner 的 21 份：清單 3 到 9 個、表格 0 到 6 個、2899 到 6067 字。19 份是 2 個視窗，2 份是 1 個視窗。
- 唯一判為「沒有結構」的完成文件是 `2026-11-10-sai-337.md`：1376 字，只有 1 個標題。它很短，走重建也沒有損失。
- 很長的報告密度最低（`sai-392` 28674 字，1.46）。門檻 1.0 給它們留了餘裕。
- 邊界：完成文件的最低值 1.45，雜亂來源的最高值 0.0。門檻 1.0 離兩邊都有距離。Owner 檔案庫的最低值是門檻的 2.1 倍。

## 三、refine/2 的輸出形狀

### 存下來的結果

```json
{
  "v": 2,
  "id": "ref_…",
  "sources": [{"id": "source.ingest.…", "content_hash": "…"}],
  "source_id": "source.ingest.…",
  "content_hash": "…",
  "pipeline": "refine/2",
  "provider": "qwen",
  "model": "…",
  "chain": ["…"],
  "at": "2026-11-13T00:00:00+00:00",
  "status": "SUCCEEDED",
  "ok": true,
  "error": null,
  "partial": false,
  "windows_failed": [],
  "mode": "keep",
  "structure": {
    "source": {"chars": 5146, "headings": 15, "lists": 8, "list_items": 33, "tables": 4, "table_rows": 25,
               "sections_per_1k": 3.69, "clear_structure": true},
    "draft": {"headings": 15, "lists": 8, "list_items": 33, "tables": 4, "table_rows": 25}
  },
  "key_points": [
    {"text": "建議 2027 年 1 月推出選書會員，每月 450 元。", "citations": [1], "label": "ok", "reason": null}
  ],
  "body": {
    "sections": [
      {
        "heading": "現況",
        "heading_from": "source",
        "blocks": [
          {"kind": "paragraph", "text": "門市營收三年少了 71 萬元。[2]", "citations": [2], "label": "ok", "reason": null},
          {"kind": "list", "ordered": false, "items": [
            {"text": "門市營收連續三年下滑。", "citations": [3], "label": "ok", "reason": null}
          ]},
          {"kind": "table", "header_rows": 1, "rows": [
            {"cells": ["年度", "合計（萬元）"], "citations": [4], "label": "ok", "reason": null},
            {"cells": ["2023", "450"], "citations": [5], "label": "ok", "reason": null}
          ]}
        ]
      }
    ]
  },
  "editor_notes": {"status": "empty"},
  "references": [
    {"n": 1, "source_id": "…", "segment_id": "segment.0004", "text": "…", "page": null, "heading": "一、結論先講",
     "quote": "…", "ok": true, "reason": null}
  ],
  "omitted": [
    {"segment_id": "segment.0002", "text": "…", "page": null, "heading": null}
  ],
  "counts": {"windows": 2, "windows_failed": 0, "sections": 12, "blocks": 30, "key_points": 4,
             "references": 41, "omitted": 3, "insufficient": 0},
  "calls": []
}
```

和 `refine/1` 相同的部分：`v`、`id`、`sources`、`pipeline`、`status`、`partial`、`windows_failed`、`editor_notes`、`references`、`omitted`、`calls`。`references` 與 `omitted` 的欄位不變。

新的部分：

- `body.sections` 取代 `body.paragraphs`。節是平的一層，沒有層級，因為分段不存標題層級。
- 每個節有 `heading` 與 `heading_from`（`source`：來自分段的 `heading`；`editor`：模型在重建模式寫的短標題）。
- 區塊 `kind` 是 `paragraph`、`list`、`table` 三者之一。
- `key_points`：3 到 5 個，格式和段落相同。
- `mode`：`keep` 或 `rebuild`，就是 `has_clear_structure` 的結果。
- `structure`：來源與稿子的計數，R1 直接用它。

### 引用怎麼掛

每個「事實單位」都有自己的 `citations`、`label`、`reason`，檢查方式和 `refine/1` 完全相同：

| 單位 | 檢查的文字（`_cite` 的 `item_text`） |
|---|---|
| 重點 | 重點全文 |
| 段落區塊 | 段落全文 |
| 清單項目 | 項目全文 |
| 表格的一列（含表頭） | 該列所有儲存格接起來 |
| 重建模式的節標題 | 標題文字；數字必須出現在該節區塊的引文裡 |

- 每個單位至少一個引用 `{segment_id, quote}`，由 `understand._cite` 檢查：引文要在指定分段（找不到再找同份文件其他分段），數字要全在被引文涵蓋的原文裡。
- 失敗的單位保留，標 `INSUFFICIENT`，寫 `reason`。不刪。
- 表格逐列引用，是因為 `MAX_QUOTE_CHARS = 400`：整張表常超過 400 字，一個引文蓋不住所有數字。
- 沒被任何單位引用的分段，照舊列在 `omitted`。

### 每個視窗要模型回什麼

```json
{
  "sections": [
    {"heading": "<保留模式：分段的 heading 原文；重建模式：短標題>",
     "continues": false,
     "blocks": [
       {"kind": "paragraph", "text": "…", "citations": [{"segment_id": "segment.0007", "quote": "…"}]},
       {"kind": "list", "ordered": false, "items": [{"text": "…", "citations": [{"segment_id": "…", "quote": "…"}]}]},
       {"kind": "table", "header_rows": 1, "rows": [{"cells": ["…"], "citations": [{"segment_id": "…", "quote": "…"}]}]}
     ]}
  ],
  "key_points": [{"text": "…", "citations": [{"segment_id": "…", "quote": "…"}]}]
}
```

提示要改的地方（相對 `refine/1` 的 SYSTEM）：

- 刪掉「標題可以省略」。保留模式要逐一回傳給定的標題。
- 清單與表格要用 `list`、`table` 區塊，不可寫成一句話。
- 每個視窗最多回 `ceil(5 / 視窗數)` 個重點候選（1 個視窗是 5 個）。
- 「不要捏造部分之間的橋接」保留。重建模式可以寫短標題，但標題不可帶來源沒有的事實。

### 兩種模式

**保留（`has_clear_structure` 為真）**：

1. 呼叫模型之前，本機先依分段的 `heading` 排出節的骨架。
2. 本機把表格分段解析成 `table` 區塊、把清單行解析成 `list` 區塊。每列、每項的引文就是它自己的原文，所以檢查一定通過，也不花模型輸出。
3. 模型只收到段落分段，回傳每個標題底下的段落區塊與重點候選。
4. 模型沒有回到的標題，節仍然保留；它的段落分段列進 `omitted`。

**重建（其餘）**：模型依每個視窗的內容自己分節、寫短標題，三種區塊都可以用。

保留模式是小的那個選擇：結構一定保留，模型輸出變少，引用一定能對回原文。代價是完成文件的表格與清單原樣照抄，不會被「改寫」。依 Owner 的回報，完成文件原樣比改寫好讀，所以我選它。

### 視窗怎麼接成節（SAI-419，沒有大綱）

1. 照視窗順序把各視窗的節接起來。
2. 下一個視窗的第一節若 `continues: true`，或標題和上一節相同，就把區塊併進上一節。
3. 保留模式不會有這個問題：節的骨架來自本機，模型回傳只依標題放進對應的節。
4. 重點：各視窗的候選輪流取（第 1 視窗第 1 個、第 2 視窗第 1 個…），只取引用通過的，最多 5 個。少於 3 個就不顯示重點，`counts.key_points` 為 0。
5. 已知缺口：視窗多時，輪流取會偏向前面的視窗；重建模式也可能在兩個視窗各開一個意思相同的節。這兩點留給 SAI-420 的整份大綱判斷。

### 模型呼叫次數

| 版本 | 每份來源的呼叫數 |
|---|---|
| `refine/1` | 視窗數 |
| `refine/2`（SAI-419） | 視窗數；保留模式中，只有標題、清單、表格的視窗可以 0 次 |
| `refine/2`＋大綱（SAI-420） | 視窗數＋1 |

## 四、測試資料

在 `tests/fixtures/refine/`。全部是我寫的繁體中文，沒有用 Owner 的資料。

| 檔案 | 類型 | 字數（分段） | 分段 | 標題 | 清單 | 表格 | 每千字標題＋表格 | 有結構 | 視窗 |
|---|---|---|---|---|---|---|---|---|---|
| `transcript_meeting.txt` | 雜亂：會議逐字稿，三人、時間戳記、口語 | 4075 | 85 | 0 | 0 | 0 | 0.0 | 否 | 2 |
| `chat_log.txt` | 雜亂：LINE 群組對話，六天，分帳數字 | 3724 | 13 | 0 | 0 | 0 | 0.0 | 否 | 2 |
| `loose_notes.md` | 雜亂：讀書筆記，片段、待查、條列 | 668 | 15 | 0 | 2 | 0 | 0.0 | 否 | 1 |
| `finished_memo.md` | 完成：策略備忘，像 Owner 的案例 | 1278 | 19 | 12 | 5 | 4 | 12.52 | 是 | 1 |
| `finished_guide.md` | 完成：手沖咖啡入門指南 | 673 | 8 | 6 | 3 | 2 | 11.89 | 是 | 1 |

- 兩份雜亂來源跨 2 個視窗，SAI-420 可以用它們判斷大綱有沒有幫助。
- 數字都可以對帳（例如備忘的營收合計、對話裡的分帳），方便抓新增或算錯的數字。
- 發現：對話紀錄若整天沒有空行，一整天會是一個分段。一個分段再長也自成一個視窗。這份測試資料用空行分開每天。
- `finished_memo.md` 只有 1 個視窗；Owner 的案例是 2 個。完成文件跨視窗的情況由保留模式處理，骨架不靠模型，所以沒有另做一份。

`tests/test_refine_eval.py` 把規則釘在這些測試資料上：完成的判為有結構、雜亂的判為沒有，而且至少兩份雜亂來源跨 2 個視窗。

## 五、評分表

全文在 [`rubric.md`](2026-11-13-sai-418-refine2-design/rubric.md)。摘要：

| 項目 | 形式 | 程式數的部分 | 盲評的部分 |
|---|---|---|---|
| R1 結構保留 | 通過／不通過 | 全部：標題、清單、表格三項不少於來源 | 無 |
| R2 重點 | 0–2＋1–5 | 有沒有、數量 3 到 5、引用是否通過 | 是不是真正的重點 |
| R3 沒有新增事實 | 通過／不通過 | 數字、拉丁字母名稱、「」詞語在原文找不找得到 | 中文名稱、新因果、確定度、合併出的新結論 |
| R4 閱讀順序 | 1–5 | 無 | 全部，有錨點 |

另外每份稿子記錄：`INSUFFICIENT` 數、`omitted` 數、呼叫數、輸入與輸出 token。

## 六、腳本

`scripts/refine_eval.py`：

```bash
python scripts/refine_eval.py --mock --out <資料夾>
python scripts/refine_eval.py --spawn --env-file <Owner 的 .env.local> --out <資料夾>
```

- `--spawn` 在子行程跑：`SAI_ROOT` 指向新的暫存資料夾（複製 `config/`、空的 `data/`），`SAI_REQUIRE_ISOLATED_ROOT=1`，移除所有 `*_API_KEY`，只從檔案帶入 `DASHSCOPE_API_KEY`。金鑰不寫檔、不印出。不開伺服器，不碰 8787。
- 只呼叫 `--model` 指定的一個模型，沒有後備鏈。
- 走正常程式路徑：`CollectionService` 匯入 → `library.segments` → `refine.extract`。
- 輸出：`runs/<測試資料>.json`（存下的結果）、`drafts/<測試資料>.md`（讀者看到的稿，沒有流程標籤）、`scores.json`。
- `render_body` 與評分函式同時認得 `refine/1`（`paragraphs`）和 `refine/2`（`sections`），SAI-419 可以直接比較。

## 七、基準

### 這次的執行

2026-11-13，`python scripts/refine_eval.py --spawn --env-file … --out docs/reports/2026-11-13-sai-418-refine2-design/refine1`：

| 測試資料 | 視窗 | 呼叫 | 結果 | 錯誤 |
|---|---|---|---|---|
| `transcript_meeting.txt` | 2 | 2 | FAILED | QUOTA_EXHAUSTED ×2 |
| `chat_log.txt` | 2 | 2 | FAILED | QUOTA_EXHAUSTED ×2 |
| `loose_notes.md` | 1 | 1 | FAILED | QUOTA_EXHAUSTED |
| `finished_memo.md` | 1 | 1 | FAILED | QUOTA_EXHAUSTED |
| `finished_guide.md` | 1 | 1 | FAILED | QUOTA_EXHAUSTED |

共 7 次呼叫，0 個 token。我另外單獨探測一次，供應者回的訊息是免費額度已用完、要付費才能繼續。依工單限制，我停下，沒有改用其他模型或付費供應者。原始結果在 `refine1/runs/` 與 `refine1/scores.json`。因為沒有稿子，也沒有啟動盲評子代理。

### 不靠模型就能確定的部分

以下由 `refine.py` 的程式碼推得，與模型無關：

| 測試資料 | R1 結構保留 | R2 程式分數 | 理由 |
|---|---|---|---|
| `finished_memo.md` | 不通過 | 0 | 輸出只有段落；`parse_window` 壓掉換行，沒有標題，也不可能有表格（來源 12 個標題、4 個表格） |
| `finished_guide.md` | 不通過 | 0 | 同上（來源 6 個標題、2 個表格） |
| `loose_notes.md` | 幾乎一定不通過 | 0 | 來源 2 個清單；輸出段落沒有換行，最多只有段落開頭碰巧是「- 」 |
| `transcript_meeting.txt` | 通過（來源是 0） | 0 | 沒有 `key_points` 欄位 |
| `chat_log.txt` | 通過（來源是 0） | 0 | 同上 |

R3、R4 需要模型輸出，這次沒有分數。

### 補跑

額度恢復，或 Owner 指定另一個免費模型後，跑：

```bash
python scripts/refine_eval.py --spawn --env-file C:\Users\Wade_TPE\Documents\Sai\.env.local --model <模型> --out docs/reports/2026-11-13-sai-418-refine2-design/refine1
```

再依 `rubric.md` 開一個只讀來源與 `drafts/` 的 Opus 5.5 子代理做盲評。預計 7 次呼叫。

## 八、做了、沒做、需要決定

做了：

- `refine/2` 的形狀、每個視窗的回傳、接成節的方法、兩種模式。
- 結構計數與「有清楚結構」規則（`scripts/refine_structure.py`），用 Owner 21 份來源、8 頁手冊、12 份報告定門檻。
- 5 份測試資料、評分表、評分腳本、5 個測試。

沒做：

- `refine/1` 的實際基準分數（R3、R4、盲評）：免費額度用完。
- 沒有改產品程式（`sai/`、`ui/`）。
- 沒有查證 Owner 案例的第 5 個表格。

需要 Owner 決定：

- 用哪個免費模型補跑基準。`qwen-plus-2025-12-01` 已用完。
- 保留模式把完成文件的表格與清單原樣帶入、不讓模型改寫：同意嗎？

測試指引：無
