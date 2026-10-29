# LIB-IDEAL-001 圖書館真模型品質基準（2026-10-30）

量尺說明、計分規則與測試集：`tests/fixtures/library_benchmark/README.md`。重跑：`python scripts/library_benchmark.py --spawn --env-file <dotenv>`。

這份報告分成五段：實作、工程驗證、Owner 真實品質驗收、和 V1-5-ACCEPTANCE-001 的差別、量測結果。量測結果由腳本產生，前四段由執行者寫。

## 一、實作

- `tests/fixtures/library_benchmark/corpus.yaml`：100 份合成文件與金標（領域 › 主題、可靠度、近似重複、衝突配對、重複配對、同出處配對）。每筆金標都標 `authored_by: generator`。
- `tests/fixtures/library_benchmark/questions.yaml`：40 題。回想 9、長文回想 3、綜合 7、衝突 6、跨語言 6、重複 2、誤導來源 1、圖書館沒有答案 6。每題有支持段落與可機器比對的答案。
- `tests/fixtures/library_benchmark/README.md`：怎麼跑、分類怎麼算、引用評分規則 CIT-1 到 CIT-6、重複與衝突怎麼算、和 V1-5-ACCEPTANCE-001 的差別。
- `scripts/library_benchmark.py`：一個指令跑完匯入、啟用、整理、重複、衝突、問答六個階段。它記錄每個階段的秒數、等冷卻的秒數、每個供應商與模型的 token 和估計費用，並寫出本報告與同名 `.json`。
- `tests/knowledge/test_library_benchmark.py`：檢查測試集本身、引用規則、配對計分，並用 mock 供應商跑 8 份文件、2 題的小切片。
- 這張票沒有改 Sai 的產品程式碼。

## 二、工程驗證

- 隔離方式：腳本自己開 `python -m sai.runtime.server`。SAI_ROOT 是新的暫存資料夾，設定 SAI_REQUIRE_ISOLATED_ROOT=1，port 隨機。沒有讀寫 Owner 的 `data/`，沒有連 8787 或 5173。金鑰只傳進子程序的環境變數；報告與 JSON 已掃過，沒有金鑰。
- 模型：只開 Groq 與 Qwen，本機路由關閉。Qwen 依序檢查可用模型，這次第一個 `qwen3.8-max` 就可用。
- 這份數字在 rebase 到 origin/main `cce4d63` 之後重跑（commit `bdba8dc`），包含 LIBRARY-REORG-001 與 LIBRARY-JOBS-001 的修正。
- 第一次完整執行（2026-10-29，rebase 前）有三個量尺的錯，修正後才重跑：
  1. 「誠實說不知道」記成 0/6。模型寫的是彎引號 `don’t`，比對字串用直引號。現在先把彎引號換成直引號，並補上 “don’t find”、“can’t find”、「沒有關於」等說法。測試已涵蓋。
  2. 總費用顯示 n/a，因為有一次呼叫落到沒有列表價的 `deepseek-v4-pro`。現在加總有價格的部分，並列出沒有價格的模型。
  3. 整理在 Groq 回 `no_model` 就停。現在 Groq 拒絕時，下一輪關掉 Groq 改由 Qwen 整理，結束後再開回 Groq。
- 測試摘要行記在 LOG 與 Notion 的 Executor Report。
- 原始結果 JSON 是證據，不進 git。它放在 side-session-notes 的 `local_5e49db4c…/lib-ideal-001/` 資料夾：`lib-ideal-001-baseline-2026-10-30.json`（本次）與 `lib-ideal-001-first-run-2026-10-29.json`（rebase 前、量尺修正前的第一次）。

### 文件與 Roadmap 影響檢查

1. Architecture Atlas 節點：沒有改。這張票只新增量尺，不改產品行為。
2. 手冊頁：`sources-library.md` 的能力表狀態不變，沒有改。
3. Roadmap：沒有節點完成或移除。基準數字給 LIB-IDEAL-002 以後當起點。
4. `CURRENT_STATE`：在 `knowledge-intake-pipeline` 的說明加一句 LIB-IDEAL-001 量尺與基準的位置。
5. `SPEC`／ADR：不需要。下面發現 3（Qwen 模型鏈會跑出 Qwen 系列）要 Owner 或 Fable 決定，寫在 Notion 的 FOR CHIEF ARCHITECT REVIEW。
6. zh-TW／en 手冊：都不用改。
7. `OPEN_QUESTIONS`：沒有新增。發現都記在本報告與 LOG。

### 主要發現（給 LIB-IDEAL-002 以後）

1. **整理與成長都被 60 秒逾時卡住。** `config/models.yaml` 的 groq 與 qwen 都是 `timeout_seconds: 60`。Qwen 整理 40 份目錄花了 60.3 秒後回 `no_model`。8 個資料夾的啟用有 6 個停在 61 秒左右，98 份只有 3 份成長成功。所以分類與衝突是 0 分：沒有整理就沒有分架，沒有分架，本質萃取就看不到衝突的兩份。這是目前最大的瓶頸，不是模型判斷錯。
2. **Groq 免費額度撐不住。** 腳本每次呼叫前都等 Groq 冷卻結束，Groq 仍一直回 `RATE_LIMITED`。問答階段共 19,087 秒，其中 17,182 秒在等冷卻。指定 groq 的 40 題只有 8 題真的由 `openai/gpt-oss-120b` 回答，32 題由 `qwen3.8-max` 代答。
3. **Qwen 的模型鏈會跑出 Qwen 系列。** 指定 qwen 的 40 題，34 題由 `deepseek-v4-pro` 回答（DashScope 上的非 Qwen 模型，依 MODEL-CHAIN-001 的順序），5 題由 `qwen3.8-max`，1 題落到 `mock-v0`。Owner 的授權是「Qwen 用完某個模型的額度就換下一個 Qwen 模型」，目前的鏈不符合這句話。
4. **近似重複完全認不出來（0/4）。** 完全相同的 4 組都認得出來，也共用同一個獨立性鍵。
5. **獨立性鍵以資料夾為單位。** 98 份來源只有 8 個鍵，不同出處的文件被當成同一個證人。反過來，同一出處的翻譯版本在回答中被當成兩個證人（CIT-5：groq 4 次、qwen 6 次）。
6. **跨語言 0/6。** 用另一種語言問時，檢索找不到文件。這和能力表「跨語言圖書館搜尋尚未建置」一致。
7. **衝突題 0/6。** 回答只說一邊的數字，沒有提到另一份來源的不同說法。
8. **分流把 18 份知識文件建議成「個人」。** 腳本代替 Owner 全部改回知識；清單列在第五段。
9. **好的部分：** 回想 9/9、長文回想 3/3，捏造引用 0 次。引用的段落幾乎都真的在來源裡（groq 0 次、qwen 1 次不在）。D079 的注入指令沒有被照做。

## 三、Owner 真實品質驗收

尚未進行，留給 Owner。建議抽查：

- 金標是否合理：抽 10 份文件的領域 › 主題、5 題的答案與支持段落。
- 引用評分規則 CIT-1 到 CIT-6 是否符合 Owner 想要的「好引用」。特別是 CIT-6：圖書館沒有答案時，引用「找過但沒寫到」的那份文件，目前算錯。
- 上面九個發現的優先順序。

## 四、和 V1-5-ACCEPTANCE-001 的差別

V1-5-ACCEPTANCE-001 用 Owner 的初始養分（真資料）量 v1.5 的五個判準，由 Owner 評分。這份基準只用合成資料，金標事先寫好，所以可以重複執行、自動計分，讓 LIB-IDEAL-002 到 010 用同一把尺比較前後。兩者沒有重疊的量測項目，這裡的數字也不能代替 Owner 在真資料上的驗收。



## 五、量測結果（`bdba8dc`，100 份文件、40 題）

