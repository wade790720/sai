# CODEX-SUB-ADAPTER-001 執行者報告

分支：`claude/codex-sub-adapter-001`（自 `main` 的 `1a590e97` 開出）。未合併 `main`。

## 結論：Go/No-Go

- **本機個人使用：Go（PoC 等級）。** Sai 可以用 Owner 本人的 ChatGPT 方案，透過官方 `codex exec` 回答問題。四種任務都在真實方案上跑通。
- **SaaS 或多人共用：No-Go。** OpenAI 只允許 ChatGPT 方案用在本機與開源 app。付費或遠端託管要另外向 OpenAI 申請。
- **還不能當預設基底模型。** 需要 Owner 先決定三件事（見最後一節）。

## 做了什麼

1. 新增 `sai/models/providers/codex_cli.py`（provider 名稱 `codex_subscription`）。它啟動官方 CLI `codex exec --json`，讀 JSONL 事件，轉成既有的 `ModelResponse`。沒有新的 Gateway。
2. 最小權限，每次呼叫都一樣：
   - `-s read-only`、`--disable shell_tool`、`apps`、`plugins`、`multi_agent`、`image_generation`、`browser_use`、`computer_use`、`hooks`，以及 `web_search="disabled"`。
   - `--ephemeral`：不留 session 檔。`--ignore-user-config`、`--ignore-rules`：不吃 Owner 的 Codex 設定。
   - 工作目錄是每次新建、用完即刪的空資料夾。
   - prompt 從 stdin 送，不出現在程序清單。
   - 子程序環境拿掉所有 `*_API_KEY`、`*_TOKEN`、`*_SECRET` 與 `OPENAI_BASE_URL`。
3. 登入檢查：跑 `codex login status`。只接受「Logged in using ChatGPT」。用 API key 登入的 Codex 一律拒絕，避免暗中走付費 API。Sai 不讀 `~/.codex/auth.json`。
4. 錯誤碼：用量上限 → `QUOTA_EXHAUSTED`；429 → `RATE_LIMITED`；登入失效 → `AUTH_FAILED`；逾時 → `TIMEOUT`（會砍掉程序）；模型不支援 → `INVALID_MODEL`；沒有回答 → `MALFORMED`。取消：`generate(..., cancel_event=threading.Event)` 會砍掉程序。若 Codex 還是用了工具，回應的 `metadata.tool_items` 會列出來。
5. Feature flag：`config/models.yaml` 的 `codex_subscription.enabled: false`。`SAI_CODEX_SUBSCRIPTION=1` 開啟，`0` 強制關閉。開啟時它排在每條鏈的第一位。`local_only` 不允許它。模型用 `SAI_CODEX_MODEL` 或 Settings 的模型設定；空字串表示方案預設模型。
6. 測試 `tests/test_codex_sub_adapter_001.py`：15 個，用假的 codex 腳本，不呼叫模型。

## 官方能力矩陣（2026-11-05 查證）

| 能力 | 狀態 | 依據 |
|---|---|---|
| `codex exec` 非互動模式、`--json` JSONL 事件 | 可用，已實測 | learn.chatgpt.com/codex/non-interactive-mode |
| ChatGPT 方案登入（`codex login`） | 可用，本機已登入 | learn.chatgpt.com/codex/auth |
| 每回合 token 用量 | 可用（`turn.completed.usage`） | 同上，已實測 |
| 方案剩餘額度 | 不提供 API，只在 ChatGPT 設定 → Usage | learn.chatgpt.com/codex/pricing |
| Python SDK（`pip install openai-codex`） | 官方標示 stable，未採用 | learn.chatgpt.com/codex/codex-sdk |
| App Server（JSON-RPC） | stdio 可用；WebSocket 為 experimental | learn.chatgpt.com/codex/app-server |
| 唯讀沙箱、關閉 shell 與網搜 | 可用，已實測（四個任務都沒有工具事件） | config reference |
| 本機、開源 app 使用 ChatGPT 方案 | 允許 | developers.openai.com/siwc/token-sharing-open-source |
| 付費或遠端託管 app | 需另向 OpenAI 申請 | 同上 |
| App Server 驗證用於商業或託管服務 | 不允許 | learn.chatgpt.com/codex/app-server |

