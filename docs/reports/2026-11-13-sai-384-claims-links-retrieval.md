# SAI-384 主張、概念與連結的取回設計

本單設計一條取回流程，並只量「取回階段」。不產生回答，不呼叫生成模型。

本報告分兩次提交。第 1 到 6 節在任何向量呼叫之前提交（見提交時間）。第 7 節以後是結果。

## 1. 為什麼是一條路

- SAI-403：回答時沿連結走有效。B 到 E 的區域數中位數 2.2 到 3.0。
- SAI-403：現行對話召回在 15 題全部帶進 0 條筆記。
- SAI-401：中文的字面召回不能再放寬。一個詞在不同句子裡意思不同（輪胎的壓力、銀行的帳戶）。短的中文問題要靠語意召回。
- 主張（claims）現在完全不進對話（`docs/source/spec/claims.yaml` 的 `not_done`）。

所以概念、主張與連結應該用同一條路取回，不是三條。

## 2. 取回流程

```
問題
 → ① 語意召回：概念與主張的種子
 → ② 沿連結走一到兩步
 → ③ 把主張接到走到的概念上
 → ④ 狀態閘門
 → ⑤ 證據
 → ⑥ 來源版本驗證
 → 取回結果（交給回答；本單到此為止）
```

### 2.1 每一步

| 步驟 | 讀哪些資料 | 用哪個既有元件 | 輸出 |
| --- | --- | --- | --- |
| ① 語意召回 | 問題；每個概念的「名稱：說明 原文」；每個主張的目前文字 | 向量：`sai.models.embedding.from_router`（`text-embedding-v4`，512 維）。概念文字與 `eval_cross_region_links.concept_text` 相同 | 種子：餘弦分數 ≥ 門檻的前 4 個（概念與主張一起排） |
| ② 沿連結走 | 候選庫的 `RELATION` 列（兩端都有原文段落的才走） | `eval_cross_region_links.walk_notes`（SAI-392 的參考寫法），一到兩步，最多 12 條 | 概念筆記與連結筆記 |
| ③ 接主張 | 主張庫：證據段落與走到的概念的原文段落相同 | `ClaimStore` 的讀取形狀（`EvidenceView`）；主張的區域依 ADR-126 由證據來源推出 | 主張筆記，最多 6 條 |
| ④ 狀態閘門 | 主張的 `status`、`review`；連結的 `status`；證據來源的種類 | 本單新寫的純函式（第 3 節） | 每條筆記一個 `role`（證據或線索）與 `stance`；被擋下的放進 `excluded` 並寫原因 |
| ⑤ 證據 | 概念的原文、主張的證據引文 | `sai.cognition.grounding.segment_id_for_quote`（與成長的原文檢查同一個折疊規則） | 證據列：來源、段落、引文、獨立性鍵 |
| ⑥ 版本驗證 | 證據的 `source_rev`；圖書館的來源與修訂鏈 | `sai.knowledge.claims.derive_source_check`（SAI-388） | 每條證據的 `source_check {state, reason}` |

### 2.2 輸出的資料形狀

```yaml
question: 比賽前很緊張，怎麼調整心態？
seeds: [{ref, kind: concept|claim, cosine}]
notes:
  - kind: concept | claim | link
    ref: 概念、主張或連結的 id
    role: evidence | clue          # 連結永遠是 clue
    stance: unconfirmed | owner_adopted | disputed   # 只有主張有
    text: 給回答看的一行
    regions: [stoic]
    evidence:                       # role 是 clue 時為空
      - {source_id, passage, quote, independence_key, origin, source_check: {state, reason}}
    counters: [{source_id, passage, quote}]   # 只有 disputed
excluded: [{ref, reason}]           # rejected、withdrawn_source、hypothesis_as_evidence ...
regions: [psych, stoic]             # 證據筆記的區域
```

回答只能把 `role: evidence` 的筆記當依據。`clue` 只告訴回答「可以往哪裡想」。

