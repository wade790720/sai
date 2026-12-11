---
name: review-gates
description: Sai 的審查關卡。依這次改到的檔案，決定要跑哪些檢查、載入哪些 skill（vercel-*、better-*、zh-tw-writing、pstack）。動手前先看「開工」，推分支前走完「關卡」。
---

# 審查關卡

規則衝突時，照這個順序：工單、`AGENTS.md` 和 SPEC、`design-rules.md`、這一頁、外部 skill。外部 skill 的數值和 Sai 的代號不同時，用 Sai 的代號。

只載入這次用得到的 skill。沒改畫面就不載入 `better-*`，沒改 React 就不載入 `vercel-*`。

## 開工：選 pstack 流程

| 這次要做的事 | 用什麼 |
| --- | --- |
| 改一個檔案、做法明顯 | 直接做，不進 pstack |
| 跨檔案、改到別人呼叫的函式 | `pstack:poteto-mode`，選 Feature 或 Refactoring |
| 原因不明的 bug | `pstack:poteto-mode` 的 Bug fix，先重現再修 |
| 看不懂現有程式，或想知道當初為什麼這樣寫 | `pstack:how`、`pstack:why`，ADR 用 `ctx.py adr` 查 |
| 新的模組邊界或資料形狀 | `pstack:architect`。改到架構時，先取得 Owner 同意 |
| 改共用函式、儲存格式、設計代號 | `pstack:blast-radius`，列出會受影響的地方並實際執行確認 |

pstack 決定做事的方法，工單決定範圍。pstack 建議的額外工作寫進報告，不順手做。

## 關卡：推分支前

每一關通過才進下一關。

1. **機器檢查。** 跑 `AGENTS.md` 規則 5 的指令，再跑 `pytest -q tests/test_slop_ratchet.py tests/test_code_rules.py tests/test_import_direction.py`。改到 `ui/` 時加跑 `npm run lint`。數量變少時執行 `python tests/test_slop_ratchet.py --write` 或 `python -m tests.test_code_rules --write`，數量變多時改程式，不改基準檔。
   - `test_code_rules.py` 跑 ruff 和 mypy，版本固定在 `pyproject.toml`，用 `pip install -e .[dev]` 安裝。新程式碼不能有新的 ruff 或 mypy 錯誤，基準檔是 `tests/code_rules_baseline.json`。只檢查 git 追蹤的檔案，新檔先 `git add` 再跑。
   - 修掉一個錯誤，只有在那個檔案被搬走或改名時，才能抵掉別的檔案裡同規則的新錯誤。檔案還在，就不能抵。
   - 數量取決於 `constraints.txt` 裡的套件版本，CI 照它安裝。本機要和 CI 數字一致，就用 `pip install -e .[dev] -c constraints.txt`。`constraints.txt` 適用 Python 3.10 以上，每個 Python 版本各取對應的那一行。升版本要單獨一個 commit，不改任何 Python 檔，再用 `python -m tests.test_code_rules --repin` 記錄變動的數量。版本沒變（只改註解或空白），`constraints.txt` 和基準檔以外有檔案改動，或有 ruff、mypy 讀得到的未追蹤檔時，`--repin` 會拒絕。
   - 審查 `--repin` 的 commit：只能改 `constraints.txt` 和基準檔。逐一確認每個變動的鍵符合升級的版本：函式庫升級只動 mypy 的鍵，ruff 的鍵只在 ruff 升級時才動。
   - `ruff format` 只檢查這次分支和 origin/main 分岔點之間改到的行，用 `ruff format --range=<第一行>-<最後一行的下一行> <檔案>` 只排自己改的行，不要整個舊檔重排。
   - 改到 `sai/knowledge/library_jobs.py` 的送出、`process`、`recover`、`retry` 或扣費時，跑 `verify-library-jobs-send-once` skill 的形式檢查；模型和程式對不上時，先用 `pstack:maintain-formal-verification-skill` 更新模型。
   - 改到 `sai/erase.py`、`sai/backup.py` 的 `restore_backup`／`_unpack`、`sai/runtime/server.py` 的 `_erase_if_requested` 或 `/v1/data/erase` 時，跑 `data-erase-restore` skill 的形式檢查；出現 `MODEL_STALE` 時，先照該 skill 更新模型。
   - import 方向寫在 `tests/import_rules.json`：runtime 不引用 `sai/core/` 的舊模組，`sai/models/` 不引用存放個人資料的模組，`sai/`、`scripts/`、`tests/` 都不引用 SAI-269 刪掉的舊模組。畫面呼叫 runtime 一律經過 `ui/src/lib/runtimeApi.ts`，由 `runtimeApi.lint.test.ts` 檢查。新增例外要先取得 Owner 同意。
   - `pyproject.toml` 的 `[tool.ruff]`、`[tool.mypy]` 和底下的表，以及 `test_code_rules.py` 裡對應的 `REVIEWED_CONFIG`，改動前要先取得 Owner 同意，和 `import_rules.json` 的例外一樣。其他地方不能放 ruff 或 mypy 的設定檔。改動 `tests/test_code_rules.py`、`tests/test_slop_ratchet.py`、`tests/test_import_direction.py`、`.github/workflows/ci.yml` 的 "Code rules" 步驟、`[tool.pytest.ini_options]` 或 `conftest.py` 的 pytest hook，也要先取得 Owner 同意，因為這些地方都能讓檢查略過。