沒用 Python SDK 的原因：它也是驅動同一個 app-server。CLI 已經能跑，不必多加一個依賴。正式整合時可以再評估。

OpenAI Terms of Use 與 Service Terms 頁面回 403，沒讀到全文。商業化結論只根據 Codex 文件。正式整合前，Owner 應自己讀過條款。

## 真實對照紀錄（Owner 的 ChatGPT 方案，CLI 0.166.0-alpha.5.1）

| 任務 | 結果 | 延遲 | 輸入/輸出 token | 品質 | 可否生產使用 |
|---|---|---|---|---|---|
| 問答（RAG 三句解釋） | 成功 | 8.1 s | 13,152 / 96 | 正確、繁中 | 本機可以 |
| 摘要（兩點） | 成功 | 7.6 s | 13,249 / 115 | 只用原文 | 本機可以 |
| Library 萃取（JSON） | 成功 | 8.8 s | 13,271 / 232 | JSON 可解析，3 個 quote 全部逐字 | 本機可以 |
| Domain Report 子步驟（JSON） | 成功 | 10.4 s | 13,165 / 161 | JSON 可解析，4 個子問題 | 本機可以 |
| 逾時（2 秒） | `TIMEOUT` | 2.1 s | — | — | — |
| 指定 `gpt-6.1-sol` | 成功 | — | — | — | — |
| 不存在的模型 | `INVALID_MODEL` | — | — | 訊息：not supported with a ChatGPT account | — |

提示詞是代表性樣本，不是 Sai 主流程的真實 prompt。主流程沒有改，也沒有自動發動任何工作。

每次呼叫約有 13k 輸入 token 是 Codex 自己的 agent 提示（其中 8.4k 命中快取）。這會吃方案額度，短問題也一樣。延遲約 8–10 秒，比直接 API 慢。

## 安裝、登入與撤銷

1. 安裝：Codex 桌面版或 `npm i -g @openai/codex`。Sai 先找 PATH 上的 `codex`，再找桌面版內附的 `codex.exe`。也可以設 `SAI_CODEX_BIN`。
2. 登入：在終端機跑 `codex login`，選 ChatGPT。用 `codex login status` 確認。
3. 開啟：設定頁的「ChatGPT 訂閱（Codex）」卡片打開開關（CODEX-SUB-SETTINGS-001 起）。`.env.local` 的 `SAI_CODEX_SUBSCRIPTION=1` 會強制開啟並鎖住開關。
4. 關閉：關掉開關。`SAI_CODEX_SUBSCRIPTION=0` 會整個移除這張卡。
5. 撤銷登入：`codex logout`。ChatGPT 網頁上的 session 也可以登出。

## 風險

- 用量上限一到，flag 開著時會退到下一條路線（Anthropic、OpenAI 付費 API）。回應會標 `degraded`，attempts 會記下 `QUOTA_EXHAUSTED`。這是可見的，但仍是退到付費 API。
- Codex CLI 是 alpha 版號，事件格式可能變。`turn.failed` 與 `error` 的欄位，官方沒有範例；目前只能照實測與合理推斷解析。
- 方案剩餘額度看不到，Settings 無法畫用量條。
- 主流程目前沒把取消訊號傳到 provider，所以真正能用的只有逾時。
- 不支援圖片（`supports_images = False`，有圖會被既有規則擋下）。

## 沒做什麼

- 沒有 Settings 或 Home 的入口；目前只能用環境變數開啟。
- 沒有改 SPEC，也沒有加 ADR。這是 PoC。
- 沒有讓路由器把取消訊號傳給 provider。
- 沒有測登入失效的真實情境，因為那要登出 Owner 的 Codex。改用假 CLI 測。
- 沒有跑完整 pytest（CI 會跑）。
- 沒有合併 `main`。

## 要人決定什麼

1. Codex 失敗時，要不要允許退到付費 API？還是 flag 開著時只退到免費路線？
2. 要不要做正式整合：Settings 入口、SPEC 段落、ADR？
3. 每次約 13k token 的 agent 開銷可以接受嗎？還是 Library 長工作仍走 API？
