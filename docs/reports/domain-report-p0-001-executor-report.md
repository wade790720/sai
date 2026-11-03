# DOMAIN-REPORT-P0-001 PR1 執行報告

- 日期：2026-11-03
- 分支：`claude/domain-report-p0-001`
- 範圍：PR1（後端五階段、API、測試、真實執行）。PR2（領域頁 UI）尚未開始。
- 決策：ADR-096；SPEC 0.28 新增 `domain_report` 一節。

## 做了什麼

1. **五階段管線**：新檔 `sai/knowledge/domain_report.py`。
   - 問題：使用者給的問題，或 Sai 提議 3～5 題並選一題，附理由。
   - Phase 1：兩個不同供應商各跑 Path A、B、C，共 6 次獨立呼叫。prompt 只有領域名稱和問題，6 份都存好才合併。
   - Phase 2：沿用既有搜尋 Gateway 和預算，最多 25 次搜尋。支持與反證查近 12 個月，名稱是否存在不限年份。先查核引文，再由**第二個供應商重新判斷每段引文**；兩個模型意見不同時，該引文不算證據。
   - Phase 3：只用 Library 的原始片段（L#），保留 source_id 和 segment_id。Sai 衍生的內容只列出，不算證據。
   - Phase 4：用固定規則判定，不讓模型投票，也不寫信心數字。
   - Phase 5：繁中文章。文章只能引用支持或反駁該主張的來源。程式另外附主張表、被引用的來源清單和研究設定。
2. **背景 job**：在 LibraryJobs 加 `domain_report` 種類，共用 grant、取消、重試和重啟恢復。每個模型步驟都存 checkpoint；重試只重送沒有答案的步驟。
3. **模型挑選**：Jev 對設定頁已開的所有模型排名一次，存在 `model_rank.json`，新增供應商時才重排。前兩名必須來自不同供應商。冷卻中或額度用完的模型不選。
4. **API**：
   - `POST /v1/domain-reports/preview`
   - `GET /v1/domain-reports[?domain_id]`
   - `GET /v1/domain-reports/{id}`
   - `GET /v1/domain-reports/jobs/{job_id}/artifacts`
   - 啟動用既有的 `POST /v1/library/grants`（purpose `domain_report`）和 `POST /v1/library/jobs`。
5. **小改動**：
   - `ReadSource` 加 `published_at`。
   - Tavily 加可選的 `time_range` 參數。
   - `domain_report` 的模型呼叫至少給 300 秒（設定 `domain_report_call_timeout_seconds`）。

## 真實執行（隔離 scratch root，port 8791，不碰 8787 和真實 `data/`）

題目：領域「行銷」，問題「一人公司如何系統化經營 Skool，達到 MRR 30k 美元以上？」。知識庫裡沒有 Skool 領域，所以用最接近的既有領域。

| 次數 | job | 結果 | 原因與處理 |
|---|---|---|---|
| 1 | ljob_dbbcafbcb8c0 | FAILED | kimi-k3 額度用完，而 kimi 鏈只有一個模型。照實失敗。修正：挑模型時跳過冷卻或額度用完的模型。 |
| 2 | ljob_349eff687045 | v1 | phase5 要求 9,000 output tokens，超過 qwen-max 上限 8,192，回 INVALID_REQUEST。改成 8,000 後用 Retry，只重送 phase5。 |
| 3 | ljob_20f09a0f0684 | v2 | phase5 逾時，加了 300 秒下限後 Retry。抽查發現 C6 的 S21 錯引（遊戲人口統計被當成支持證據）。 |
| 4 | ljob_c55224f1d742 | **v3** | 加了第二模型交叉判斷。362 秒、16 次模型呼叫、18 次搜尋，上限估算約 US$1.55。1 條有證據支持、11 條未查證。 |

報告全文：[domain-report-p0-001-skool-real-run-2026-11-03.md](domain-report-p0-001-skool-real-run-2026-11-03.md)。

模型：Jev 選了 qwen-max 和 cerebras gpt-oss-120b。Anthropic、OpenAI、Gemini 在設定頁沒有開，所以不在候選裡。Jev 把舊的 qwen-max（0.59）排在 qwen3.8-max（0.46）前面，它只看模型名稱，沒有實測。

