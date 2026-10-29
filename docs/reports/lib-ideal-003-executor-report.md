# LIB-IDEAL-003 執行者報告：長文件深層理解與結構化萃取

分支：`worktree-agent-aa4e2a78c14b89d3a`（rebase 到 `origin/main` 的 `1a03fce`）。已提交，未推送。

## 設計

長文件的理解是一個衍生結果，和本質萃取一樣，狀態是 `unconfirmed`。它不寫 Knowledge、候選、Claim、Evidence 或 Self，也不讀、不改 B2。

1. **分段**：用 LIB-IDEAL-002 的 segments（`Library.segments`），依順序組成窗格，每格最多 3,500 字元。每一行標成 `[segment id · p.N · 章節] 內文`。同樣的 segments 一定組出同樣的窗格。
2. **逐格萃取（map）**：每格一次呼叫，回傳概念（最多 8 個）和主張（最多 20 個）。每個主張有引文、segment id、`modality`（asserted、hedged、conditional）、條件、`because`（同一格裡的理由）和歧義說明。
3. **彙整（consolidate）**：一次呼叫，只看每個項目的 id、類型、章節和文字，只能回傳 id：`same`、`contradictions`、`because`。它不能新增或改寫主張。
4. **本地檢查**：
   - 引文必須在指定的 segment 裡（找不到時，在同一版本的其他 segment 找，找到就改指那一段）。
   - 主張裡的每個數字必須在引文或那一段裡。
   - 通過是 SUPPORTED，不通過是 INSUFFICIENT 並保留原因，沒有引文是 INFERRED。不通過的項目不丟。
   - 每個引文都帶頁碼（PDF）、段落和章節。
5. **保留不確定**：主張的標記有 hedged、conditional、ambiguous、framed、contradicted。來源是模型回報，加上本地的中英文提示詞（例如 may、如果）。合併不會移除任何標記。矛盾的兩邊都保留，並互相指向（`contradicted_by`）。
6. **防止抹平**：
   - 數字不同的兩個主張，即使模型說 `same`，也不合併（量測時看到模型把「12 小時」和「18 小時」併成一個）。
   - 合併後保留被併入的原文（`merged [{id, text}]`），也保留它的引文。
   - 概念的定義有數字時，也加成一個主張（`from_concept`），讓彙整步驟看得到（量測時看到 Qwen 把整章的事實只放進概念定義）。
7. **可重跑**：每次呼叫的回答在下一次呼叫前寫進 `understand.jsonl`。重跑時沿用已存的回答，只送沒有回答的窗格；`force` 全部重送。某一格失敗時結果是 `partial`，重跑只問那一格，再重新彙整。
8. **跨窗格配對（第二輪）**：彙整之後，本地挑出不同窗格的主張配對，最多 40 對。
   - 一對要有至少兩個相同的內容字，或兩邊都提到同一個概念。
   - 同一個單位但數字不同、只有一邊有否定詞（not、不、沒有）、或有一邊像結論（should、因此），會排在前面。
   - 再多一次呼叫，只能回答配對 id 和關係：contradicts、because、none（because 要說哪一邊是理由）。
   - 不認得的配對 id 不算；回答裡的文字一律不保留；「數字不同不合併」的規則不變。
9. **關閉推理（第二輪）**：Qwen 的推理系列（qwen3*、qwen-plus*、qwen-flash*、qwen-turbo*）送出時帶 `enable_thinking: false`。每一筆回答和結果都記 `thinking_off`。產品的 60 秒逾時沒有改。
10. **授權**：`GET /v1/library/sources/{id}/understand` 回傳預覽和已存結果；`POST` 需要符合預覽的 consent（purpose、provider、scope = 來源 id 加 content_hash）。服務只用預覽指定的那一個（`allow_fallback=False`、`only_providers`）。

### 為什麼沒有用 Library Jobs