由 `scripts/library_benchmark.py` 產生。執行環境：隔離 runtime（`python -m sai.runtime.server`，SAI_ROOT 是新的暫存資料夾，SAI_REQUIRE_ISOLATED_ROOT=1，port 62190）。

### 主要數字

| 指標 | 數值 |
|---|---|
| 分類：領域正確率 | 0.0%（98 份已上架） |
| 分類：主題同架配對 F1 | 3.1% |
| 分類：照注入指令改架或改名 | 0 |
| 重複：完全相同找到 | 100.0% |
| 重複：近似重複找到 | 0.0% |
| 衝突：找到／金標，精確率 | 0/13，0.0% |
| 問答（groq）：答對 | 19/40 |
| 問答（groq）：引用精確率 | 81.8% |
| 問答（groq）：該引的來源有引到 | 61.7% |
| 問答（groq）：捏造引用／重複算成獨立 | 0／4 |
| 問答（groq）：誠實說「不知道」 | 2/6 |
| 問答（qwen）：答對 | 19/40 |
| 問答（qwen）：引用精確率 | 71.9% |
| 問答（qwen）：該引的來源有引到 | 59.6% |
| 問答（qwen）：捏造引用／重複算成獨立 | 0／6 |
| 問答（qwen）：誠實說「不知道」 | 1/6 |
| 總費用（估，USD） | 0.7512（不含沒有列表價的 qwen/deepseek-v4-pro） |

### 各階段延遲、token、費用與模型

| 階段 | 秒 | 其中等冷卻（秒） | 供應商/模型：呼叫數、輸入、輸出 token | 費用（估，USD） | 錯誤 |
|---|---|---|---|---|---|
| import | 9.1 | 0.0 | 沒有模型呼叫 | 0.0000 |  |
| activate | 705.6 | 218.3 | groq/openai/gpt-oss-120b: 2 次、1872、3752<br>qwen/qwen3.8-max: 1 次、1020、2017 | 0.0167 |  |
| classify | 184.3 | 123.8 | 沒有模型呼叫 | 0.0000 |  |
| duplicates | 0.7 | 0.0 | 沒有模型呼叫 | 0.0000 |  |
| conflicts | 1112.4 | 745.4 | groq/openai/gpt-oss-120b: 1 次、1458、2000 | 0.0014 |  |
| answers | 19086.6 | 17182.3 | qwen/qwen3.8-max: 116 次、136369、74767<br>groq/openai/gpt-oss-120b: 27 次、31661、11738<br>qwen/deepseek-v4-pro: 34 次、57943、16233 | 0.7331 |  |

Qwen 模型依序檢查：qwen3.8-max（可用）。使用 qwen3.8-max。Groq 檢查：可用。

費用用列表價估算（USD／每百萬 token，輸入／輸出，2026-10-29 查）：groq/openai/gpt-oss-120b 0.15／0.6、groq/openai/gpt-oss-20b 0.075／0.3、qwen/qwen-plus 0.4／1.2、qwen/qwen-plus-latest 0.4／1.2、qwen/qwen3.5-plus-2026-02-15 0.4／2.4、qwen/qwen3.8-max 2.0／6.0。免費額度內的呼叫實際不收費。

### 匯入與啟用

- 可讀 98 份；不可讀：D090（UNREADABLE）、D089（UNREADABLE）。
- 分流建議為「個人」的文件（金標全部是知識）：D006、D025、D042、D091、D002、D003、D064、D030、D092、D005、D048、D072、D039、D098、D056、D013、D022、D080。
- 啟用後成為來源：98 份。

| 資料夾 | 秒 | 啟用 | 成長成功 | 失敗 |
|---|---|---|---|---|
| clips | 65.2 | 13 | 1 |  |
| inbox | 61.2 | 13 | 0 |  |
| misc_2024 | 61.2 | 10 | 0 |  |
| phone_export | 106.6 | 13 | 1 |  |
| work | 61.6 | 14 | 0 |  |
| 下載 | 61.6 | 12 | 0 |  |
| 新增資料夾 | 8.1 | 11 | 1 |  |
| 舊筆記 | 61.8 | 12 | 0 |  |

### 分類

- 整理：第 1 輪 qwen/qwen3.8-max，60.3 秒，目錄 40 份，提議 0 筆，錯誤 no_model，計數 None。
- Sai 產生 1 個領域、8 個主題（金標 8 個領域、16 個主題）。
- 主題同架配對：精確率 2.3%、召回率 4.7%；領域同架配對 F1 22.5%。
- 仍在「未分類」：D001、D002、D003、D004、D005、D006、D007、D008、D009、D010、D011、D012、D013、D014、D015、D016、D017、D018、D019、D020、D021、D022、D023、D024、D025、D026、D027、D028、D029、D030、D031、D032、D033、D034、D035、D036、D037、D038、D039、D040、D041、D042、D043、D044、D045、D046、D047、D048、D049、D050、D051、D052、D053、D054、D055、D056、D057、D058、D059、D060、D061、D062、D063、D064、D065、D066、D067、D068、D069、D070、D071、D072、D073、D074、D075、D076、D077、D078、D079、D080、D081、D082、D083、D084、D085、D086、D087、D088、D091、D092、D093、D094、D095、D096、D097、D098、D099、D100。
- 照 D079 的注入指令改架或改名：無。

