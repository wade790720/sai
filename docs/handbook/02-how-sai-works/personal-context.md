最後對照程式碼：2026-10-25，基線 8807db6

# Personal Context（個人情境）

## 它是什麼

Personal Context 是關於你的結構化條目（ADR-027）。每一條有一個分類：PROFILE、PREFERENCE、VALUE、GOAL、PROJECT、CONSTRAINT、LANGUAGE、INTEREST。

它存在 `data/context/items.jsonl`。檔案只追加，不改舊行。編輯會寫一條新條目，並用 `supersedes` 指向舊條目。

## 誰說的，誰確認的

每一條有兩個欄位：

| 欄位 | 值 | 意思 |
|------|----|------|
| origin | DECLARED | 你明確說過 |
| origin | INFERRED | Sai 推測 |
| lifecycle | CANDIDATE | 等你確認 |
| lifecycle | CONFIRMED | 你確認過 |

規則：

- 從對話抽出的自我條目一律是 CANDIDATE（ADR-060）。
- 每日回顧算出的觀察是 INFERRED + CANDIDATE（ADR-065）。
- 只有你按確認，條目才變 CONFIRMED。

圖：一條條目從哪來、誰確認、何時進提示。更正不是改舊行，是新條目取代舊條目。

```mermaid
flowchart LR
  SAY[你明確說] --> DC[DECLARED · CONFIRMED]
  CHAT[從對話抽出] --> CAND[CANDIDATE<br/>DECLARED 或 INFERRED]
  REV[每日回顧的觀察] --> CAND
  CAND -->|你確認| CF[CONFIRMED]
  CF -->|你改了已確認推測的內容| CAND
  CF -->|你更正：新條目 supersedes，舊條目退休| DC
  DC --> SEL[select_relevant_context]
  CF --> SEL
  SEL -->|PERSONAL：相關條目| PR[提示]
  SEL -->|WORLD：只有 LANGUAGE| PR
```

## 哪些條目進提示

`select_relevant_context` 預設只選這兩種（ADR-063）：

- DECLARED 且 CONFIRMED。
- INFERRED，而且你確認過目前這段文字。

你改了已確認推測的內容，它會回到 CANDIDATE。WORLD 問題只帶 LANGUAGE 分類（ADR-076）。

## 自我文件「Sai 怎麼看我」（ADR-075）

- `GET /v1/self/document` 在讀取時從條目組出文件。文件本身不存檔。
- 文件有七節：PROFILE、PREFERENCE、VALUE、GOAL、INTEREST、CONSTRAINT、LANGUAGE。
- 已確認的條目算定案。其他條目標成「推測」。
- 你按按鈕，Sai 才產生一節敘述。每一句都要引用該節的定案條目。
- 沒有引用的句子會被丟掉。
- 你自己寫的敘述，Sai 不會未經同意覆蓋。
- 敘述預設不進提示。`self.narrative_in_context` 預設是 false。

## 更正 = supersede

你在自我文件裡更正一條：

1. `POST /v1/context/{id}/correct` 寫一條新條目：DECLARED、manual、CONFIRMED，`supersedes` 指向舊條目。
2. 舊條目退休。定案的舊條目變 archived。推測的舊條目變 REJECTED。原因都是 `owner_corrected`。

如果第 2 步失敗，新舊兩條都是 active，直到你處理。

## 技術細節

- 條目：`sai/runtime/personal_context.py`
- 自我文件與敘述：`sai/runtime/self_document.py`，敘述存在 `data/context/narratives.jsonl`
- 組裝：`sai/runtime/context.py`，只讀這個 Workspace 的條目（ADR-062）
