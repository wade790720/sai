# SEMANTIC-EXTRACTION-002 執行者報告

分支：`semantic-extraction-002`（自 `source-alias-ui-001` 的 `ce928a0` 開出）。這張票單獨一個 commit，不推送。

## 做了什麼

啟動一份來源之後，抽出來的引文必須能在對應段落裡找到。對不上的那一筆不落地，並計數。比對只去掉空白和標點。

- `grounding.quote_in_segment`：給了這次真正產生的段落 id，就只在那一段找；模型填的假 id 不當成段落。找不到就回傳否，函式本身不丟棄。
- `growth_engine`：來源啟動時，有引文但對不上就丟棄，`quotes_discarded` 加一。這個數字在 growth outcome 的摘要，也在寫入的 growth event metadata。
- 沒有引文的既有來源啟動路徑維持原樣。對話裡的引文仍走原本的降級，不在這裡丟。
- 既有的 B2 旗標打開時，對不上原文的引文以前會降成推論並留下。現在這類引文被丟棄。引文在原文裡、但數字對不上的情況，仍走原來的降級。
- 測試：故意寫錯的引文、以及引文不在它點名的那一段，都被丟掉；多一個逗號的同一句留下。`to_dict()["quotes_discarded"]` 是 2。

`CURRENT_STATE` 的 `knowledge-semantic-extraction` note 補了一句。狀態仍是 not-implemented。沒有新增 system 鍵。

## 沒做什麼

- 沒有做超過標點與空白的模糊比對。
- 沒有請模型再確認。
- 沒有改抽取 prompt。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有停、也沒有重開 8787。

## 要人決定什麼

沒有引文的候選仍然會落地。這張票只丟「寫了引文但對不上」的。若沒有引文也要丟，會改到既有的來源啟動測試（來源引用仍要留在候選上）。要人定。

計數在 growth outcome 與 growth event，不在對話的 `SaiCore.run_summary`。若要出現在那份摘要，要人定。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q`：1 failed、3196 passed、1 skipped、1303.76s。失敗是 `test_late_model_result_changes_nothing[answer]` 的 `done.wait(5)` 逾時。單獨重跑該案例通過（1.66s）。引文測試在全量裡是通過的。
- `npx vitest run --dir src`（ui）：35 files，197 passed。這張票沒有改畫面。
- `npx vite build`（ui）：成功，14.56s。既有的 500 kB chunk 警告還在。
