# SAI-418：提煉 refine/2 的設計與量測基準

日期：2026-11-13
狀態：Review。設計、規則、測試資料、評分表、腳本與 `refine/1` 基準都已完成。正式基準：`qwen3.8-flash`，關閉思考。

## 結論

- 提煉稿改成「節 → 區塊」。區塊有三種：段落、清單、表格。每個區塊照舊帶引用，照舊做引文與數字檢查。最上方加 3 到 5 個重點，每個都有引用。
- 在呼叫模型之前，先用一條純函式判斷來源是不是已經有清楚結構。規則：**至少 3 個標題、每 1000 字至少 1.0 個「標題＋表格」，而且每個標題底下平均至少 80 字內文**。
- Owner 檔案庫的 21 份來源全部判為有結構（每個標題 251 到 520 字內文）。3 份完成的測試資料判為有結構，4 份雜亂的判為沒有，包括用日期當標題的流水帳（每個標題 19.9 字）。
- **決定：有清楚結構的來源不提煉。** 它不產生提煉稿，模型呼叫 0 次。回應說明原因（規則的數字），並附上來源自己的標題大綱，每一項指向它的分段，不用模型。這是比較小的選擇。
- 其餘來源走「重建」：模型自己分節，三種區塊都可以用。呼叫次數不變，每個視窗一次。SAI-420 若加整份大綱，再多 1 次。
- `refine/1` 正式基準（`qwen3.8-flash`，關閉思考）：7 份全部成功，沒有 `not_json`。7 份都沒有重點；閱讀順序盲評 2 到 3 分；3 份完成的文件與 2 份有清單或標題的雜亂來源，結構保留都不通過；盲評抓到 3 份有新增事實（多半是把推測或未決事項寫成確定）。109 段中 89 段被 `refine/1` 自己的檢查標為 INSUFFICIENT。
- **SAI-419 與 SAI-420 必須用同一個模型 `qwen3.8-flash`、關閉思考（`understand.thinking_off`），跑同一組 7 份測試資料，分數才能比較。**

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
MIN_BODY_PER_HEADING = 80

def structure_counts(segments: list[Any]) -> dict[str, Any]: ...
def sections_per_1k(counts: dict[str, Any]) -> float:
    """(headings + tables) * 1000 / chars"""
def body_per_heading(counts: dict[str, Any]) -> float:
    """body_chars / headings；body_chars 不含只有標題的分段"""
def has_clear_structure(segments: list[Any]) -> bool:
    return (counts["headings"] >= MIN_HEADINGS and sections_per_1k(counts) >= MIN_SECTIONS_PER_1K
            and body_per_heading(counts) >= MIN_BODY_PER_HEADING)
```

程式在 `scripts/refine_structure.py`。`skipped()` 直接呼叫 `has_clear_structure`。SAI-419 把它們原樣搬進產品程式。

為什麼不算清單：零散筆記與對話紀錄也常有條列。測試資料 `loose_notes.md` 有 2 個清單，若把清單算進去，它每 1000 字有 2.99 個記號，會超過門檻。只算標題與表格，它是 0。

為什麼要第三個條件：獨立審查用三種雜亂材料試過前兩個條件，三種都過關：用 `## 11/3` 當標題的日記（每 1000 字 23.8）、用 `# 小王 10:00` 當標題的逐字稿（41.7）、用 `# 團購 8` 當標題的對話（56.1）。它們的共同點是每個標題底下只有一兩行：每個標題 18 到 42 字內文。完成的文件每節有段落，真實檔案每個標題至少 182 字。

### 用真實檔案定門檻