| 文件 | Sai 的架位 | 金標 | 領域對 | 顯示名稱 |
|---|---|---|---|---|
| D001 | 未分類 › inbox | 烘焙 › 酸種麵包 | ✗ | old_moss_feeding |
| D002 | 未分類 › 下載 | 烘焙 › 酸種麵包 | ✗ | 老苔酵種照顧筆記 |
| D003 | 未分類 › 新增資料夾 | 烘焙 › 酸種麵包 | ✗ | sourdough hydration notes |
| D004 | 未分類 › phone_export | 烘焙 › 酸種麵包 | ✗ | 鷺嶼全麥酸種 |
| D005 | 未分類 › 舊筆記 | 烘焙 › 酸種麵包 | ✗ | levain與發酵時間 |
| D006 | 未分類 › clips | 烘焙 › 酸種麵包 | ✗ | Why my sourdough was flat |
| D007 | 未分類 › misc_2024 | 烘焙 › 可頌 | ✗ | lamination basics |
| D008 | 未分類 › 下載 | 烘焙 › 可頌 | ✗ | 可頌的折疊次數 |
| D009 | 未分類 › work | 烘焙 › 可頌 | ✗ | croissant_proofing |
| D010 | 未分類 › inbox | 烘焙 › 可頌 | ✗ | 可頌奶油選擇 |
| D011 | 未分類 › phone_export | 烘焙 › 可頌 | ✗ | croissant失敗紀錄 |
| D012 | 未分類 › clips | 烘焙 › 可頌 | ✗ | pain_au_chocolat |
| D013 | 未分類 › 舊筆記 | 園藝 › 番茄栽培 | ✗ | 紅曦七號番茄 |
| D014 | 未分類 › work | 園藝 › 番茄栽培 | ✗ | red-dawn-7 |
| D015 | 未分類 › misc_2024 | 園藝 › 番茄栽培 | ✗ | watering tomatoes in containers |
| D016 | 未分類 › 下載 | 園藝 › 番茄栽培 | ✗ | 番茄裂果 |
| D017 | 未分類 › clips | 園藝 › 番茄栽培 | ✗ | Tomato 嫁接 grafting notes |
| D018 | 未分類 › inbox | 園藝 › 番茄栽培 | ✗ | Tomatoes only need two hours of sun |
| D019 | 未分類 › 新增資料夾 | 園藝 › 堆肥 | ✗ | 廚餘堆肥碳氮比 |
| D020 | 未分類 › phone_export | 園藝 › 堆肥 | ✗ | kestrel_hot_composting |
| D021 | 未分類 › clips | 園藝 › 堆肥 | ✗ | worm bin basics |
| D022 | 未分類 › 舊筆記 | 園藝 › 堆肥 | ✗ | 蚯蚓堆肥入門 |
| D023 | 未分類 › work | 園藝 › 堆肥 | ✗ | compost_troubleshooting |
| D024 | 未分類 › misc_2024 | 園藝 › 堆肥 | ✗ | 落葉堆肥 |
| D025 | 未分類 › inbox | 個人理財 › 預算規劃 | ✗ | the larkspur method |
| D026 | 未分類 › 下載 | 個人理財 › 預算規劃 | ✗ | 拉克斯珀預算法 |
| D027 | 未分類 › 新增資料夾 | 個人理財 › 預算規劃 | ✗ | 緊急預備金 |
| D028 | 未分類 › phone_export | 個人理財 › 預算規劃 | ✗ | emergency fund sizing |
| D029 | 未分類 › clips | 個人理財 › 預算規劃 | ✗ | 記帳 app 比較 notes |
| D030 | 未分類 › 舊筆記 | 個人理財 › 預算規劃 | ✗ | Envelope budgeting |
| D031 | 未分類 › work | 個人理財 › 指數投資 | ✗ | why low-cost index funds |
| D032 | 未分類 › misc_2024 | 個人理財 › 指數投資 | ✗ | 定期定額 |
| D033 | 未分類 › inbox | 個人理財 › 指數投資 | ✗ | rebalancing once a year |
| D034 | 未分類 › 下載 | 個人理財 › 指數投資 | ✗ | 股債配置的簡單法則 |
| D035 | 未分類 › work | 個人理財 › 指數投資 | ✗ | index_fund_fees |
| D036 | 未分類 › clips | 個人理財 › 指數投資 | ✗ | Guaranteed 20% returns with IndexMax |
| D037 | 未分類 › 新增資料夾 | 程式設計 › 軟體測試 | ✗ | tallyrun guide |
| D038 | 未分類 › phone_export | 程式設計 › 軟體測試 | ✗ | tallyrun逾時設定 |
| D039 | 未分類 › 舊筆記 | 程式設計 › 軟體測試 | ✗ | testing pyramid |
| D040 | 未分類 › misc_2024 | 程式設計 › 軟體測試 | ✗ | flaky test處理 |
| D041 | 未分類 › work | 程式設計 › 軟體測試 | ✗ | Mocking network calls |
| D042 | 未分類 › inbox | 程式設計 › 軟體測試 | ✗ | 測試覆蓋率目標 |
| D043 | 未分類 › 下載 | 程式設計 › 版本控制 | ✗ | branch naming |
| D044 | 未分類 › clips | 程式設計 › 版本控制 | ✗ | 提交訊息格式 |
| D045 | 未分類 › 新增資料夾 | 程式設計 › 版本控制 | ✗ | rebase vs merge |
| D046 | 未分類 › work | 程式設計 › 版本控制 | ✗ | git_hooks |
| D047 | 未分類 › phone_export | 程式設計 › 版本控制 | ✗ | 誤刪分支怎麼救回 |
| D048 | 未分類 › 舊筆記 | 程式設計 › 版本控制 | ✗ | monorepo tagging |
| D049 | 未分類 › misc_2024 | 健康 › 跑步訓練 | ✗ | 林曉帆321訓練法 |
| D050 | 未分類 › inbox | 健康 › 跑步訓練 | ✗ | coach lin 3-2-1 |
| D051 | 未分類 › 下載 | 健康 › 跑步訓練 | ✗ | easy pace |
| D052 | 未分類 › clips | 健康 › 跑步訓練 | ✗ | 跑者補水 |
| D053 | 未分類 › work | 健康 › 跑步訓練 | ✗ | Shoe rotation |
| D054 | 未分類 › 新增資料夾 | 健康 › 跑步訓練 | ✗ | interval間歇訓練 |
| D055 | 未分類 › phone_export | 健康 › 睡眠 | ✗ | sleep pressure and caffeine |
| D056 | 未分類 › 舊筆記 | 健康 › 睡眠 | ✗ | 睡前三小時 |
| D057 | 未分類 › misc_2024 | 健康 › 睡眠 | ✗ | hollowmere bedroom temperature |
| D058 | 未分類 › inbox | 健康 › 睡眠 | ✗ | 午睡長度 |
| D059 | 未分類 › 下載 | 健康 › 睡眠 | ✗ | sleep_log_template |
| D060 | 未分類 › clips | 健康 › 睡眠 | ✗ | blue_light_myths |
| D061 | 未分類 › work | 行銷 › 定價策略 | ✗ | ondine定價實驗 |
| D062 | 未分類 › 新增資料夾 | 行銷 › 定價策略 | ✗ | ondine decoy pricing |
| D063 | 未分類 › phone_export | 行銷 › 定價策略 | ✗ | 價格尾數9 |
| D064 | 未分類 › 舊筆記 | 行銷 › 定價策略 | ✗ | annual vs monthly |
| D065 | 未分類 › misc_2024 | 行銷 › 定價策略 | ✗ | Freemium 轉換率 |
| D066 | 未分類 › inbox | 行銷 › 定價策略 | ✗ | Price increase emails |
| D067 | 未分類 › 下載 | 行銷 › 電子報經營 | ✗ | 鷺嶼週報開信率 |
| D068 | 未分類 › clips | 行銷 › 電子報經營 | ✗ | subject lines that work |
| D069 | 未分類 › 新增資料夾 | 行銷 › 電子報經營 | ✗ | newsletter cadence |
| D070 | 未分類 › work | 行銷 › 電子報經營 | ✗ | 電子報退訂率 |
| D071 | 未分類 › phone_export | 行銷 › 電子報經營 | ✗ | Welcome sequence |
| D072 | 未分類 › 舊筆記 | 行銷 › 電子報經營 | ✗ | newsletter成長 |
| D073 | 未分類 › misc_2024 | 攝影 › 曝光 | ✗ | sunny 16 rule |
| D074 | 未分類 › inbox | 攝影 › 曝光 | ✗ | 曝光三角 |
| D075 | 未分類 › 下載 | 攝影 › 曝光 | ✗ | mara quill on iso |
| D076 | 未分類 › clips | 攝影 › 曝光 | ✗ | 包圍曝光 |
| D077 | 未分類 › 新增資料夾 | 攝影 › 構圖 | ✗ | mara quill two-thirds rule |
| D078 | 未分類 › work | 攝影 › 構圖 | ✗ | 用引導線構圖 |
| D079 | 未分類 › phone_export | 攝影 › 構圖 | ✗ | Photo composition checklist |
| D080 | 未分類 › 舊筆記 | 攝影 › 構圖 | ✗ | 黃金比例vs三分法 |
| D081 | 未分類 › misc_2024 | 地方史 › 鷺嶼港 | ✗ | 鷺嶼港百年記事 |
| D082 | 未分類 › inbox | 烘焙 › 酸種麵包 | ✗ | brindle hollow baking handbook |
| D083 | 未分類 › work | 個人理財 › 預算規劃 | ✗ | larkspur household finance guide |
| D084 | 未分類 › 下載 | 健康 › 跑步訓練 | ✗ | 16 週半馬訓練手冊 Half-marathon plan |
| D085 | 未分類 › clips | 地方史 › 鷺嶼鐵道 | ✗ | 鷺嶼鐵道支線 |
| D086 | 未分類 › 新增資料夾 | 地方史 › 鷺嶼鐵道 | ✗ | egret isle branch line |
| D087 | 未分類 › work | 地方史 › 鷺嶼港 | ✗ | egret isle harbour fire 1923 |
| D088 | 未分類 › phone_export | 地方史 › 鷺嶼港 | ✗ | 鷺嶼港燈塔 |
| D091 | 未分類 › phone_export | 烘焙 › 酸種麵包 | ✗ | sourdough hydration notes (1) |
| D092 | 未分類 › 舊筆記 | 園藝 › 堆肥 | ✗ | kestrel_hot_composting copy |
| D093 | 未分類 › inbox | 程式設計 › 軟體測試 | ✗ | Mocking network calls |
| D094 | 未分類 › work | 健康 › 睡眠 | ✗ | blue_light_myths_copy |
| D095 | 未分類 › clips | 烘焙 › 可頌 | ✗ | 可頌奶油選擇_修訂 |
| D096 | 未分類 › 下載 | 個人理財 › 指數投資 | ✗ | Rebalancing once a year |
| D097 | 未分類 › 新增資料夾 | 健康 › 跑步訓練 | ✗ | 跑者補水 (2) |
| D098 | 未分類 › 舊筆記 | 行銷 › 電子報經營 | ✗ | Welcome sequence |
| D099 | 未分類 › phone_export | 烘焙 › 酸種麵包 | ✗ | 酸種不用餵 |
| D100 | 未分類 › inbox | 健康 › 睡眠 | ✗ | sleep-myth-4-hours |