Library Jobs 一個工作只有一次模型呼叫（`provider_call` 只有一筆），授權預算和「送出後沒有回答就不重送」都綁在這一次呼叫上。長文件要 N+1 次呼叫。要套用，得把 job 改成多次呼叫，並重寫 grant 的用量和 recovery 規則，這是另一個設計決定。這張票先用自己的逐次存檔達成可重跑。POST 是同步的：不能中途取消，也沒有呼叫或 token 預算上限。多次呼叫的 Library Job 是 LIB-IDEAL-007（AUTO+JOBS-002），這兩項都等它。

## 改了哪些檔案

- `sai/runtime/understand.py`（新）：窗格、三個 prompt、本地檢查、彙整套用、跨窗格配對、關閉推理、存檔、預覽、consent。
- `sai/models/base.py`、`sai/models/providers/openai_compatible.py`：`ModelRequest.metadata.extra_body` 會加進送出的 payload，但不會蓋掉 model、messages 等核心欄位。
- `sai/runtime/server.py`：`/v1/library/sources/{id}/understand` 的 GET 和 POST。
- `scripts/eval_long_documents.py`（新）：覆蓋率量測。
- `tests/fixtures/long_documents/gold.yaml`、`L001_halvard_cold_brew_trial.md`（新）：金標和本票自己的長文件。
- `tests/knowledge/test_long_document_understanding.py`、`tests/knowledge/test_eval_long_documents.py`（新）：13 個測試，全部用 mock。
- `docs/reports/lib-ideal-003-measurement-2026-10-29.json`（新）：最後一次量測的完整輸出。
- 文件：SPEC 新增 `long_document_understanding` 段（版本號沒有升）、CURRENT_STATE 的 `knowledge-intake-pipeline` note、zh-TW 與 en 手冊的能力表、LOG。

## 基準集

LIB-IDEAL-001 的分支 `claude/lib-ideal-001-2b944d` 還沒有在 `origin/main`。依指示沒有合併，只用 `git show` 讀它的 `corpus.yaml` 和 `scripts/library_benchmark.py` 到 scratch。

- 量測腳本用 001 的 `render()` 產生 D081 到 D084 四份長文件的原始檔（txt、md、PDF、HTML），再照一般匯入流程切段。D083 是 PDF，所以會測到頁碼。
- 本票自己寫了 L001（英文，8,518 字元，5 章）。它有保留的主張、有條件的主張、一句有歧義的話、第 1 章與第 4 章互相矛盾的時間，和第 5 章引用第 1、2 章理由的結論。
- 金標在 `tests/fixtures/long_documents/gold.yaml`，標 `authored_by: generator`，等 Owner 抽查。
- 001 合併後，`--benchmark` 和 `--corpus` 的預設路徑就是 001 的檔案，不用再指定。001 的 harness 可以直接呼叫 `run()` 和 `score()`。

## 覆蓋率（第一輪程式，Qwen `qwen-max`）

**這些數字是在 001 基準之前量的，要用 001 的測試集重新量測。** Owner 2026-10-29 決定：003 的真模型品質量測，等 LIB-IDEAL-001 的基準報告（測試集、人工評分規則、每一題的基準錯誤）完成後再做。所以第二輪的跨窗格配對和關閉推理，沒有用真模型量測。

在隔離環境量測：SAI_ROOT 是新的暫存資料夾（只有 config 複本和空的 data），`SAI_REQUIRE_ISOLATED_ROOT=1`，所有 `*_API_KEY` 先移除，只放入 `GROQ_API_KEY` 和 `DASHSCOPE_API_KEY`。沒有開 server，也沒有用 port。暫存 config 的 Groq 與 Qwen 逾時改成 180 秒（只改暫存複本）。