| 檔案群 | 份數 | 每 1000 字的標題＋表格 | 每個標題的內文字數 | 判為有結構 |
|---|---|---|---|---|
| Owner 檔案庫來源（`data/`，唯讀，只取數字） | 21 | 2.14 到 4.52 | 251 到 520 | 21 / 21 |
| `docs/handbook/*.md` | 8 | 2.24 到 5.93 | 182 到 682 | 8 / 8 |
| `docs/reports/2026-11-1*.md`（不含本報告） | 12 | 1.45 到 3.71 | 340 到 1376 | 11 / 12 |
| 測試資料：完成的文件 | 3 | 3.48、11.89、12.52 | 245、112、106 | 3 / 3 |
| 測試資料：雜亂來源 | 4 | 0.0、0.0、0.0、48.78 | 無標題 ×3、19.9 | 0 / 4 |
| 審查者的探測 | 3 | 23.8 到 56.1 | 18 到 42 | 0 / 3 |
| 測試裡重做的同樣形狀（`tests/test_refine_eval.py`） | 3 | 58.8 到 142.9 | 7 到 17 | 0 / 3 |

- Owner 的 21 份：清單 3 到 9 個、表格 0 到 6 個、2899 到 6067 字。19 份是 2 個視窗，2 份是 1 個視窗。
- 唯一判為「沒有結構」的完成文件是 `2026-11-10-sai-337.md`：1376 字，只有 1 個標題。它很短，走重建也沒有損失。
- 很長的報告密度最低（`sai-392` 28674 字，1.46）。門檻 1.0 給它們留了餘裕。
- 內文門檻 80 字：雜亂材料最高 42 字，完成文件最低 106 字（自寫的短指南），真實檔案最低 182 字。
- 已知限制：每天寫一整段的日記（每個日期 100 字以上）會被判為有結構。它會得到一份日期大綱，原文照讀，不會產生錯的事實。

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
  "mode": "rebuild",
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
- 每個節有 `heading` 與 `heading_from`（`source`：來自分段的 `heading`；`editor`：模型寫的短標題）。
- 區塊 `kind` 是 `paragraph`、`list`、`table` 三者之一。
- `key_points`：3 到 5 個，格式和段落相同。
- `mode`：提煉稿一定是 `rebuild`。有清楚結構的來源不存提煉稿，只回 `skipped` 回應（見下）。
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
    {"heading": "<短標題>",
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

- 刪掉「標題可以省略」。每一節都要有短標題。
- 清單與表格要用 `list`、`table` 區塊，不可寫成一句話。
- 每個視窗最多回 `ceil(5 / 視窗數)` 個重點候選（1 個視窗是 5 個）。
- 「不要捏造部分之間的橋接」保留。短標題不可帶來源沒有的事實。

### 兩種結果

**不提煉（`has_clear_structure` 為真）**：

在呼叫模型之前判斷。成立就不呼叫模型、不存提煉稿，回應如下：

```json
{
  "ok": true,
  "mode": "skipped",
  "reason": "clear_structure",
  "rule": {"headings": 15, "tables": 4, "chars": 5146, "sections_per_1k": 3.69,
           "min_headings": 3, "min_sections_per_1k": 1.0},
  "outline": [
    {"text": "一、結論先講", "segment_id": "segment.0002", "page": null}
  ],
  "calls": []
}
```

- `outline` 是來源自己的標題，依序列出，每一項指向該標題底下第一個分段。文字就是存下的 `heading`，原樣複製，所以不需要引文檢查。
- 畫面用白話說明：「這份來源已經有清楚的結構（15 個標題、4 個表格），直接讀原文比較好。」並只提供大綱。數字來自 `rule`。
- 參考實作：`scripts/refine_structure.py` 的 `skipped(segments)` 與 `outline(segments)`。

這是比較小的選擇：不改寫完成的文件，0 次呼叫，也不會產生新的事實。依 Owner 的回報，完成文件的原文比改寫好讀。

**重建（其餘）**：模型依每個視窗的內容自己分節、寫短標題，三種區塊都可以用，產生提煉稿。

### 視窗怎麼接成節（SAI-419，沒有大綱）

1. 照視窗順序把各視窗的節接起來。
2. 下一個視窗的第一節若 `continues: true`，或標題和上一節相同，就把區塊併進上一節。
3. 重點：各視窗的候選輪流取（第 1 視窗第 1 個、第 2 視窗第 1 個…），只取引用通過的，最多 5 個。少於 3 個就不顯示重點，`counts.key_points` 為 0。
4. 已知缺口：視窗多時，輪流取會偏向前面的視窗；也可能在兩個視窗各開一個意思相同的節。這兩點留給 SAI-420 的整份大綱判斷。

### 模型呼叫次數

| 版本 | 每份來源的呼叫數 |
|---|---|
| `refine/1` | 視窗數 |
| `refine/2`（SAI-419），有清楚結構的來源 | 0 |
| `refine/2`（SAI-419），其餘 | 視窗數 |
| `refine/2`＋大綱（SAI-420），其餘 | 視窗數＋1 |

## 四、測試資料

在 `tests/fixtures/refine/`。全部是我寫的繁體中文，沒有用 Owner 的資料。

| 檔案 | 類型 | 字數（分段） | 分段 | 標題 | 清單 | 表格 | 每千字標題＋表格 | 有結構 | 視窗 |
|---|---|---|---|---|---|---|---|---|---|
| `transcript_meeting.txt` | 雜亂：會議逐字稿，三人、時間戳記、口語 | 4075 | 85 | 0 | 0 | 0 | 0.0 | 否 | 2 |
| `chat_log.txt` | 雜亂：LINE 群組對話，六天，分帳數字 | 3724 | 13 | 0 | 0 | 0 | 0.0 | 否 | 2 |
| `loose_notes.md` | 雜亂：讀書筆記，片段、待查、條列 | 668 | 15 | 0 | 2 | 0 | 0.0 | 否 | 1 |
| `finished_memo.md` | 完成：策略備忘，像 Owner 的案例 | 1278 | 19 | 12 | 5 | 4 | 12.52 | 是 | 1 |
| `finished_guide.md` | 完成：手沖咖啡入門指南 | 673 | 8 | 6 | 3 | 2 | 11.89 | 是 | 1 |
| `daily_notes.md` | 雜亂：用日期當標題的流水帳，每天一兩行 | 246 | 12 | 12 | 5 | 0 | 48.78 | 否 | 1 |
| `finished_policy.md` | 完成：社區圖書室辦法，密度在真實範圍 | 1724 | 11 | 5 | 0 | 1 | 3.48 | 是 | 1 |

- 兩份雜亂來源跨 2 個視窗，SAI-420 可以用它們判斷大綱有沒有幫助。
- 數字都可以對帳（例如備忘的營收合計、對話裡的分帳），方便抓新增或算錯的數字。
- 發現：對話紀錄若整天沒有空行，一整天會是一個分段。一個分段再長也自成一個視窗。這份測試資料用空行分開每天。
- `finished_memo.md` 只有 1 個視窗；Owner 的案例是 2 個。完成的文件在 `refine/2` 不呼叫模型，視窗數不影響它，所以沒有另做一份。

`tests/test_refine_eval.py` 把規則釘在這些測試資料上：完成的判為有結構、雜亂的判為沒有、至少兩份雜亂來源跨 2 個視窗、`finished_policy.md` 的密度在 2 到 4 之間，以及審查者的三種探測形狀都判為沒有結構。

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
- `--call-timeout`：只改暫存設定裡的 `library_call_timeout_seconds`，儲存庫的 120 秒不變。
- `--rescore`：重新匯入測試資料，對已存的 `runs/*.json` 重新評分，不呼叫模型。
- 走正常程式路徑：`CollectionService` 匯入 → `library.segments` → `refine.extract`。
- 輸出：`runs/<測試資料>.json`（存下的結果）、`drafts/<測試資料>.md`（讀者看到的稿，沒有流程標籤）、`scores.json`。
- `render_body` 與評分函式同時認得 `refine/1`（`paragraphs`）和 `refine/2`（`sections`），SAI-419 可以直接比較。

## 七、基準

### 正式基準：關閉思考

```bash
python scripts/refine_eval.py --spawn --env-file C:/Users/Wade_TPE/Documents/Sai/.env.local --out docs/reports/2026-11-13-sai-418-refine2-design/refine1
```

- 2026-11-13，供應者 `qwen`，模型 `qwen3.8-flash`（腳本預設），只用免費額度，額度沒有用完。
- 每個請求帶 `extra_body: {"enable_thinking": false}`，做法和 `understand._call` 相同：腳本用 `ThinkingOff` 包住 router，在請求的 metadata 加上這個欄位。產品程式沒改。
- 產品預設時限 120 秒，沒有放寬。每個視窗 12 到 37 秒。
- 結果：`refine1/runs/`、`refine1/drafts/`、`refine1/scores.json`、`refine1/blind_review.json`。

| 測試資料 | 結果 | R1 結構保留 | R2 程式 | R2 盲評 | R3 程式 | R3 盲評 | R4 閱讀順序 | 段落／INSUFFICIENT |
|---|---|---|---|---|---|---|---|---|
| `transcript_meeting.txt` | SUCCEEDED | 通過（來源 0） | 0 | 無重點 | 不通過（數字寫法 5 處） | 不通過（3 處） | 3 | 37／34 |
| `chat_log.txt` | SUCCEEDED | 通過（來源 0） | 0 | 無重點 | 不通過（數字寫法 5 處） | 不通過（2 處） | 2 | 25／21 |
| `loose_notes.md` | SUCCEEDED | 不通過（清單 0／2） | 0 | 無重點 | 不通過（「兩」1 處） | 通過 | 3 | 15／11 |
| `daily_notes.md` | SUCCEEDED | 不通過（標題 0／12、清單 0／5） | 0 | 無重點 | 通過 | 通過 | 3 | 11／11 |
| `finished_memo.md` | SUCCEEDED | 不通過（標題 0／12、清單 0／5、表格 0／4） | 0 | 無重點 | 通過 | 通過 | 3 | 11／7 |
| `finished_guide.md` | SUCCEEDED | 不通過（標題 0／6、清單 0／3、表格 0／2） | 0 | 無重點 | 通過 | 不通過（1 處） | 2 | 9／4 |
| `finished_policy.md` | SUCCEEDED | 不通過（標題 0／5、表格 0／1） | 0 | 無重點 | 通過 | 通過 | 2 | 11／11 |

| 測試資料 | 視窗 | 模型請求 | 輸入 token | 輸出 token | 秒數 |
|---|---|---|---|---|---|
| `transcript_meeting.txt` | 2 | 2 | 4414 | 5436 | 52.5 |
| `chat_log.txt` | 2 | 2 | 3802 | 5086 | 52.1 |
| `loose_notes.md` | 1 | 1 | 857 | 1696 | 18.9 |
| `daily_notes.md` | 1 | 1 | 618 | 1123 | 12.3 |
| `finished_memo.md` | 1 | 1 | 1516 | 2241 | 26.9 |
| `finished_guide.md` | 1 | 1 | 871 | 1407 | 18.2 |
| `finished_policy.md` | 1 | 1 | 1633 | 2475 | 35.1 |

在 `refine/2`，三份完成的文件判為不提煉，呼叫 0 次（`scores.json` 的 `refine2_mode` 是 `skipped`）。四份雜亂來源走重建，呼叫次數同上。

盲評者的重點意見（全文在 `refine1/blind_review.json`）：

- 完成的文件：標題全刪，表格與編號步驟改成散文。指南的七個步驟併成兩段長句，「比原文難用」。和 Owner 的回報相同。
- 逐字稿：未決事項寫成團隊結論（大安「不可行」）；「想報」寫成「決定報」，還加了一個原文沒有的理由；推測語氣寫成確定。
- 對話紀錄：「請大家」寫成「請大家喝」；事前說的價格寫成「預報」。
- 指南：欄名「可能原因」的推測被寫成確定。
- 共同的閱讀問題：照原文時間或位置排，同一件事分散在好幾段，沒有標題。

R3 程式部分的「數字寫法」：草稿把「一千五」寫成「一千五百」、「21:25」寫成「二十五分」。值相同，但字面不在原文，所以程式判不通過。盲評者確認這些不是新的事實。這兩層的分工照評分表：程式只看字面，意思交給盲評。

### 附帶結果：開著思考（`refine/1` 現在出貨的樣子）

在 `refine1-thinking-on/`。同一個模型，不關思考。產品的 120 秒時限下 7 次全部逾時，所以只在暫存設定把時限放寬到 600 秒。那時只有前 5 份測試資料。

| 測試資料 | 結果 | R1 | R3 盲評 | R4 | 請求 | 輸入／輸出 token（其中思考） | 秒數 |
|---|---|---|---|---|---|---|---|
| `transcript_meeting.txt` | PARTIAL：視窗 1 兩次 `not_json` | 通過 | 不通過（1，邊界） | 2 | 3 | 1690／25482（22901） | 356＋失敗 2 次 |
| `chat_log.txt` | PARTIAL：視窗 1 兩次 `not_json` | 通過 | 通過 | 3 | 3 | 719／6629（4624） | 71＋失敗 2 次 |
| `loose_notes.md` | SUCCEEDED | 不通過 | 不通過（4） | 3 | 1 | 893／12432（10357） | 115 |
| `finished_memo.md` | SUCCEEDED | 不通過 | 通過 | 2 | 1 | 1552／12380（9757） | 184 |
| `finished_guide.md` | SUCCEEDED | 不通過 | 通過 | 2 | 1 | 907／16573（14442） | 294 |

### 給 SAI-419 的事

- **呼叫要關閉思考**：`refine._call` 照 `understand._call` 用 `thinking_off(provider, model, router)`，在 metadata 加 `extra_body: {"enable_thinking": false}`。開著思考時一個視窗要 71 到 356 秒，產品的 120 秒時限下會逾時。
- **`not_json` 關閉思考後沒有再出現**：開著思考時兩份跨視窗的來源第 1 個視窗都失敗；關閉思考後 7 份 9 個視窗全部是合法 JSON。開著思考時失敗的原因（被截斷或格式錯）無法查證，因為回答原文沒有存下。
- **存下 `not_json` 視窗的回答原文**：`walk_json` 在兩次都不是 JSON 時，仍會回傳最後一次的回答，並回報 `not_json`。但 `refine._extract` 看到 `stop` 就直接記為失敗，不寫回答列。SAI-419 應該把這次回答的原文存成 `bad: true` 的列，下次才能分辨是被截斷還是格式錯。
- **數字檢查要配合區塊**：關閉思考後，109 段裡 89 段因為數字檢查標為 INSUFFICIENT。模型把好幾個數字寫進同一段，卻只引一小段原文。`refine/2` 一個區塊（清單項目、表格一列）只講一件事，引文才蓋得住它的數字。另外 `understand_numbers` 會把詞裡的「參」「伍」「拾」當成數字，數字範圍也會吃進旁邊的字；這會讓改寫過的句子被標為 INSUFFICIENT。評分腳本已改成比對數字字元串，產品的檢查沒有改。

## 八、做了、沒做、需要決定

做了：

- `refine/2` 的形狀、每個視窗的回傳、接成節的方法，以及有清楚結構時的「不提煉」回應與大綱。
- 結構計數與「有清楚結構」規則（三個條件），用 Owner 21 份來源、8 頁手冊、12 份報告與審查者的三種探測定門檻。
- 7 份測試資料（4 份雜亂、3 份完成）、評分表、評分腳本、8 個測試。
- `refine/1` 正式基準（`qwen3.8-flash`，關閉思考）與附帶結果（開著思考），各有一次 Opus 5.5 子代理的盲評；兩次是不同的子代理。

沒做：

- 沒有改產品程式（`sai/`、`ui/`）。
- 沒有查證 Owner 案例的第 5 個表格。
- 沒有查證開著思考時兩個 `not_json` 視窗是被截斷還是格式錯；回答原文沒有存下。
- 每次盲評只有一位審查者、一輪，沒有量評分者之間的一致性。

需要決定：無。

測試指引：無