## 追加：付費模型與新格式（2026-11-03）

- 在 scratch 打開 Anthropic（claude-sonnet-5）和 OpenAI（gpt-5.6-terra），各送一次小測試：都回 `BILLING_REQUIRED`（帳戶沒有額度）。用付費模型跑的測試做不了。
- 依 Owner 回饋（v3 太長、抓不到重點、沒有新認知），文章改成 dr-v2 格式：一句話答案、你可能沒想過的 3 件事、已知的打法、證據互相打架的地方、先做這 3 個實驗、還不知道的。正文 1,200～1,800 字，表格移到附錄。
- v4（ljob_bba21cd90db0）：第一次在 cross-check 失敗，因為 gpt-oss-120b 的推理用完 1,500 token，回了空答案。上限改成 4,000 後 Retry 成功。結構變清楚了，但「3 件事」仍然泛泛、衝突一節沒有內容、0 條有證據支持。結論：只改格式救不了內容，瓶頸在模型等級和 merge 偏好安全的通用主張。全文：[v4](domain-report-p0-001-skool-real-run-v4-2026-11-03.md)。

## 追加：省 token 與 Claude 模擬（2026-11-03）

- **省 token**：查核員改成只看每頁和主張最相關的段落，每頁最多 1,800 字，取自整頁（最多存 40,000 字），不再只看前 6,000 字。引文核對只對這些段落做。
- v5（ljob_62732a8216e1，模型和 v4 相同）：總 token 從 96,103 降到 56,226（-41%），Phase 2 查核從 52,599 降到 15,801。有證據支持從 0 條變成 5 條。全文：[v5](domain-report-p0-001-skool-real-run-v5-2026-11-03.md)。
- v5 抽查：5 條的引文都逐字存在。但 C8（看到用戶內容 ≠ 參與創作）和 C6（零售回購）的適用範圍不同，第二模型交叉判斷沒有擋下來。支持來源多是廠商部落格。
- 沒做：降低 gpt-oss 推理量、縮減 Phase 5 輸入。這兩項可能降低洞見品質。
- **Claude 模擬**：在 Claude Code session 用子任務照同一套 dr-v2 prompt 跑：Opus 和 Sonnet 各跑 A/B/C，Opus 合併、查核、寫作，Sonnet 交叉判斷。全文：[Claude 模擬](domain-report-p0-001-skool-claude-sim-2026-11-03.md)。內容明顯比較具體，例如排隊理論、穩態人數公式、sBG 留存、首帖回覆實驗；但 12 條主張 0 條有證據支持。限制：兩個模型同一家公司、引文沒有逐字核對、沒跑 Library。

## 追加：範圍檢查（2026-11-03，prompt dr-v3）

- 查核員和第二模型都比對效果主張的四項範圍：對象、做法、指標、情境。有一項不同就判 SCOPE_MISMATCH，這段引文不算證據。名稱主張只看名稱是否存在、意思是否相符。
- 合併步驟要求每條主張只講一件事，寫出名稱，不用代名詞。
- v6（ljob_479193313dfa）：範圍檢查也套到名稱主張上，12 條全被擋掉。修正後重跑 v7。
- v7（ljob_3021a507aedc，57,527 token）：1 條有證據支持（C1 成長駭客這個名稱存在），兩段引文都正確。4 條效果主張被擋（SCOPE_MISMATCH）。全文：[v7](domain-report-p0-001-skool-real-run-v7-2026-11-03.md)。
- 還有的問題：qwen-max 有時不照規則寫主張（C8 仍寫「這種模式下」），內容也仍然泛泛。這是模型等級問題，範圍檢查改善不了。

## 品質測試狀態

