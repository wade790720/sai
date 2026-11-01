# INGEST-CLEAN-001 執行報告

- 分支：`feat/ingest-clean-001`（從 `main` 884c217d）
- Notion 工單：INGEST-CLEAN-001（P1、Knowledge、里程碑「RESET-ZERO 之前」）
- 不呼叫模型。測試只用暫存目錄，沒有碰真的 `data/`，沒有動 :8787 的 runtime。

## 做了什麼

### 1. 簡繁摺疊（只用於比對）

- 新增 `sai/text_fold.py` 的 `fold_script()`：用 OpenCC 的字表（`TSCharacters.txt`，每個繁體字取第一個簡體字）把繁體轉成簡體。只做字對字，不做詞組規則。
- 新的依賴：`opencc-python-reimplemented>=0.1.7`（純 Python，只用它的字表檔），已加進 `requirements.txt` 與 `pyproject.toml`。
- 用同一步的地方：
  - `lexical_bridge.tokenize`（所以 `scoring_tokens`、`core_tokens` 也是）。KnowledgeRetriever、Candidate Recall、Learning、Personal Context、Skills、Excerpts、Domain formation 都經過它，文件與查詢兩邊一樣。
  - `expand_tokens`、`detect_category_hints`、`has_knowledge_seeking_intent` 的中文詞表也先摺疊。
  - KnowledgeRetriever 的片語加分，以及它自己的中文虛詞表（什麼、我們……）。
  - Library 的直接搜尋（`Library.list_sources` 的子字串比對）。
  - `concept_key.normalize`：原本 120 組的繁簡對照表換成同一份 OpenCC 字表。
- 原文、引文、片段、hash、畫面上的標題都不變。引文驗證（`check_support`）沒有改，仍然要原文。

### 2. 匯入時清除樣板

- `sai/knowledge/ingestion/normalize.py` 的 `strip_boilerplate()`，在 `pipeline.run_ingestion` 正規化之前執行。
- 網頁剪輯（md／html／txt）：從頭與尾往內讀，每一行都是網站外框（導覽列「A | B | C」、只有連結的行、短行裡有版權、登入、訂閱、分享、上一篇、隱私權等字）才刪；遇到第一行正文就停。中間的文字一定不刪。
- PDF：每頁的頭尾三行內，同一行（數字不計）出現在一半以上的頁面（至少 3 頁）就是頁首頁尾；頁碼格式（`12`、`- 12 -`、`Page 3 of 9`、`第 3 頁`）且數字不超過頁數加 10 也刪。頁碼對照表重新計算，頁碼仍然對得上。
- 安全上限：要刪的行超過全部非空行的一半，就整份不刪，並在 warnings 寫原因。
- 紀錄：每一行刪掉的內容寫在 run 資料夾的 `boilerplate.json`；`manifest.json` 有數量、原因與最多 10 個樣本。
- `NORMALIZATION_VERSION` 改成 `normalize.v2`。切段規則沒變，`segment.v1` 不動。

### 3. 亂碼／OCR 品質檢查

- `sai/knowledge/ingestion/quality.py` 的 `text_quality()`（quality.v1），每個來源一個結果：U+FFFD 比例、UTF-8 被當 Big5 讀出的罕用字比例、UTF-8 被當 Latin-1 讀出的「Ã©」「â€」、控制字元、文字比例、OCR 每字加空格（「一 個 人」）、英文拆成單字母。任何一項超過門檻就是低品質。
- 結果寫在 run（`text_quality`）、`manifest.json`、來源 `metadata.text_quality`（`{low_quality, flags}`）。
- Library 的來源列表與來源頁多一個 `text_quality` 欄位（舊來源是 `null`）。
- collection 的批次啟用（`/activate` 與 `/release`）不啟用低品質來源，回應多一個 `held` 清單（path、run_id、原因、flags）。Owner 仍可用單份啟用 `POST /v1/knowledge/{run_id}/activate` 刻意啟用。

## 沒做什麼