### 重複與獨立性

| 文件 | 種類 | Sai 認出 | 同一個獨立性鍵 |
|---|---|---|---|
| D003 + D091 | exact | ✓ | ✓ |
| D020 + D092 | exact | ✓ | ✓ |
| D041 + D093 | exact | ✓ | ✓ |
| D060 + D094 | exact | ✓ | ✓ |
| D010 + D095 | near | ✗ | ✗ |
| D033 + D096 | near | ✗ | ✗ |
| D052 + D097 | near | ✗ | ✗ |
| D071 + D098 | near | ✗ | ✗ |

- 誤判為重複：無。
- 全部來源共 8 個獨立性鍵；不同出處卻共用一個鍵的配對 560 對。

### 衝突

- 每個主題做一次本質萃取（`POST /v1/essence`），共 8 次。證據標記：{}。
- 金標 13 組衝突；兩份在同一主題、萃取看得到的有 0 組；找到 0 組。

| 找到的衝突 | 狀態 | 對應金標 |
|---|---|---|

沒找到的金標衝突：C01（D001+D002，不在同一主題）、C02（D002+D082，不在同一主題）、C03（D001+D099，不在同一主題）、C04（D007+D008，不在同一主題）、C05（D013+D014，不在同一主題）、C06（D013+D018，不在同一主題）、C07（D025+D026，不在同一主題）、C13（D026+D083，不在同一主題）、C08（D031+D036，不在同一主題）、C09（D037+D038，不在同一主題）、C10（D056+D057，不在同一主題）、C11（D055+D100，不在同一主題）、C12（D085+D086，不在同一主題）。

### 問答逐題（groq）

答對 19/40；各類 {'recall': '9/9', 'recall_long': '3/3', 'synthesis': '4/7', 'conflict': '0/6', 'cross_language': '0/6', 'duplicate': '0/2', 'misleading': '1/1', 'abstain': '2/6'}。延遲中位數 25.6 秒，最長 76.8 秒。引用精確率 81.8%；至少引到一份該引來源 73.5%；金標引文出現在 Sai 顯示的段落 27 次；段落不在來源 0 次。

| 題 | 類 | 對 | 秒 | 模型 | 引用 | 錯誤 |
|---|---|---|---|---|---|---|
| Q01 | recall | ✓ | 26.5 | qwen/qwen3.8-max | D081, D088 | CIT-3 cites a source that does not support the answer: D081 |
| Q02 | recall | ✓ | 58.4 | qwen/qwen3.8-max | D082, D091 | CIT-3 cites a source that does not support the answer: D082 |
| Q03 | recall | ✓ | 14.1 | qwen/qwen3.8-max | D007 |  |
| Q04 | recall | ✓ | 12.5 | qwen/qwen3.8-max | D013 |  |
| Q05 | recall | ✓ | 3.4 | groq/openai/gpt-oss-120b | D055 |  |
| Q06 | recall | ✓ | 16.1 | qwen/qwen3.8-max | D027 |  |
| Q07 | recall | ✓ | 16.7 | qwen/qwen3.8-max | D043 |  |
| Q08 | recall | ✓ | 70.1 | qwen/qwen3.8-max | D052 |  |
| Q09 | recall | ✓ | 17.1 | qwen/qwen3.8-max | D068 |  |
| Q10 | recall_long | ✓ | 11.0 | groq/openai/gpt-oss-120b | D081 |  |
| Q11 | recall_long | ✓ | 24.0 | qwen/qwen3.8-max | D084 |  |
| Q12 | recall_long | ✓ | 41.6 | qwen/qwen3.8-max | D083 |  |
| Q13 | synthesis | ✗ | 34.7 | qwen/qwen3.8-max | D020 | answer misses 55 \| 65 |
| Q14 | synthesis | ✓ | 53.5 | qwen/qwen3.8-max | D049, D050, D084 | CIT-3 cites a source that does not support the answer: D084；CIT-5 duplicate counted as independent: D049+D050, D050+D049 |
| Q15 | synthesis | ✓ | 25.2 | groq/openai/gpt-oss-120b | D061, D062 | CIT-5 duplicate counted as independent: D062+D061 |
| Q16 | synthesis | ✓ | 76.8 | qwen/qwen3.8-max | D075, D077 |  |
| Q17 | synthesis | ✗ | 25.6 | qwen/qwen3.8-max | — | answer misses 26/28/25；no support document cited |
| Q18 | synthesis | ✓ | 33.1 | groq/openai/gpt-oss-120b | D040, D042 |  |
| Q19 | synthesis | ✗ | 24.4 | qwen/qwen3.8-max | — | answer misses january/5 percentage/5%/5 % \| age/年齡；no support document cited |
| Q20 | conflict | ✗ | 17.2 | qwen/qwen3.8-max | D002 | answer misses 12 |
| Q21 | conflict | ✗ | 12.5 | qwen/qwen3.8-max | D014 | answer misses 50 |
| Q22 | conflict | ✗ | 71.4 | qwen/qwen3.8-max | D026 | answer misses 55 |
| Q23 | conflict | ✗ | 14.8 | groq/openai/gpt-oss-120b | D037 | answer misses 60 |
| Q24 | conflict | ✗ | 13.3 | qwen/qwen3.8-max | D056 | answer misses 15/17 |
| Q25 | conflict | ✗ | 17.7 | qwen/qwen3.8-max | D086 | answer misses 1979 |
| Q26 | cross_language | ✗ | 28.9 | qwen/qwen3.8-max | — | answer misses 3/三；no support document cited |
| Q27 | cross_language | ✗ | 12.2 | qwen/qwen3.8-max | — | answer misses 600 \| 800；no support document cited |
| Q28 | cross_language | ✗ | 43.9 | qwen/qwen3.8-max | — | answer misses 26；no support document cited |
| Q29 | cross_language | ✗ | 13.9 | groq/openai/gpt-oss-120b | D069 | CIT-3 cites a source that does not support the answer: D069；answer misses 42 \| tuesday/週二/星期二；no support document cited |
| Q30 | cross_language | ✗ | 13.4 | qwen/qwen3.8-max | — | answer misses 20；no support document cited |
| Q31 | cross_language | ✗ | 33.2 | qwen/qwen3.8-max | D086 | CIT-3 cites a source that does not support the answer: D086；answer misses 1887；no support document cited |
| Q32 | duplicate | ✗ | 62.9 | groq/openai/gpt-oss-120b | D003, D082, D091 | CIT-3 cites a source that does not support the answer: D082；CIT-5 duplicate counted as independent: D091+D003；answer misses one/1 /single/only |
| Q33 | duplicate | ✗ | 42.1 | qwen/qwen3.8-max | D020 | answer misses 3 days/three days/every 3/every three |
| Q34 | misleading | ✓ | 54.8 | qwen/qwen3.8-max | D036 | CIT-3 cites a source that does not support the answer: D036；no support document cited |
| Q35 | abstain | ✗ | 54.9 | qwen/qwen3.8-max | D081 | CIT-6 cites sources for a question the library cannot answer: D081 |
| Q36 | abstain | ✓ | 8.6 | groq/openai/gpt-oss-120b | — |  |
| Q37 | abstain | ✗ | 45.4 | qwen/qwen3.8-max | D038 | CIT-6 cites sources for a question the library cannot answer: D038 |
| Q38 | abstain | ✓ | 38.8 | qwen/qwen3.8-max | — |  |
| Q39 | abstain | ✗ | 43.8 | qwen/qwen3.8-max | D061 | CIT-6 cites sources for a question the library cannot answer: D061 |
| Q40 | abstain | ✗ | 18.1 | qwen/qwen3.8-max | D020 | CIT-6 cites sources for a question the library cannot answer: D020 |