## 3. 狀態規則

每一條都有單元測試（`tests/test_sai_384_retrieval.py`）。

1. **已確認的主張不等於真。** `confirmed` 的 `stance` 是 `owner_adopted`，不是「真」。輸出裡沒有任何「真」或「已驗證」的欄位。
2. **有爭議的主張要把矛盾帶給回答。** `confirmed` 且 `review = disputed` 的主張，`stance` 是 `disputed`，`counters` 帶著反方引文。反方引文不能被丟掉。
3. **候選不冒充已確認。** `candidate` 的主張與所有概念（都是 `CANDIDATE`）的 `stance` 是 `unconfirmed`。
4. **被拒絕或撤下來源的主張不作正向結論。** `rejected`、`retired`、`archived` 的主張不進 `notes`，放進 `excluded`。撤下的來源不在圖書館裡，它的證據被拿掉；拿掉後沒有支持證據的主張也放進 `excluded`（原因 `withdrawn_source`）。概念同理：原文來自撤下來源的概念不當證據。
5. **假設的連結只能當線索。** `HYPOTHESIZED` 的連結 `role` 一律是 `clue`，沒有 `evidence`。它可以帶路走到另一個概念，但那個概念要靠自己的原文當證據。
6. **Sai 自己的提煉稿不是獨立來源。** 來源種類是 `refined` 的證據保留給回答看，但 `independence_key` 為空，不增加獨立來源數，也不增加區域。只有提煉稿支持的主張放進 `excluded`（原因 `sai_refined_only`）。

`source_check` 是 `needs_review` 或 `unknown` 時，證據照樣帶進，並帶著狀態（SAI-388：`needs_review` 的證據仍然計數）。是否要在回答裡說「來源已改版，待複核」，留給回答階段。

## 4. 與正式程式的關係

- **本單不改正式程式。** 對話召回（`candidate_recall.retrieve_candidates`）、回答路由與主張的寫入契約都不動。harness 只讀。
- **正式功能會接在哪裡：** `ContextAssembler.build` 裡 `self.growth.recall(request.input)` 那一段（候選知識區塊）。圖書館來源仍走混合檢索（CHAT-KNOWLEDGE-ALWAYS-001、ADR-110），本設計不重做。
- **規格衝突要先處理。** `claims.yaml` 寫明「Chat never reads claims」（ADR-057、ADR-064、ADR-110）。若做正式功能，要 Owner 先決定讓主張進對話，並改 SPEC 與 ADR。本單只量，不改。
- **隱私：** 只讀圖書館範圍的主張（`scope=library`）。個人脈絡的主張（`personal_context`）不進這條路。個人脈絡仍走原本的選擇器。
- **字面召回保留為備援。** 沒有向量供應者、或 Library 授權不允許時，退回 `retrieve_candidates`，與混合檢索的做法相同。

## 5. 實驗設計（事先登記）

### 5.1 資料

- 語料：`tests/fixtures/cross_region/corpus.yaml`（SAI-392，不改）。
- 概念與連結：SAI-403 已存的圖，`docs/reports/2026-11-12-sai-403/` 的執行檔。不重新成長，所以不需要生成模型。
  - **主要**：`candidate-r1`、`candidate-r2`、`candidate-r3`（做法 B，成長加連結比對，SAI-403 最好的做法）。
  - **次要（只報告，不判定）**：`baseline-r1`、`baseline-r2`、`baseline-r3`（今天的成長只寫的連結）。
- 主張：MOCK。語料沒有主張庫。每個段落一個主張，文字是段落第一句，證據是那個段落。狀態的變化寫在 `tests/fixtures/cross_region/retrieval.yaml`。
- 相關段落（每題 3 到 7 段）與 17 個不相關問題：同一個檔案，在任何向量呼叫之前寫下。

### 5.2 做法