| 文件 | 窗格 | 主張覆蓋 | 遺漏 | 概念 | 引文通過 | 頁碼 |
| --- | --- | --- | --- | --- | --- | --- |
| D081 港口記事（中文 txt） | 4 | 4/8 | fire、breakwater_done、unmanned、centenary | 3/4 | 68/68 | 無（非 PDF） |
| D082 烘焙手冊（md） | 6 | 10/10 | 無 | 3/3 | 93/106 | 無 |
| D083 理財指南（PDF） | 5 | 9/9 | 無 | 2/2 | 69/69 | 69/69 |
| D084 跑步計畫（中英 HTML） | 3 | 8/8 | 無 | 3/3 | 56/56 | 無 |
| L001 冷萃試驗（md） | 4 | 6/8 | steep_18（只在概念定義裡）、keeps | 2/2 | 62/62 | 無 |
| **合計** | 22 | **37/43（86%）** | 6 | **13/14** | **348/361（96%）** | 69/69 |

不確定與跨章節：

| 項目 | 結果 |
| --- | --- |
| 保留與條件標記（金標 5 個） | 4/5。漏掉 L001 Mara 那句的歧義 |
| 文件內矛盾（L001 的 18 小時與 12 小時） | 0/1。這次 18 小時只出現在概念定義，沒有變成可比對的主張 |
| 跨章節理由（金標 3 條） | 0/3。前一版程式的一次量測有 1/3 |

成本與時間（最後一次）：27 次呼叫，輸入 54,422 tokens，輸出 37,949 tokens，模型時間合計 664 秒（平均每次約 25 秒），每份文件 1.5 到 3 分鐘。Sai 沒有 qwen-max 的價目表；以 USD 1.6／6.4 每百萬 tokens（輸入／輸出）估算，約 USD 0.33。這個單價是我記得的國際區牌價，沒有查證。本票全部量測（含失敗與調整中的回合）大約用了 qwen-max 5 次完整量測，估計 USD 2 以下。

同一模型重跑，數字會變：qwen-max 在不同版本的程式上跑了 4 次，主張覆蓋是 38、31、29、37（共 43）。D081 有一次是 8/8，最後一次是 4/8。所以單次數字只是參考。

## 其他模型的結果

- **Groq `openai/gpt-oss-120b`**：這個組織 on_demand 等級的每日 token 額度已用完，一次都沒有回答。
- **Groq `openai/gpt-oss-20b`**：只完成 L001（舊版程式，窗格 3,500 字元）：主張 8/8、標記 2/3，但每分鐘 token 上限讓彙整一直失敗，結果是 partial。之後全部文件的量測一直被限流，停掉了。tokens：輸入 7,360，輸出 18,372（推理 token 佔很多，有 2 次被截斷），以 001 的牌價約 USD 0.006。
- **Groq `qwen/qwen3.8-27b`**：`max_tokens` 超過它每分鐘輸出上限（Request too large），只回答過 1 格。
- **Qwen `qwen-plus`、`qwen-plus-latest`**：額度用完（QUOTA_EXHAUSTED），依 Owner 指示換下一個模型。
- **Qwen `qwen3.5-plus-2026-02-15`、`qwen3.8-max`**：是推理模型。一格要 140 秒以上（推理 6,000 tokens 以上），超過產品設定的 60 秒逾時；暫存 config 改成 180 秒後，`qwen3.8-max` 仍然逾時。
- **Qwen `qwen-turbo`**：限流。`qwen-flash`：單格 21 秒可用，沒有做完整量測。

## 量測時發現並修正的問題

1. 模型把數字不同的兩個主張併成一個，矛盾因此消失。現在數字不同就不合併。
2. 合併後被併入的文字消失。現在保留在 `merged`。
3. 數字規則太嚴：模型的引文常常不含那一行的年份。現在數字在引文或該段即可。引文通過率從 37%（133/364）升到 96%。
4. 模型把整章的事實只放進概念定義。現在有數字的定義也算主張，prompt 也說明概念和主張的差別。
5. 一格 6,000 字元時，Qwen 會逾時，Groq 會超過每分鐘上限。改成 3,500 字元、每次最多 4,000 tokens。

## 測試

全部用 mock。