| 測試 | 狀態 | 說明 |
|---|---|---|
| T1 雙供應商 × 三路徑隔離 | 通過 | 自動測試。真實執行的 6 份產物都有 provider_id、path_id、prompt_version，web 和 Library 呼叫都是 0。 |
| T2 認知擴張 | **等你** | v3 的 Path A 候選見下方清單，請勾「早就知道」。 |
| T3 非平凡合成 | **等你盲評** | Path B／C 候選偏泛（例如 Adaptive Nudge Funnel）。我判斷多數是術語組合，可能不過。 |
| T4 虛構名稱 | 通過 | 自動測試。真實執行裡，縮寫撞名（ACF、DRMP）抓到無關網頁，系統仍標「未查證」。 |
| T5 來源零／轉述 | 通過 | 自動測試：零來源、同文轉述只算一個、只有背景關係的來源不引用。 |
| T6 引用逐項驗證 | v3 通過 | v2 抽查 12 條，發現 1 條重大錯引，因此加了第二模型交叉判斷。v3 剩下的支持引文（S1、S3、S32、S34）都真的支持主張。 |
| T7 Library 空／有 | 通過 | 自動測試。真實執行引用到你的 EMBA 筆記片段，附 segment id。 |
| T8 閱讀與持久 | 後端通過 | 重開後仍讀得到，重跑會產生 v1→v2→v3。領域頁閱讀等 PR2。 |
| T9 盲評比較 | **等你** | 我的看法：v3 比昨天手寫的樣本可信（不亂引），但可行動性明顯較差。主因是模型等級。 |

T2 清單（v3 Path A）：

- qwen：客戶生命周期價值最大化理論（CLV）
- qwen：社群營銷（Community Marketing）
- gpt-oss：Productized Service Blueprint
- gpt-oss：Community-Driven Learning Loop
- gpt-oss：Revenue Operations Alignment Framework

## 沒做的

- PR2 的領域頁 UI：按鈕、同意框、進度、閱讀、引用展開。
- 新建領域時自動研究（你決定 P0 不做）。
- 挑段落只用字詞重疊，不用語意向量。
- 判斷證據時不看來源權威度：廠商部落格的統計和研究論文同等計算。
- Tavily 的 `time_range` 依索引時間過濾，不是出版日，所以仍會混進舊文章（例如 2013 年的稀缺性文章）。報告有列出版日。
- 費用沒有價格表。US$ 上限要你給每百萬 token 單價；這次用保守的 US$4。

## 要你決定

1. 要不要在設定頁開啟更強的供應商（Anthropic 或 OpenAI），讓 Jev 重排？這是報告品質最大的槓桿。
2. 真實使用前，`config/sai.yaml` 的 `research.search.enabled` 和設定頁的「網路搜尋」要打開。目前都是關的，preview 會顯示 SEARCH_UNAVAILABLE。
3. ROADMAP 節點：`ROADMAP.yaml` 是架構師的保護路徑，這張票沒有授權修改。因此 CURRENT_STATE 先記在 `partial.json`，沒有新增 system。等架構師加上節點後，再升成 `systems.domain-report`。

## 四項檢查

結果填在 PR 描述（同一次本機執行）。CI 跑完整套件。

## 測試指引

PR1 沒有畫面。可以用 API 驗收（runtime 在 8787 時把網址換成你的）：

1. 先開搜尋：Settings > General > 網路搜尋 打開，並把 `config/sai.yaml` 的 `research.search.enabled` 改成 `true`。
2. `POST /v1/domain-reports/preview`，body `{"domain_id": "<領域 id>", "question": "<問題>"}`。預期：`providers` 有兩個不同供應商，`blocked` 是空陣列。
3. 用 preview 的 `scope`、`providers`、`search` 組 consent，`POST /v1/library/grants`，`purpose` 寫 `domain_report`。再用回傳的 grant id 呼叫 `POST /v1/library/jobs`。
4. 每 10 秒看 `GET /v1/library/jobs/<job id>`。預期 5～10 分鐘後 state 是 `SUCCEEDED`，`result.report_id` 有值。
5. `GET /v1/domain-reports/<report_id>`：markdown 應有「主張與證據（系統產生）」表，每個 [S#] 都能點開。

不要做：不要在真實 runtime 連續按兩次 jobs（第二次會回同一個 job，不會重跑）。費用上限要附 `price_per_mtok_usd`，否則會被拒絕。
