# KNOWLEDGE-MERGE-001 執行者報告

分支：`knowledge-merge-001`（自 `main` 的 `80495d3` 開出）。這張票單獨一個 commit，不推送。

## 做了什麼

措辭不同、指同一件事的概念，在建立時用確定性同義鍵認成同一個。鍵是 NFKC、小寫、簡繁對照、去掉標點與空白，再加上一張明確的同義表（人工智慧／人工智能／AI，定價／价格／pricing）。沒有叫模型。

已經分裂的不會自動合併。`suggest_merges` 只列出同鍵的 id。人在知識檢視器選「合併到…」，`POST /v1/knowledge/merge` 收到 `{keep, drop}`。

- 新檔 `sai/knowledge/concept_key.py`。
- `sai/cognition/candidates.py`：新的 CONCEPT 若同義鍵已存在、而且措辭不同，就強化那一筆（別名、來源引用、`synonym_hits`），不另建 id。同一措辭的另一次抽取仍是另一筆（既有的同一個 run 才去重）。`merge` 把 drop 的別名與引用數併進 keep，並在 drop 寫上 `merged_into`。`resolve` 之後查 drop 會得到 keep。
- `sai/knowledge/workspace_store.py`：`merge_concepts` 把 drop 的 aliases、source_refs、claim_refs、domains 與引用數併進 keep，領域歸屬抄到 keep，並追加 `merges.jsonl`。重新載入後導向還在。
- `sai/runtime/server.py`：`POST /v1/knowledge/merge`。候選 id 走候選儲存，否則走已啟用的概念。
- `sai/runtime/growth_service.py`：宇宙列表略過 `merged_into`；查一筆時跟著導向走。
- `KnowledgeInspector.tsx` 用既有 Listbox 顯示「合併到…」。合併後 `merged_into` 的那筆不再進地圖，列表少一個。
- 測試：`tests/knowledge/test_concept_key.py`、`tests/knowledge/test_merge.py`，以及知識索引的一則 vitest。

`CURRENT_STATE` 的 `knowledge-candidates` note 補了一句。沒有新增 system 鍵。

## 沒做什麼

- 沒有用模型判斷同義。
- 沒有自動合併已經存在的分裂，只提供建議清單與合併動作。
- 簡繁表是這個專案的對照，不是全字庫。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有停、也沒有重開 8787。

## 要人決定什麼

`knowledge-candidates` 仍是既有那一列。若合併要獨立的狀態列，要由架構側補 ROADMAP 的 `state_key`。

同義表目前只有兩組。要加哪些說法，要人定，不該由模型補。

同一句話在另一次抽取裡仍是兩筆候選。若希望連同一措辭的跨次抽取也併成一筆，要另定，因為那會改掉「只在同一個 run 裡去重」的既有行為。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q`：3194 passed，1 skipped，1078.38s。第一次全量有一筆失敗：同一措辭「Cash Flow」在另一個 run 被同義鍵併掉，和「只在同一個 run 裡去重」衝突。已改成措辭不同才強化，並重跑全量通過。
- `npx vitest run --dir src`（ui）：35 files，197 passed。
- `npx vite build`（ui）：成功，12.68s。既有的 500 kB chunk 警告還在。