| 代號 | 名稱 | 做法 |
| --- | --- | --- |
| A | `chat_recall` | 現行對話召回。把圖寫進一個暫存的候選庫，呼叫 `retrieve_candidates`（字面，`MIN_SCORE = 2`，最多 4 個）。不讀主張（現行規格）。 |
| B | `semantic_walk` | 第 2 節的流程，種子門檻：餘弦 ≥ **0.45**。 |
| C | `semantic_walk_strict` | 同 B，種子門檻：餘弦 ≥ **0.55**。 |

共同參數：種子最多 4 個（與現行召回的上限相同），走 2 步，概念加連結最多 12 條（與 SAI-403 相同），主張最多 6 條。

兩個門檻不是量出來的。之前沒有 `text-embedding-v4` 在本語料的餘弦分布。每次執行會存下每題對每個概念與主張的餘弦，供之後重新決定門檻；那是事後分析，不用來判定。

### 5.3 每次執行

一次執行 = 一張圖 × 三種做法 × 5 題相關問題 + 17 題不相關問題。每次執行重新呼叫向量（不跨執行快取）。主要的 3 張圖 = 3 次執行。

### 5.4 量什麼

每題算出下列數字，再取 5 題的平均（不相關問題另計）：

1. **相關段落找回率**：證據筆記涵蓋的相關段落 ÷ 該題的相關段落。另外分開報告概念的找回率與主張的找回率。
2. **證據指向正確段落**：每條證據的引文用 `segment_id_for_quote` 找到的段落，等於它宣稱的段落的比例。
3. **證據的相關比例**：證據指向的段落裡，屬於該題相關段落的比例。沒有證據的題目不計入平均。
4. **跨區域數**：證據筆記的區域數。平均，與 ≥ 2 區域的題數。
5. **不相關問題帶進筆記的題數**（17 題中）。
6. **閘門違規數**：違反第 3 節任一條規則的筆記數（自我檢查）。

### 5.5 門檻

一種做法通過，條件是 3 次執行的**中位數**全部達標：

| 項目 | 門檻 |
| --- | --- |
| 相關段落找回率 | ≥ 0.50，且高於 A 的中位數 |
| 證據指向正確段落 | = 1.00 |
| 證據的相關比例 | ≥ 0.50 |
| 跨區域數 | 平均 ≥ 2.0，且 ≥ 2 區域的題數 ≥ 4 |
| 不相關問題帶進筆記 | ≤ 1 題（17 題中） |
| 閘門違規 | 0 |

- 完整執行不到 3 次的做法不下結論，標為「受阻」。
- **Go**：B 或 C 至少一種通過。兩種都過時，取不相關問題帶進筆記較少的；相同時取找回率較高的。
- **No-Go**：B、C 都沒有通過。報告卡在哪一項。

A 不需要通過，它是對照。

### 5.6 額度

- 只用 Qwen 免費額度的 `text-embedding-v4`。不呼叫任何生成模型，不呼叫重排。
- 開跑前先用一句短文字試一次，記下結果。
- 每次執行約 90 段文字（概念約 30、主張 36、問題 22），每批 10 段，約 10 次呼叫。6 次執行約 60 次呼叫。
- 回 `QUOTA_EXHAUSTED` 或 HTTP 4xx 的額度錯誤就停，提交已完成的部分，寫下停在哪裡，Notion 標為 Blocked。

### 5.7 本單不量的事

- 回答的品質、回答引用的區域數、回答是否說出矛盾。Qwen 的生成模型免費額度已用完（SAI-409）。
- 真實資料（SAI-301）。

## 6. 執行方式

```
python scripts/eval_claims_links_retrieval.py probe --env-file <dotenv> --out <dir>
python scripts/eval_claims_links_retrieval.py run --graph candidate-r1 --env-file <dotenv> --out <dir>
python scripts/eval_claims_links_retrieval.py score --out <dir>
```

`run` 在暫存的 `SAI_ROOT` 裡執行，不碰 `data/`。金鑰只讀進行程的環境變數。
