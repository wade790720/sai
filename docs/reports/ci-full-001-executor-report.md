# CI-FULL-001 執行者報告

分支：`claude/ci-full-001`，從 `main` 的 `74b968f` 開出；PR #53。不進 `main`，由 Owner 合併。

## 做了什麼

1. **測試沙盒的漏洞**：`tests/conftest.py` 在一般測試裡清掉 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY`（含小寫）。
   - 原因：proxy 在本機時（例如本機的 Clash、公司 proxy、雲端 agent proxy），對外連線會先連到本機 proxy。守衛只擋「非本機」連線，所以會被放行，再由 proxy 轉出去。
   - 新增回歸測試 `test_15_no_proxy_can_carry_egress_past_the_guard`。
2. **大寫真實根目錄的測試**：只在大寫路徑確實指向同一個資料夾的系統上執行，也就是 Windows 與 macOS 這類不分大小寫的檔案系統。在分大小寫的檔案系統上，大寫路徑是另一個不存在的資料夾，沒有東西需要拒絕，所以跳過。
3. **vitest 不再受電腦語系影響**
   - `ui/src/test/setup.ts` 把 `navigator.languages` 固定成產品預設的 zh-TW。
   - 排序改用 `ui/src/i18n/collate.ts` 的 `compareLabels`，依介面語言排序，不再依作業系統語系。改動位置：`highlight/model.ts` 3 處、`knowledge/scenes.ts` 1 處。這也修正了產品行為：同一份清單在中文和英文電腦上，原本排出來的順序不一樣。
4. **不穩定的測試**：`test_12_14_second_test_gets_a_fresh_root` 要靠模組變數接收另一個測試留下的狀態。平行執行時，兩個測試有時被分到不同的 worker，結果隨機失敗：在未修改的 main 上，平行執行 5 次就有幾次失敗。現在改成：沒有接到對方的狀態就略過並寫明原因；依序執行時照樣完整檢查。不修的話，新的 CI 會隨機變紅。
5. **依賴**：`pypdf` 改成 `pypdf[crypto]`。只限制編輯、開啟不需密碼的 AES 加密 PDF 現在可以讀取。加密 PDF 的測試也需要它來產生測試檔；原本本機測得過，只是因為容器裡剛好裝了 `cryptography`。
6. **`.github/workflows/ci.yml`**：每個 PR（以及推到 main）都在 Linux 上跑。
   - Python 3.13：validate_docs 與完整 pytest（會先安裝 UI 套件，因為有 Python 測試透過 node 檢查 UI）。
   - Node 22：vitest、lint、build。
   - 原本的 Windows `candidate-trace.yml` 不變。
7. AGENTS.md 第 5 條改成：完整測試由 CI 在每個 PR 執行，PR 要全綠才合併。CURRENT_STATE `systems.test-isolation` 補上說明。

## 驗收對照

- 修改前：完整 pytest 有 2 個失敗，vitest 有 5 個失敗。在 Linux、英文語系的環境下，未修改的 main 也一樣失敗。
- 修改後：
  - 本機：完整 pytest 4344 passed、4 skipped；vitest 271/271，在 en-US 與 zh-TW 語系下都通過；build 成功；lint 0 個錯誤（有 32 個既有警告）。
  - CI（PR #53，最後一次提交）：Python job、UI job、Windows candidate-trace 三個全部通過。
  - CI 第一次執行時抓到 2 個本機沒發現的問題：缺 `cryptography` 依賴、Python job 缺 UI 套件。兩個都已修正。

## 沒做什麼

- 沒有替 main 開分支保護（要求 CI 通過才能合併）。這要由 Owner 在 GitHub 設定裡開啟：Settings → Branches → Add rule → Require status checks。
- 沒有在 CI 跑 Playwright 端對端測試，因為它需要隔離的 runtime 與瀏覽器。這可以另開 ticket。
- 沒有處理 lint 的 32 個既有警告。

## 要人決定什麼

1. 要不要開分支保護，讓 CI 沒過的 PR 不能合併。
2. 合併 #53 之後，DATA-SAFETY-001 與 TURN-COST-001 的 PR 才會自動跑新的 CI。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q -n 4 --dist loadgroup`（執行者本機）：4344 passed、4 skipped，196.99s。CI（Linux、`-n auto`）：通過。
- `npx vitest run --dir src`：271 passed（en-US 與 zh-TW 語系都測過）。
- `npm run build`（tsc 加上 vite build）：成功。

## 測試指引

對應頁面：`docs/handbook/05-tester/library.md` 與 `home-knowledge.md`。

1. 知識頁和劃線選擇器裡的概念與領域清單，排序跟著介面語言走。介面是中文時，中文標籤排在英文前面；切到英文介面時，英文排前面。
2. 上傳「只限制編輯、開啟不需密碼」的加密 PDF：預期可以讀取內容；需要密碼才能開啟的 PDF 仍然顯示為已加密。
3. 不要做的事：不要接正式的 8787 runtime 或真實的 `data/` 來測。