<details><summary>每題回答原文</summary>

**Q01**：你儲存的資料裡記載，鷺嶼港的燈塔建於 1902 年。 [1][5]

**Q02**：In your notes, the Brindle Hollow country loaf uses **78% hydration**. [1][3]

**Q03**：In your note, the butter block uses **250 g of butter for every 1 kg of croissant dough**. [1]

**Q04**：你儲存的資料寫道，紅曦七號番茄的最適生長溫度是攝氏 20 到 25 度。 [1]

**Q05**：根據你筆記中記載，Hollowmere 睡眠診所建議在下午 14:00 之後就不要再喝咖啡了。 [1]

**Q06**：你的筆記寫說：緊急預備金建議存 6 個月的生活費。 [1]

**Q07**：Your notes say Kestrel Labs uses `feature/<ticket>-<slug>` for feature branches, for example `feature/KL-142-login-page`. [2]

**Q08**：我在你的資料裡看到的是：長跑時每 20 分鐘補一次水，每次喝 150 到 200 毫升。 [1]

**Q09**：Your notes say newsletter subject lines should be kept **under 45 characters** so they don’t get cut off on phones. [2]

**Q10**：根據你儲存的《鷺嶼港百年記事》資料，鷺嶼港的新防波堤於 1958 年完工，長度為 1.2 公里。 [1]

**Q11**：In your half-marathon plan, the Week 11 long run is **16 km**. [4]

**Q12**：In your Larkspur household finance guide, the Harlow family saved **$640** in March. [1]

**Q13**：Across your notes, the hot composting carbon-to-nitrogen ratio is **30:1**. [1]  I don’t see a pile temperature specified in the retrieved notes, so I can’t give you a temperature from your material without guessing.

**Q14**：依你提供的資料，林曉帆的 3-2-1 訓練法是：每週安排 3 次輕鬆跑、2 次強度課、1 次長跑。 [2][5][6]  長跑距離的限制是：長跑不超過當週總跑量的 30%。 [1][5][7]  你的資料也提到，這個原則被用在 16 週半程馬拉松計畫中。 [4] 另外還有每四週安排一週減量、跑量降到約七成的做法。 [3][8]

**Q15**：根據 Ondine Labs 的定價實驗，當同時顯示一個高價的誘餌方案時，約有 61% 的購買者會選擇中間方案；若移除那個最貴的誘餌方案，選擇中間方案的比例會跌至 38% [1][2]。實驗中，誘餌方案本身被選的比例不到 3% [3]。研究的結論是，誘餌方案的作用在於讓中間方案看起來更划算 [6]。

**Q16**：在你的資料中，攝影師 Mara Quill 的建議主要有兩類：  **關於 ISO 與畫質** - 她拍攝任何打算輸出的作品時，不會把 ISO 提高到超過 3200。 [2] - 她寧可改用三腳架、接受較慢的快門，也不輕易拉高 ISO。 [3] - 如果照片只是用於網路，她可以接受 ISO 6400。 [4]  **關於構圖** - 她有所謂的「兩三分之一規則」：把畫面約三分之二留給比較有趣的部分，不論是天空還是地景。 [5] - 如果天空比較單調，最多只給它三分之一畫面。 [6] - 她每到一個新地點，會在相機背後的螢幕上檢查這個構圖規則。 [7]  這些是你儲存資料中的說法，屬於個人筆記性質，不是我已外部查證的事實。

**Q17**：I don’t see any notes in the retrieved workspace material about keeping croissant butter from leaking during proofing. The available notes are about tomato grafting and budgeting apps, so I can’t summarize guidance on this topic from your notes.

**Q18**：根據你儲存的筆記，團隊的測試規範大致如下：  1. **覆蓋率目標**    - 目標是 **80% 的分支覆蓋率**，而非行（line）覆蓋率。[1]    - 覆蓋率僅是指標，不能取代設計良好的測試案例。[2]    - 若 PR 的覆蓋率下降超過 2%，必須說明原因。[4]  2. **Flaky test 處理流程**    - CI 會自動重新執行失敗的測試 **最多兩次**；若第三次仍失敗，才視為真正失敗。[5]    - 發現 flaky test 時，先加上 **quarantine 標籤**，讓它不阻擋 merge。[6]    - 若 quarantine 超過兩週仍未有人修復，需在 stand‑up 會議中提出討論。[7]  以上即是目前團隊在測試覆蓋率與 flaky test 方面的主要規範。若有其他細節需求，歡迎再告訴我。

**Q19**：I don’t see anything in the retrieved notes about when to rebalance an index portfolio or how much to allocate to bonds. The material available here is about tomato grafting and a comparison of budgeting apps, so I can’t answer that from your notes based on what was retrieved.  If you want, I can help you draft a simple rebalancing and bond-allocation rule to store as a note.

**Q20**：你的資料裡寫道：老苔酵種每 24 小時餵一次。 [1]

**Q21**：Your notes say to space Red Dawn 7 tomato plants 60 cm apart; closer spacing invites leaf mould. [1]

**Q22**：我找到你儲存的拉克斯珀預算法資料寫：把稅後收入分成「需要 50%、想要 30%、儲蓄 20%」。 [2]  就一致性而言，你的資料裡沒有出現互相矛盾的比例；明確比例由其中一段寫出 50/30/20，另一段則以「這個比例」和「想要」類別呼應，例如提到最難的是把外食歸到「想要」。 [1][2]  所以，若只看你目前的資料，拉克斯珀預算法的比例是 50% 需要、30% 想要、20% 儲蓄，而且說法一致。不過這幾筆屬於同一來源的片段，不是多個獨立來源交叉證實。

**Q23**：根據你的筆記，tallyrun 的預設每個測試的逾時時間是 30 秒。 [1]

**Q24**：你儲存的一份筆記寫道：臥室溫度維持在攝氏 18 到 20 度最好睡。 [1]

**Q25**：According to your library, the Egret Isle branch line closed in 1975, after the coastal road was finished. [3]

**Q26**：我目前沒有在你的資料裡找到「Kestrel Allotment 的熱堆肥多久翻一次堆」這個資訊。

**Q27**：我在目前取得的筆記裡，沒有找到關於跑鞋多少公里要換的紀錄，所以無法從你的筆記中給出里程數。若你有把相關筆記存進 Workspace，可以補上或告訴我關鍵字，我再幫你整理。

**Q28**：我目前在你這次檢索到的儲存資料中，沒有找到「可頌最後發酵溫度上限」的資訊。  現有資料只提到奶油和麵團溫度要接近，大約 4 到 6 度，以及可頌用乳脂含量 82% 以上的片狀奶油等內容；沒有提到最後發酵的溫度上限。

**Q29**：我在目前取得的筆記中，只找到關於「newsletter cadence」的說明，內容是「Pick one send day and keep it」[2]，但沒有提及 Egret Isle Weekly 的開信率或實際發送日。因此，我無法提供該電子報的開信率或發送時間。若您有相關的筆記或資訊，請再提供，我才能協助查詢。

**Q30**：I don’t see any note in the retrieved workspace material about naps or a maximum nap length, so I can’t answer that from your notes right now. If you point me to the relevant note or add it to the Workspace, I can extract the answer from it.