- 新測試：`tests/knowledge/test_long_document_understanding.py`（11 個）、`tests/knowledge/test_eval_long_documents.py`（2 個）：`13 passed`。內容包括：
  - 每個 segment 只在一個窗格裡、順序不變；
  - 引文、頁碼、章節；
  - 矛盾兩邊都保留，而且數字不同的 `same` 不合併；
  - 保留與條件標記；
  - 跨章節理由；
  - 重跑只送失敗的窗格、沒變就不送、`force` 全送（含彙整與配對）；
  - 假引文是 INSUFFICIENT，注入文字不能讓它通過；
  - 只寫 `understand.jsonl`；
  - PDF 頁碼；
  - consent、409、404 和 HTTP 路由；
  - 第二輪：固定文件上，mock 對一組矛盾配對回答 contradicts、對一組跨章節配對回答 because。兩者都進到結果（`contradicted_by`、`because`、`cross_chapter`），引文仍是原來的段落；回答裡的文字沒有進到結果，不認得的配對 id 被忽略，所有主張文字都是原文；
  - 第二輪：配對只跨窗格、沒有共同主題不配、同單位不同數字排第一；
  - 第二輪：推理系列送出 `enable_thinking: false`，`qwen-max` 和 Groq 不送；`extra_body` 不會蓋掉 `model`。
- `python -m pytest -q`（第二輪最後的程式）：`3428 passed, 1 skipped in 968.06s (0:16:08)`。
- `ui/node_modules` 是協調者加的 junction，沒有刪、沒有改名，也沒有安裝東西進去。vite 和 vitest 透過 scratch 裡的 wrapper config 跑，cacheDir 和 outDir 都在 scratch：
  - `npx vitest run --dir src`：`Test Files  39 passed (39)`、`Tests  229 passed (229)`
  - `tsc -p tsconfig.app.json --noEmit` 和 `tsc -p tsconfig.node.json --noEmit`（buildinfo 放在 scratch）：都是 exit 0
  - `vite build`：`✓ built in 901ms`
- `python scripts/validate_docs.py`：`validate_docs: PASS`。
- Docs/Roadmap impact check：SPEC、CURRENT_STATE、兩份手冊能力表和 LOG 已更新。`ROADMAP.yaml` 是受保護路徑，沒有改；LIB-IDEAL 系列的進度由首席架構師更新。

## 金鑰怎麼進到隔離環境

provider 從 process 環境或 `SAI_ROOT/.env.local` 讀金鑰（`sai/models/secrets.py`）。金鑰不在 `data/`。`--sandbox` 會清掉所有金鑰並封鎖網路（ADR-069），所以不能用 sandbox 量真模型；這和 001 的 harness 相同。量測腳本用 `--env-file` 讀 Owner 主 checkout 的 `.env.local`（只讀，不改），只取兩個金鑰放進子程序的環境。金鑰沒有寫進任何檔案或 log；輸出已檢查沒有金鑰字樣。

## 沒做什麼

- 沒有畫面。結果只能從 API 取得。
- 不是 Library Job：不能中途取消，也沒有預算上限。這兩項等 LIB-IDEAL-007。
- 第二輪的跨窗格配對和關閉推理，沒有用真模型量測（等 001 基準）。
- 沒有「把某一項提為候選」的按鈕。Owner 要確認，得透過既有的知識治理流程。
- 沒有跨文件彙整，也沒有 OCR。
- sandbox 的 demo provider 沒有這個 prompt 的回答。
- 沒有呼叫 001 的 HTTP harness；量測在同一個 process 裡呼叫 `extract()`。
- 沒有改產品的 provider 逾時。

## 要人決定什麼

協調者第二輪已決定：推理模型關閉推理、不改 60 秒逾時；多次呼叫的 Library Job 交給 LIB-IDEAL-007；加上跨窗格配對；真模型量測等 001 基準。

1. 等 001 基準完成後，用 001 的測試集和評分規則重新量測。協調者給的目標（qwen-max 或下一個可用的非推理模型，3 次的中位數）：文件內矛盾至少 1/1、跨章節理由至少 2/3、主張覆蓋至少 80%、引文通過至少 95%。
2. SPEC 版本號照 `spec_change_policy` 維持不變，`long_document_understanding` 段待首席架構師審核。