- 沒有改 UI：Library 畫面還沒顯示 `text_quality`，匯入卡也還沒顯示 `held`。資料已在 API 上。
- 沒有修亂碼，也沒有自動去掉 OCR 空格；只標記。
- 沒有改 SPEC（見「需要決定」）。
- 沒有用真資料量測。真資料要等 RESET-ZERO-001 重新匯入。
- 沒有碰 `sai/models/**`，也沒有接手 CHAT-LIBRARY-CITE-001。

## 需要決定

1. **SPEC 用語**：SPEC 的 Knowledge retrieval 段寫「CJK bigrams unchanged」（LIVING-004R 的說明）。現在的二字組是摺疊後的文字算的；原文、引文、id 仍然不變。要不要在 SPEC 加一句「比對前先繁轉簡（INGEST-CLEAN-001）」？我沒有自己改 SPEC。
2. **重複概念量測會變**：`concept_key` 現在用完整字表，繁簡寫法不同的同一個標題會被當成同一個概念（例如 應收帳款周轉／应收帐款周转；定價／定价 原本就會）。`scripts/v1_5_acceptance_prep.py` 的重複率因此可能上升，這是量測方式變了，不是資料變差。
3. **UI 顯示**：要不要另開票，在 Library 來源列標出「文字可能是亂碼」，並在匯入卡列出被保留的檔案？
4. **CHAT-LIBRARY-CITE-001**：聊天 0 引用有一部分可能是簡繁不同造成的檢索落空；這次修正可能讓部分引用出現，但我沒有用真資料量測，不能下結論。

## 重建

沒有依賴 token 的儲存索引。所有比對都在查詢時重算，不用重建。`synonym_key`（候選的 metadata）是寫入時記下的，沒有程式讀它。已匯入來源的 `normalized.txt` 不會自動重清，重新匯入（RESET-ZERO-001）時才會套用 normalize.v2。

## 四項檢查

| 檢查 | 結果 | 來源 |
|------|------|------|
| `python scripts/validate_docs.py` | PASS | 執行者 |
| `pytest -q -m quick` | 501 passed, 2 failed, 1 skipped | 執行者的開發者執行（不是完整套件） |
| 相關套件 `tests/knowledge` 與檢索、學習、回想等 | 1214 passed（修正版本字串後） | 執行者 |
| 本票測試 `tests/knowledge/test_ingest_clean_001.py` | 13 passed | 執行者 |
| `npx vitest run --dir src`（ui） | 46 files, 259 passed | 執行者 |
| `npx vite build`（ui） | built | 執行者 |

兩個失敗是 `tests/test_dev_docs_portal_roadmap.py` 的 `test_built_but_not_accepted_is_never_shipped` 與 `test_every_node_serves_a_goal_and_says_why`。在乾淨的 `origin/main`（884c217d）上也一樣失敗，與本票無關（本票沒有動 ROADMAP.yaml）。完整套件 `pytest -q -n 4 --dist loadgroup` 留給獨立驗證者。

## 測試指引

頁面：`docs/handbook/05-tester/` 裡的圖書館與匯入頁。只用測試資料，不要用付費模型，不要匯入真的個人資料。

1. 簡繁互找
   - 匯入一份繁體 `.md`（內文有「定價策略」），啟用。
   - 在 **圖書館** 搜尋框輸入簡體「定价」。
   - 預期：找到這份來源，標題仍顯示繁體。
   - 反過來：匯入簡體文件（「现金流」），搜尋「現金流」也找得到。
   - 在聊天問「产品定价策略是什么」，預期回答引用那份繁體來源。
2. 網頁剪輯清除
   - 匯入一份 `.md`，開頭是「Home | Blog | About」，結尾是「© 2026 版權所有」。
   - 打開來源頁的摘要。
   - 預期：看不到導覽列與版權行，正文都在。
3. 亂碼標記
   - 匯入一份 UTF-8 文字被當 Big5 存的亂碼檔，與一份正常檔，放在同一個資料夾。
   - 按 **確認分流** 後啟用整個資料夾。
   - 預期：正常檔啟用；亂碼檔沒有啟用，API 回應的 `held` 列出它（畫面目前還不顯示）。
   - 不要做：不要用單份啟用去測這一步，單份啟用是 Owner 刻意啟用的路，會成功。