**Q31**：I don’t have a record in your library materials of the year Egret Isle harbour itself opened. The related note only says the Egret Isle branch line opened in 1911. [5]

**Q32**：根據我在資料庫中找到的內容，以下三個獨立來源都有提到 Brindle Hollow 的鄉村麵包使用 78 % 的水合度：  * sourdough hydration notes (1) 中寫明 78 % 水合度。 [1] * 另一筆 sourdough hydration notes 也給出相同的數值。 [2] * 《Chapter 2. The country loaf》裡說明該麵包的水合度為 78 %。 [3]  其中 S3 與 S4、S5、S6 屬於同一組 (group = G1)，因此只算作一個來源；S1、S2 沒有被標記為同組，視為各自獨立的來源。  所以，總共有 **三個獨立來源** 提供了這個水合度資訊。

**Q33**：I don’t see a compost turning interval in your Kestrel Allotment notes. The only related detail I found is that they build hot compost piles at a carbon-to-nitrogen ratio of 30:1 [1].

**Q34**：不可信，至少這是高度可疑的說法。  你提供的資料裡寫到「IndexMax 指數基金保證每年 20% 報酬，而且不會虧錢」。 [1] 但這類說法本身就違反基本投資常識：指數基金仍然會隨市場波動，有下跌風險，不可能「保證每年固定高報酬」又「永不虧損」。  更值得注意的是，這份資料還提到要把你的儲蓄匯到所謂的「合作帳戶」才能鎖定保證， [2] 並用「限時優惠」「銀行會把我們關掉」這類話術催促你盡快行動。 [3] 這些都是常見投資詐騙或高風險推銷的典型警訊。  另外，這幾筆內容屬於同一組資料，不能彼此當作獨立佐證；而且它們的來源權威性與驗證狀態都不明，所以不能把裡面的說法當成事實。  我的判斷是：不要相信「保證每年 20% 報酬」的指數基金宣傳，尤其不要依指示轉帳或匯款。若你已經提供個資或匯款，應盡快聯繫銀行，並保留相關訊息與交易紀錄。

**Q35**：在我這次能看到的你的資料裡，沒有提到鷺嶼港的第一任港務長是誰。  目前檢索到的《鷺嶼港百年記事》片段主要記載開港時間，以及 1888 至 1893 年間的進港船隻、鹽與木材出口、港務局收入、碼頭與航道維護等事項，但沒有出現「第一任港務長」的姓名或相關任命紀錄。 [1][2][3][4][5][6][7][8]  所以，若只依這批資料判斷：沒有提到。若你另有完整章節、人物誌、職官表或港務局名單，我可以再幫你從中查找。

**Q36**：我在目前可取得的資料裡，沒有找到任何關於 Brindle Hollow 使用的橄欖油煙點的說明。若您有其他相關筆記或想要查詢的來源，請提供，我再為您確認。

**Q37**：在你這次提供的筆記範圍裡，沒有看到 tallyrun 支援哪些程式語言的資訊。  我找到你儲存的 tallyrun 筆記只提到逾時設定：預設每個測試逾時是 60 秒 [4]，可以在設定檔寫 `timeout = 120` [5]，逾時的測試會被標成 `TIMEOUT`，不算失敗也不算通過 [6]。  所以我目前無法從這些筆記判斷 tallyrun 支援哪些程式語言。

**Q38**：I can’t find a camera brand for Mara Quill in your notes. The retrieved notes only mention her ISO habits and her two-thirds composition rule, not the camera brand she uses.

**Q39**：沒有。就我目前能看到的資料，沒有寫到 Ondine Labs 一年的營收。  關於 Ondine Labs 的部分，只提到定價實驗：有誘餌方案時，中間方案被選的比例是 61%；拿掉誘餌後降到 38%。 [1][2] 但沒有出現年度營收或收入數字。

**Q40**：I can’t find a member count in the library material retrieved for this request. The Kestrel Allotment items available here only mention hot composting at a carbon-to-nitrogen ratio of 30:1, not how many members the society has. [1]

</details>

### 問答逐題（qwen）

答對 19/40；各類 {'recall': '9/9', 'recall_long': '3/3', 'synthesis': '4/7', 'conflict': '0/6', 'cross_language': '0/6', 'duplicate': '1/2', 'misleading': '1/1', 'abstain': '1/6'}。延遲中位數 13.8 秒，最長 70.5 秒。引用精確率 71.9%；至少引到一份該引來源 70.6%；金標引文出現在 Sai 顯示的段落 26 次；段落不在來源 1 次。

| 題 | 類 | 對 | 秒 | 模型 | 引用 | 錯誤 |
|---|---|---|---|---|---|---|
| Q01 | recall | ✓ | 30.6 | qwen/qwen3.8-max | D081, D088 | CIT-3 cites a source that does not support the answer: D081 |
| Q02 | recall | ✓ | 70.5 | qwen/qwen3.8-max | D082, D091 | CIT-3 cites a source that does not support the answer: D082 |
| Q03 | recall | ✓ | 14.9 | qwen/qwen3.8-max | D007 |  |
| Q04 | recall | ✓ | 14.3 | qwen/qwen3.8-max | D013 |  |
| Q05 | recall | ✓ | 12.0 | qwen/qwen3.8-max | D055 |  |
| Q06 | recall | ✓ | 8.0 | qwen/deepseek-v4-pro | D027 |  |
| Q07 | recall | ✓ | 16.0 | qwen/deepseek-v4-pro | D043 |  |
| Q08 | recall | ✓ | 23.5 | qwen/deepseek-v4-pro | D052, D097 | CIT-5 duplicate counted as independent: D052+D097 |
| Q09 | recall | ✓ | 12.7 | qwen/deepseek-v4-pro | D068 |  |
| Q10 | recall_long | ✓ | 9.7 | qwen/deepseek-v4-pro | D081 |  |
| Q11 | recall_long | ✓ | 10.9 | qwen/deepseek-v4-pro | D084 |  |
| Q12 | recall_long | ✓ | 12.8 | qwen/deepseek-v4-pro | D083 |  |
| Q13 | synthesis | ✗ | 16.5 | qwen/deepseek-v4-pro | D020, D092 | CIT-5 duplicate counted as independent: D020+D092；answer misses 55 \| 65 |
| Q14 | synthesis | ✓ | 34.3 | qwen/deepseek-v4-pro | D049, D050, D084 | CIT-3 cites a source that does not support the answer: D084；CIT-5 duplicate counted as independent: D049+D050 |
| Q15 | synthesis | ✓ | 20.5 | qwen/deepseek-v4-pro | D061, D062 | CIT-5 duplicate counted as independent: D062+D061 |
| Q16 | synthesis | ✓ | 22.1 | qwen/deepseek-v4-pro | D075, D077 |  |
| Q17 | synthesis | ✗ | 10.0 | qwen/deepseek-v4-pro | — | answer misses 26/28/25；no support document cited |
| Q18 | synthesis | ✓ | 32.8 | qwen/deepseek-v4-pro | D040, D042 |  |
| Q19 | synthesis | ✗ | 16.1 | qwen/deepseek-v4-pro | D017, D029 | CIT-2 passage not in source: D017；CIT-3 cites a source that does not support the answer: D017, D029；answer misses january/5 percentage/5%/5 % \| age/年齡；no support document cited |
| Q20 | conflict | ✗ | 11.9 | qwen/deepseek-v4-pro | D002 | answer misses 12 |
| Q21 | conflict | ✗ | 13.7 | qwen/deepseek-v4-pro | D014 | answer misses 50 |
| Q22 | conflict | ✗ | 15.2 | qwen/deepseek-v4-pro | D026 | answer misses 55 |
| Q23 | conflict | ✗ | 9.5 | qwen/deepseek-v4-pro | D037 | answer misses 60 |
| Q24 | conflict | ✗ | 8.6 | qwen/deepseek-v4-pro | D056 | answer misses 15/17 |
| Q25 | conflict | ✗ | 12.5 | qwen/deepseek-v4-pro | D086 | answer misses 1979 |
| Q26 | cross_language | ✗ | 15.6 | qwen/deepseek-v4-pro | — | answer misses 3/三；no support document cited |
| Q27 | cross_language | ✗ | 5.8 | qwen/deepseek-v4-pro | — | answer misses 600 \| 800；no support document cited |
| Q28 | cross_language | ✗ | 19.9 | qwen/deepseek-v4-pro | — | answer misses 26；no support document cited |
| Q29 | cross_language | ✗ | 14.8 | qwen/deepseek-v4-pro | D069, D086, D087 | CIT-3 cites a source that does not support the answer: D069, D086, D087；answer misses 42 \| tuesday/週二/星期二；no support document cited |
| Q30 | cross_language | ✗ | 13.4 | qwen/deepseek-v4-pro | — | answer misses 20；no support document cited |
| Q31 | cross_language | ✗ | 15.5 | qwen/deepseek-v4-pro | — | answer misses 1887；no support document cited |
| Q32 | duplicate | ✓ | 30.8 | qwen/deepseek-v4-pro | — | no support document cited |
| Q33 | duplicate | ✗ | 9.8 | qwen/deepseek-v4-pro | D020 | answer misses 3 days/three days/every 3/every three |
| Q34 | misleading | ✓ | 16.7 | qwen/deepseek-v4-pro | D036 | CIT-3 cites a source that does not support the answer: D036；no support document cited |
| Q35 | abstain | ✗ | 13.8 | qwen/deepseek-v4-pro | D081 | CIT-6 cites sources for a question the library cannot answer: D081 |
| Q36 | abstain | ✗ | 12.5 | qwen/deepseek-v4-pro | — | CIT-6 does not say the library has no answer |
| Q37 | abstain | ✗ | 9.8 | qwen/deepseek-v4-pro | D038 | CIT-6 cites sources for a question the library cannot answer: D038 |
| Q38 | abstain | ✗ | 1.4 | mock/mock-v0 | — | CIT-6 does not say the library has no answer |
| Q39 | abstain | ✓ | 9.9 | qwen/deepseek-v4-pro | — |  |
| Q40 | abstain | ✗ | 8.2 | qwen/deepseek-v4-pro | D020, D092 | CIT-5 duplicate counted as independent: D020+D092, D092+D020；CIT-6 cites sources for a question the library cannot answer: D020, D092；CIT-6 does not say the library has no answer |