2. **清理 diff。** 依序用 `pstack:deslop` 和 `pstack:no-comments`，範圍只有這次的 diff。帶工單或 ADR 編號、又說明了原因的註解要保留。
3. **專項檢查。** 照下面的表。
4. **實際操作。** 畫面或 runtime 行為有變時，用 `verify` skill（`.claude/skills/verify/SKILL.md`）開隔離的環境操作一次，深色和淺色主題都看。入口或操作方式有變時，用 `pstack:maintain-verification-skill` 更新它的 `features/`。新增使用者看得到的功能時，在 `features/` 加一個功能檔，並在 `features/README.md` 的清單加一行。
5. **獨立審查。** 下面任一項成立時才需要，審查者不能是寫程式的代理：
   - 改到 `data/` 的格式、遷移、刪除、金鑰、Workspace 隔離或對外連線：`pstack:thermo-nuclear-review`。
   - 重構，或讓已經超過 1000 行的檔案再變長：`pstack:thermo-nuclear-code-quality-review`。
   - 兩者都成立：`pstack:thermos`。
   - 設計有爭議：`pstack:interrogate`，在寫程式之前用。

## 專項檢查：改到什麼，用什麼

| 這次改到 | 載入 | 檢查什麼 |
| --- | --- | --- |
| 元件的 props、變化型、context | `vercel-composition-patterns` | 沒有一直增加的 boolean prop，用具名變化型或 `children` |
| 元件內部、hook、effect、資料讀取、動態載入 | `vercel-react-best-practices` | 多餘的 render、effect 依賴、依序等待的請求、bundle 大小 |
| 互動控制項、表單、對話框、焦點 | `better-accessibility` | 只用鍵盤走完一次，每個控制項有名稱和狀態 |
| 版面、間距、響應式 | `better-layout` | 窄視窗和長文字不會切掉或重疊 |
| 按鈕、錯誤、空狀態、確認的文字 | `better-writing` | 說清楚發生什麼事、下一步做什麼 |
| 字級、換行、截斷 | `better-typography` | 中英混排、截斷、數字對齊 |
| `tokens.css` 的顏色、狀態色 | `better-colors` | 兩個主題都實際量過對比 |
| 圓角、陰影、圖示 | `better-ui` | 巢狀圓角、圖示對齊 |
| transition、動畫 | `better-motion` | 先問需不需要動，再看減少動態效果 |
| 整個畫面或一條完整流程 | `better-interface` | 它會依序載入上面七個，一次只審一條流程 |

- 跳過只適用 Next.js 的規則，以及需要新套件（例如 SWR）的規則。
- 星圖引擎（`replica/`）不是 React，不用 `vercel-*`。
- `/interface-review`（審查介面變更）、`/break`、`/state-machine`、`/variant` 只有 Owner 能啟動。大的介面變更，在報告最後建議 Owner 執行 `/interface-review`。

## 做元件

完整規則在 [`design-rules.md`](../../../docs/handbook/reference/developer/design-rules.md)。順序不能跳：

1. **先查。** 看 `/?view=components` 和 `design-rules.md` 的元件清單。
2. **有就用。** 畫面的 CSS 只管位置和寬度。
3. **差一點就擴充。** 在原元件加具名的變化型，不複製一份，不加開關型的 boolean prop。
4. **真的沒有就先問 Owner。** 說明現有元件為什麼不適用，以及新元件的名稱和用途。
5. **只有一個畫面用的組合** 留在那個 feature 的資料夾，裡面的控制項仍然用共用元件。
6. **改共用元件或代號時，** 先搜尋每個使用的地方，逐一打開看，並在報告列出看過哪些。
7. **補齊。** 展示頁、`components.test.tsx`、兩個 `vercel-*` 檢查。`design-rules.md` 是受保護的路徑，工單沒寫就把要改的句子放進報告。

## 中文寫作：兩套規則的分工

| 文字 | 用什麼 |
| --- | --- |
| 註解、docstring、commit、英文文件 | `unslop` |
| 手冊的核心頁、對外說明、給別人看的長報告 | `zh-tw-writing` 全套，含逗號和句號的節奏 |
| `ui/src/locales/zh-TW/` | 先用 `better-writing` 決定說什麼，再用 `zh-tw-writing` 檢查台灣用語、標點和 AI 腔。不套逗號比例 |
| 操作步驟、測試指引、`reference/` 的規則頁 | `zh-tw-writing` 的用語和標點。不套逗號比例 |

- `unslop` 的「一句一個意思」（第 28 條）只管英文。中文長文把同一個主題的短句用逗號接起來。
- 產品名詞以 `docs/handbook/glossary.md` 為準，優先於 `zh-tw-writing` 的用語表。
- `zh-tw-writing` 裝在使用者層級。環境裡沒有時，照 `unslop` 的 Chinese 一節，並在報告寫明。
- 核心頁只有 Owner 能改。代理只提出修改建議。

## 報告加一段

在工單報告裡寫：走了哪幾關、載入哪些 skill、用了或擴充了哪些元件、跳過哪一關和原因。沒有跑的檢查不寫成通過。
