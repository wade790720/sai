# SEMANTIC-EXTRACTION-001 執行者報告

分支：`semantic-extraction-001`（自 `knowledge-merge-001` 的 `f8841a1` 開出）。這張票單獨一個 commit，不推送。

## 做了什麼

抽取用 mock provider 回一份固定結果。同一概念的兩種寫法（定價／定价）只留下一個候選，出處的 `segment_id` 是這份來源真正分出來的段落。模型若填一個不存在的段落 id，不會被採用；引文對得上哪一段，就記哪一段。

- `segment.py`：同一份正規化文字再分段，id 仍是 `segment.0001` 起算，不會漂。沒有改成內容雜湊，因為兩份來源都有 `segment.0001` 是檢索要能分辨的既有情況。
- `grounding.py`：`segment_id_for_quote` 只找出引文所在的段落。這張票不因為引文失敗而丟棄。
- `growth_engine.py`：寫候選時把對得上的段落 id 放進出處。沒有改抽取 prompt。
- `CognitiveProvenance` 多了可空的 `segment_id`。
- 測試：`tests/knowledge/test_extraction_resolution.py`。既有的分段斷言改成同一套 id 函式。

`CURRENT_STATE` 的 `knowledge-semantic-extraction` note 補了一句。狀態仍是 not-implemented。沒有新增 system 鍵。

## 沒做什麼

- 沒有改 prompt 的寫法。
- 沒有做引文驗證與丟棄計數。那是下一張票。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有停、也沒有重開 8787。

## 要人決定什麼

`knowledge-semantic-extraction` 的狀態仍是 not-implemented。這張票只做「對上既有概念」和「段落級出處」，K-003B 整體還沒做完。若要改狀態，要人定。

若希望前面插入一段時，後面的段落 id 不要改，那要改掉「兩份來源都從 segment.0001 起算」的檢索前提。這張票沒有改。

## 四項檢查

- `python scripts/validate_docs.py`：PASS（commit 前那一次）。
- `pytest -q`：3195 passed，1 skipped，1363.64s。先前一次全量失敗是因為段落 id 改成雜湊後，兩份來源不再都有 `segment.0001`；已改回序號並重跑通過。
- `npx vitest run --dir src`（ui）：35 files，197 passed。這張票沒有改畫面。
- `npx vite build`（ui）：成功，14.27s。既有的 500 kB chunk 警告還在。