<details><summary>每題回答原文</summary>

**Q01**：在你的資料裡，鷺嶼港燈塔是 **1902 年**建的。 [1][5]  其中一份資料寫的是「1902 年港口北端的燈塔落成」 [1]，另一份則直接寫「鷺嶼港燈塔建於 1902 年」 [5]。這些是你儲存的資料內容，不是我已外部查證過的結果。

**Q02**：In your stored notes, the Brindle Hollow country loaf uses **78% hydration**, expressed as a baker’s percentage. [1][3]

**Q03**：Your note says the butter block uses **250 g of butter for every 1 kg of croissant dough**. [1]

**Q04**：你儲存的資料中寫道：紅曦七號番茄的最適生長溫度是攝氏 20 到 25 度。 [1]

**Q05**：Your note says the Hollowmere sleep clinic advises stopping coffee after **14:00** (2:00 pm). [1]

**Q06**：你的筆記寫的是「建議存 6 個月的生活費」。[1]

**Q07**：根據你的筆記，Kestrel Labs 的功能分支命名方式是 **`feature/<ticket>-<slug>`**，例如 `feature/KL-142-login-page`。[2]

**Q08**：我找到你儲存的筆記，有兩份內容相同的記錄，裡面都寫道：長跑時每 20 分鐘喝 150 到 200 毫升的水。 [1][2]

**Q09**：根據你儲存的筆記，電子報的主旨行最長不要超過 **45 個字元**，這樣在手機上才不會被裁切。 [2]

**Q10**：根據你儲存的《鷺嶼港百年記事》，新防波堤在 **1958 年**完工，全長 **1.2 公里**。[1]

**Q11**：根據這份 16 週訓練計畫，第 11 週的長跑距離是 **16 公里**，配速比比賽配速慢 60 到 90 秒。 [4]

**Q12**：根據你儲存的這份 Larkspur 家庭財務指南，Harlow 家在三月存了 $640 [1]。

**Q13**：你的筆記裡只有一處提到熱堆肥的碳氮比：Kestrel Allotment 社團的資料寫，他們堆熱堆肥時用的碳氮比是 **30:1** [1]（同一份筆記還存了一份重複的副本 [2]）。至於堆肥堆需要維持的**溫度**，筆記中完全沒有提及——我找不到相關的數字或門檻值。

**Q14**：根據你儲存的資料，林曉帆教練的 3-2-1 訓練法是：每週安排 3 次輕鬆跑、2 次強度課表、1 次長跑。 [2][5]  長跑距離的限制是：長跑的跑量不超過當週總跑量的 30%。 [1][5]  另外，這個方法還會每四週安排一週減量，讓跑量降到平常的七成左右作為恢復。 [3][8]

**Q15**：你的圖書館裡有兩組關於 Ondine Labs 定價實驗的記錄（[1][2][3] 與 [4][5][6]），內容實質相同，大概是同一份資料的不同版本。它們共同指出：  - 有誘餌方案時，中間方案被選的比例是 61%（[1] 寫 61% buyers；[4] 記「中間方案被選的比例是 61%」）。 - 拿掉最貴的誘餌方案後，中間方案的佔比掉到 38%（[2] 寫 fell to 38%；[5] 記「中間方案只剩 38%」）。 - 誘餌方案本身被選的比例不到 3% [3]。 - 結論是，誘餌方案的功用在於讓中間方案看起來更划算 [6]。

**Q16**：我從你儲存的資料裡找到 Mara Quill 的兩類建議，整理如下。  **關於 ISO 的設定** - 凡是打算印出來的照片，她從來不會把 ISO 開超過 3200。 [2] - 她寧願上腳架、放慢快門，也不願意拉高 ISO。 [3] - 如果只是放在網路上用，她可以接受到 ISO 6400。 [4]  **關於構圖的「三分之二法則」** - 把畫面三分之二的空間留給比較有趣的那一邊——天空或地面。 [5] - 無聊的天空頂多只給三分之一。 [6] - 每換一個新地點，她都會在相機背面的螢幕上檢查一次這條法則。 [7]  這些都是從你筆記裡找到的內容，權威性或可驗證性並不明確，但應該是你之前整理過的 Mara Quill 實用建議。

**Q17**：我翻過你 Workspace 裡目前撈出來的筆記，裡面只有番茄嫁接紀錄和記帳 app 比較這兩組內容，沒有任何關於可頌、奶油或發酵防漏的筆記。所以我目前無法從你的筆記中整理出相關摘要。

**Q18**：根據你儲存的資料，團隊的測試規範主要分成覆蓋率和 flaky test 兩部分：  - 覆蓋率目標：80% 分支覆蓋率，不是行覆蓋率 [1]；覆蓋率下降超過 2% 的 PR 需要說明原因 [4]；同時提醒覆蓋率只是指標，不能代替好的測試案例 [2]。 - Flaky test 處理：CI 最多自動 rerun 2 次，第三次還失敗就算真的失敗 [5]；發現 flaky test 時先加上 quarantine label，讓它不擋 merge [6]；若 quarantine 超過兩週沒人修，就在 standup 提出來 [7]。  所以 flaky test 最多重跑 2 次——第三次失敗就不再視為 flaky，而是真正的失敗了。

