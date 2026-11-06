# RUNTIME-SERVE-UI-001 開發報告

使用者只啟動 Python runtime，就能在同一網址開啟 build 好的 Sai 介面並對話。維護者沿用標準函式庫 HTTP server，不需要新增套件或啟動 Vite。

本次從 main `635c078443fbfdae26fee2a2d099b2e45286c340` 建立獨立 worktree，分支為 `codex/runtime-serve-ui-001`。以下數字全部來自本機執行，沒有將本機結果寫成 CI 結果。PR CI 與 Owner 合併、產品驗收另行確認。

## 已完成

- 固定從程式 checkout 的 `ui/dist` 送出 HTML 與靜態資產，與 `SAI_ROOT` 的資料位置分開。
- `/settings` 回傳介面 shell，直接重新整理不會得到 HTTP 404。實測現有前端會將網址正規化成 `/` 並顯示 Home，沒有變更前端導覽規則。
- 未 build 時 `/` 回傳 503，內容包含「介面尚未 build」與 build 指引；API 繼續可用。
- 正式 build 以頁面 origin 呼叫 API，保留明確的 `VITE_SAI_API` 覆寫、Vite 開發預設與沙盒切換。
- 只新增目前 listener 的精確同源信任，保留既有設定來源。敏感 GET 在沒有 Origin 時必須帶有瀏覽器的 same-origin metadata。沙盒子程式取得父 runtime 的精確來源。
- 拒絕 `../`、編碼繞過、Windows 路徑與符號連結逃逸；缺少的資產與未知 API 不會回傳 HTML。

## 驗證

| 執行 | 本機結果 | 證據 |
|---|---|---|
| `pytest -q -m quick`，最後程式版本 | 673 passed, 1 skipped, 3891 deselected in 246.09s (0:04:06) | `work/ci-fix-quick.log` |
| `npx vitest run --dir src` | 51 個檔案、302 項通過 | `work/vitest.log` |
| `npx vite build` | 通過；既有大 chunk 提示仍在 | `work/vite-build.log` |
| 新增 HTTP 安全與來源回歸測試 | 53 項通過 | `work/http-final.log` |
| 受影響既有來源、附件、Host 與沙盒測試 | 148 項通過、1 項未選取 | `work/implementation.md` |
| 只開 runtime 的 Edge 瀏覽器 | 首頁、MOCK 回答與重新整理已截圖 | `outputs/browser/report.md` |

所有證據位於本機 `C:/Users/Wade_TPE/Documents/Codex/2026-11-06/new-chat-2`。首頁與回答截圖為 `outputs/browser/homepage.png` 與 `outputs/browser/chat-response.png`。瀏覽器的來源與 API 請求紀錄保存在同一證據資料夾，未使用 8787。對話為 MOCK，不宣稱測試了真實模型。

指定的 curl 使用 `--path-as-is`。依工單更新後的端點，`/` 為 200，`/settings` 為 200，`/v1/status` 為 200，`/../secret` 為 400。工單初版的 `/v1/health` 原本就不存在，仍為 404 JSON；既有 `/health` 為 200。詳細回應保存在 `outputs/browser/curl-results.json`、`status.headers`、`status.body` 與對應 headers、body 檔。

舊版基準產生 6 個預期 HTTP 失敗與 1 個預期前端 base 失敗，證明測試能區別修改前後，見 `work/baseline.log`。獨立審查找到 HTTP 80 埠的 origin 正規化問題，已修正並補上測試；後續獨立審查沒有發現待修正問題，見 `work/review-astra.md` 與 `work/final-review.md`。Prove It Works 原則促使驗證直接使用 build 產物與瀏覽器；Model the Domain 原則使靜態檔案規則集中在單一 responder 與不可變回應型別。

## CI 回歸修正

第一次 CI 在提交 `bad44409` 發現 3 個回歸。Python full suite 為 4568 passed、3 failed、4 skipped，candidate-trace 為 178 passed、3 failed。兩個工作遇到相同問題，並非兩組不同缺陷。

靜態 responder 現在先將原始、明確的 API namespace 交回既有 dispatcher，保留非法 turn ID 原有的 404。API HEAD 重新使用既有 `send_error(501)`，保留關閉連線與不執行後續 pipeline 的契約。沒有放寬靜態路徑檢查，也沒有修改既有測試的預期值。

本機先重現 3 個失敗，修正後完整相關測試檔 130 項通過，quick suite 結果已列在上表。獨立審查通過，見 `work/ci-fix-review.md`。CI 證據分別為 [初次 full suite](https://github.com/wade790720/sai/actions/runs/42250631702) 與 [初次 candidate-trace](https://github.com/wade790720/sai/actions/runs/42250631593)。修正提交的 CI 結果另列於 Notion 報告。

## 未做與刪除

沒有新增套件，沒有改動 Vite 開發設定、Tauri、v8.4 介面、資料搬家、登入、對外連線或 protected paths。沒有停止、重啟或寫入 Owner 的 8787 runtime 與真實 data。移除正式版固定 8787 的預設路徑，改以頁面 origin；開發版原有預設仍保留。依獨立 no-comments 審查刪除 4 段重複註解，沒有 HOLD、恢復註解或未編碼限制。

## 仍待決定

沒有新增產品決策。Owner 合併 PR，CI 與產品驗收各自判定。現有 `/settings` 前端正規化行為與大 chunk 提示已如實記錄，沒有擴大本工單修正範圍。

## 測試指引

1. 在本分支 `ui` 執行 `npx vite build`，不啟動 Vite。
2. 使用獨立 scratch `SAI_ROOT`、`SAI_REQUIRE_ISOLATED_ROOT=1` 與非 8787 埠啟動 runtime。使用測試用 MOCK 設定，不放入真實金鑰。
3. 開啟 `http://127.0.0.1:<port>/`，確認首頁出現。
4. 在「Ask Sai…」輸入問題並送出，確認旁邊的回答面板收到標示為 MOCK 的回答。瀏覽器 API 請求必須使用相同埠號。
5. 直接開啟 `/settings` 並重新整理，確認仍載入介面。現有前端將網址導回 `/`，預期顯示 Home。
6. 在實際導覽中開啟「Settings」並進入、退出沙盒，確認頁面與 API 正常。這項檢查只能使用隔離 runtime 與資料。
7. 在 task-owned checkout 暫時將 `ui/dist` 改名，開啟 `/`，確認出現「介面尚未 build」，並確認 `/health` 仍回應，再復原目錄。
8. 不要停止或重啟 8787，也不要使用 Owner 真實 data 進行本測試。
