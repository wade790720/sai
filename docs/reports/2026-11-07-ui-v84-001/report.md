# UI-V84-001 開發與驗證報告

目標是讓 Sai 使用 v8.4 外殼，將今天、對話與地圖接到既有 runtime，再交給桌面票包裝。

## 已做與未做

SPEC 0.36、ADR-109 與授權範圍內的 v4-home 說明已同步。三頁使用實際 runtime 讀取，保留既有對話持久化、附件、研究同意、引用與知識確認流程。前進／後退使用瀏覽器歷史。新增深淺色、說明與設定入口。

原型採左側導覽與頂部工具列。本版依工單在頂部提供搜尋、今天、對話與地圖，桌面寬度另保留原型左側入口。不是將 MOCK HTML 貼進 React。沒有加入審閱頁、你頁、自主等級、地形、未來模擬、時間開關、新 API、登入或資料搬家。Tauri 屬於下一張票。

舊版由 `/?legacy=1` 明確保留，既有影片、重點、對話與開發文件 query 入口仍可用；沙盒保留原本有標示與身分檢查的舊版 host。其仍可到達的元件與測試沒有當成死碼刪除。刪除的是舊路由組合與 Python `/settings` 寫死分支、它的專用測試案例，改以一般 extensionless 路由行為測試取代。

## 原型區塊與資料對照

| 區塊 | 本版來源或處理 |
| --- | --- |
| 問候、日期 | 本機日期；不虛構姓名、相處時間或個人判斷 |
| 本週動態 | GET /v1/activity/year?days=7，顯示實際收錄、計畫、回顧與休息紀錄 |
| 今天計畫 | GET /v1/daily/{date}；無計畫就顯示空狀態 |
| 待確認項目 | GET /v1/universe 的可治理 PROPOSED candidates；只讀摘要，不自動確認 |
| 對話列表、開啟、送出 | 既有 /v1/conversations 與 /v1/chat，透過原 useConversation |
| 回答來源 | 原 AssistantMessage、UsedLine 與 WhyPanel 的真實 metadata，不填假引用 |
| 地圖與走進領域 | /v1/universe、/v1/world/graph、/v1/library/sources；沿用實際放置與知識索引 |
| 圖書館、精華與報告 | 沿用 LibraryView 的既有 /v1/library、/v1/essence、/v1/domain-reports 讀取與同意流程 |
| 搜尋、設定 | 原全域搜尋與 SettingsView；金鑰不進新外殼 |
| 原型人物故事、10 年後、地形、自主等級、時間開關、審閱與你 | 不放 |

## 本機驗證

所有下列數字來自本次 Windows 本機執行，不是 CI。

- `npx vitest run --dir src` 通過，51 files、302 tests。
- `npx tsc -b --pretty false` 與 `npx vite build` 通過。既有大型 bundle 提示仍存在，沒有把提示當成失敗或效能改善。
- `pytest -q -m quick` 通過，679 passed、1 skipped、3891 deselected。
- `pytest -q tests/test_runtime_serve_ui_001.py` 通過，55 passed。
- 文件 brief 與 validate_docs 通過。獨立契約審核指出第一筆 LOG 的 spec_impact 預設 NONE 不正確，已用後續 append-only 紀錄更正，沒有改寫舊列。
- 隔離 runtime 使用 19341 空資料與 19342 資料 fixture。三頁各有空資料與有資料截圖，另有深淺色、載入中、連線失敗、領域內頁與窄視窗截圖。
- 有資料 fixture 使用正式 store 寫入明確示範的 MOCK 資料，放在 scratch SAI_ROOT。未讀取或寫入 Owner 的 data，未操作 8787。
- 瀏覽器實測開舊對話、跨頁返回仍保留對話、送出 MOCK 訊息與重新整理後還原 transcript。首次 smoke 錯把送出中的 phase 元件當成答案，改為等待非 phase 的答案後重新驗證通過，沒有更動產品來迎合錯誤選擇器。

證據保留在 `C:/Users/Wade_TPE/Documents/Codex/2026-11-07/pstack-poteto-mode-c-users-wade/outputs/ui-evidence/`，原始檢查 log 位於同層 work。證據不進 Git。獨立流程審查在修正版本通過；PR CI 的 Python 與前端由 run42264946801 通過；candidate-trace 由獨立的 run42264946832 通過，兩次都對應 241620b1。合併結果另行回寫 Notion，不將工程驗證當成 Owner 產品驗收。

## 測試指引

獨立指定版本檢查在 `9d7bb2cd` 找出淺色聊天泡泡、地圖提示框與設定面板的背景對比問題，判定 FAIL，阻止合併。修正將舊固定背景移到共用語意 tokens，並完整定義淺色表面，不再只覆寫前景文字。本機重新建置後以實際 computed style 驗證聊天泡泡、歷史搜尋、輸入框、地圖提示與設定標題，五個樣本均超過 4.5 的檢查門檻；結果來自 `outputs/ui-evidence/light-contrast.json` 的本機執行。[新的獨立 PASS+NOTES](https://github.com/wade790720/sai/pull/82#issuecomment-6691624252) 覆蓋 `241620b1`，確認 302 個前端測試、26 個實際對比樣本與操作流程通過。引用證據使用明確標示 MOCK 的本機文字 fixture，經正常 ConversationStore 與 finalize_citations、實際 API 載入後，驗證來源預覽、鍵盤操作與重新整理持久化；不宣稱真模型或即時檢索驗證。

1. 在隔離 runtime 開啟 `/today`，確認本週動態、計畫與待確認項目。無紀錄時應顯示空狀態。
2. 點「對話」，開一個舊對話，再送訊息。檢查回答與既有來源說明，重新整理後對話仍在。
3. 點「地圖」，放大、縮小、走進一個知識領域，再用麵包屑回到上一層。圖書館仍能開啟來源、精華與報告。
4. 切換深淺色，開啟「使用說明」與「設定」。模型供應商設定仍可使用。
5. 直接重新整理 `/today`、`/chats`、`/map`，確認不會 404。不存在的 `.js` 或 `.css` 檔案仍應 404。
6. 停止你自己建立的隔離 runtime，確認各頁顯示失敗，而不是假資料。不要停止 Owner 的 8787 runtime，也不要使用真實 data 驗證。