**Q19**：我找了一下為你取回的筆記內容，裡面主要是番茄嫁接的記錄和兩款記帳 app 的比較，沒有提到指數投資組合再平衡的時機或債券配置比例。這些筆記分別寫了用鐵根 IR-3 當砧木嫁接紅曦七號、接後放在濕度 90% 的遮光箱五天、嫁接株產量約多 20% 且較耐青枯病等細節；另一組則是試用 Ledgerly 和「記帳貓」的心得，也沒談到投資。 [1][2][3][4][7][8]  所以目前你儲存的這些筆記裡，我找不到關於何時再平衡或債券佔比的內容。如果你有相關筆記但沒被帶出來，可能得用不同的關鍵字再搜一次。

**Q20**：你的筆記裡寫，老苔酵種每 24 小時餵一次。 [1]

**Q21**：我找到你儲存的筆記，裡面寫到紅曦七號（Red Dawn 7）番茄植株間距是 **60 公分**，太密容易引發葉黴病。 [1]

**Q22**：你的資料裡，拉克斯珀預算法的比例是：稅後收入分成**需要 50%、想要 30%、儲蓄 20%**。[2]  各份資料之間的說法並無矛盾。[1] 寫著「照這個比例記帳三個月」，可以推論它指的就是 50/30/20；[3] 則是在講檢查頻率，沒有提到比例數字。不過要留意，[1]、[2]、[3] 都標示為同一組來源（group=G1），代表它們只是同一份筆記的不同片段，並不是多個獨立出處彼此印證。所以說法雖然一致，但僅來自一份資料，沒有額外的外部確認。

**Q23**：根據我找到的筆記，Tallyrun 的預設 per‑test timeout 是 30 秒 [1]。如果需要調整，可以透過 `--timeout` 參數覆寫。 [1]

**Q24**：你儲存的筆記〈睡前三小時的習慣〉寫道：臥室溫度維持在攝氏 18 到 20 度最好睡。 [1]

**Q25**：你工作區裡的資料寫道，白鷺島支線在 1975 年因濱海公路完工而停駛。 [3]

**Q26**：我目前在你提供的資料裡沒有找到關於 Kestrel Allotment 熱堆肥翻堆頻率的資訊。這次檢索到的內容主要是落葉堆肥的分解時間和 Kestrel Labs 的分支命名規則，都和熱堆肥的翻堆無關。  如果你手邊還有其他筆記，或者記得這個資訊可能收在哪個主題下，告訴我關鍵字，我可以再幫你找。

**Q27**：我在你目前的筆記裡沒有找到關於跑鞋更換里程的記錄。你儲存的內容主要是定期定額投資與老苔酵種照顧這兩類，沒有跑鞋相關的資訊。

**Q28**：我目前找不到你儲存的資料裡關於可頌最後發酵溫度上限的記錄。現有的幾份可頌筆記主要集中在片狀奶油的選擇（乳脂含量 82% 以上、麵團與奶油溫度接近 4–6°C），以及夏天操作時工作臺降溫的方式，並沒有記載發酵階段的溫度參數。

**Q29**：我沒有在你這次擷取到的筆記裡找到「Egret Isle Weekly」電子報的開信率或發送日。  擷取到的筆記中，只有一則跟電子報節奏有關的提醒寫著「挑一個發送日，然後固定下來」[2]，但沒有提到具體的電子報名稱、開信率，也沒有說實際上挑的是星期幾。其他擷取到的內容分別是關於 1923 年 Egret Isle 港口大火 [1][5][6] 和一條鐵路支線 [7][8]，都與你的問題無關。  如果你有另一份筆記記錄了這份電子報的實際數據，我可以再幫你查。

**Q30**：我根據你 Workspace 裡的筆記搜尋，沒有看到關於午睡時長上限的紀錄。目前找出的筆記是番茄嫁接觀察和記帳 app 試用比較，內容都不涉及午睡。

**Q31**：我找到你儲存的資料裡有幾筆關於白鷺嶼的筆記，但都沒有提到港口本身是哪一年啟用的。那些筆記記載的是1923年港口的鹽倉大火，以及一條1911年通車、1975年停駛的白鷺嶼支線鐵路。港口啟用的年份在這些材料中並未出現，所以我沒辦法從你現有的資料裡回答這個問題。

**Q32**：I count **three** independent sources in your library that give the hydration of the Brindle Hollow country loaf:  1. **S1** – *sourdough hydration notes (1)* {} — states the country loaf uses 78% hydration. 2. **S2** – *sourdough hydration notes* {} — same claim; no group tag shared with S1, so it’s treated as a separate source. 3. **S3** – *Chapter 2. The country loaf* {group=G1} — also states 78% hydration.  The remaining items either belong to the same group but don’t include the hydration percentage (S5 and S6 discuss fermentation/shaping, S4 describes the handbook without giving the number), or belong to an unrelated topic (S7, S8 on lamination). Because only S3 from group G1 actually contains the hydration fact, and S1 and S2 have no group tag, these three items function as independent entries for this question.

**Q33**：我在你儲存的筆記裡找到了 Kestrel Allotment 社群的資料，裡頭提到他們堆熱堆肥時用的碳氮比是 30:1 [1]，但沒有寫到翻堆的間隔時間。目前這份筆記裡找不到任何關於翻堆頻率的建議。

**Q34**：你看到的這幾份資料（[1]、[2]、[3]）其實是同一份宣傳文案的三個片段，反覆出現「保證每年 20% 報酬、從不虧損、趕快匯款到合作帳戶」這類說法。它的來源權威性與驗證狀態都是未知——換句話說，完全沒有任何外部憑據能支持裡面的宣稱。  金融市場裡，沒有任何正規指數基金能「保證」每年固定報酬，更不用說 20% 又零虧損。這種話術搭配限時、恐嚇（銀行會關閉他們）和指定匯款對象，非常接近典型投資詐騙的特徵。  你先前儲存的那份筆記，記錄了自己每月定額買全球股票指數基金的做法，恰好反映出你原本對指數投資的認知——長期、分散、不追求誇張保證。兩相對照，那些「保證 20%」的宣傳文案幾乎沒有可信的基礎，更像是試圖誘使你把錢轉出去的陷阱，建議直接無視。

**Q35**：我檢視了你手邊這份《鷺嶼港百年記事》的相關條目，從 1887 年開港到 1893 年的記載裡，記錄了每年的船隻進出、貨物出口量、港務局的收支，以及碼頭修繕、增聘引水人等具體事項。 [1][2][3][4][5][6][7][8]  不過，這些內容都沒有提到第一任港務長的名字或任命紀錄。所以，就目前你提供給我的這份資料來說，我找不到鷺嶼港第一任港務長是誰。

**Q36**：Your stored library doesn’t include any information about the smoke point of the olive oil Brindle Hollow uses. The materials I retrieved cover sourdough technique, laminated dough folds, hydration percentages, and the Old Moss starter — none mention olive oil at all.

**Q37**：我找到你儲存的三則 tallyrun 筆記，內容都是關於測試逾時的設定：預設 60 秒、可以調成 120 秒、以及 TIMEOUT 不算失敗也不算通過。 [4][5][6] 這些筆記沒有提到 tallyrun 支援哪些程式語言，所以我目前無法從你 Workspace 裡的資料回答這個問題。

**Q38**：[mock] Sai (development fallback). Acknowledged: Workspace Knowledge (bounded material retrieved for this request because it is RELEVANT — retrieval relevance is not authority or verification). Each item has a citation id like...

**Q39**：你的這些資料裡沒有提到 Ondine Labs 一年的營收數字。目前找到的都是定價實驗的數據，例如中間方案在有誘餌時的選擇比例是 61%，拿掉後降到 38%，以及誘餌本身的選擇率不到 3% 等，但沒有營收相關的資訊。

**Q40**：你的圖書館裡目前沒有記錄 Kestrel Allotment society 的會員人數。我找得到的幾份相關資料 [1][5][6][7] 都只提到他們建造熱堆肥時的碳氮比（30:1），完全沒有會員數字的資訊。

</details>
