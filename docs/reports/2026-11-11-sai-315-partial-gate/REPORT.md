# SAI-315 · Private Beta Release Gate — PARTIAL（自動化閘門盤點）

**日期：** 2026-11-11  
**結果：** PARTIAL（Owner 鎖死 overnight 定義：只交自動化報告；不做 Owner 真資料打分、不做桌面安裝／更新實測；不改 ROADMAP；不標 SUCCESS）  
**main HEAD 當時：** `1b42c32f`（含 SAI-320 / 338 / 334 / 336）

## 閘門條件對照

| # | 條件 | 自動化結果 | 狀態 |
|---|------|------------|------|
| 1 | UI 找不到任何 `data-mock`；「顯示 MOCK」與假內容程式碼刪掉 | 非測試原始碼仍有 **26** 處 `data-mock`（`workspace.css` 15、`engine.js` 8、`mock.tsx` 3）；`bMock`／`tools.mock` 仍在 `SaiWorkspace.tsx`、`markup.ts` | **FAIL** — 需開修正單刪除 MOCK 開關與剩餘虛線框 |
| 2 | 五種資料量（empty / 1m / 3m / 3y / 10y）每個畫面檢查、無版面問題 | `scripts/ui_fixtures.py` 已定義五種 scenario（CLI `--scenario {empty,1m,3m,3y,10y}`）。本 overnight **未**對五種資料量跑瀏覽器走查／截圖 | **UNVERIFIED** — 需 Owner 或專職走查單 |
| 3 | 全新資料走完第一次使用，各畫面顯示本人資料 | 未執行（需隔離 runtime + 人工） | **UNVERIFIED** |
| 4 | Owner 用真資料走過每個畫面並打分 | Owner 外出／overnight 明確不做 | **BLOCKED（Owner）** |
| 5 | 資料可匯出、可整個刪掉 | `sai/knowledge/archive_export.py`（館藏匯出）、`sai/runtime/world_reset.py`（世界重置）存在；完整「帳號級刪除」雲端路徑票面亦標為雲端上線前。桌面端匯出／整個刪除是否達驗收話術 → 未實測 | **PARTIAL／需實測** |
| 6 | 安裝、更新、備份還原可靠（桌面版） | `sai/backup.py` 有 create／verify／restore；DESKTOP-TAURI-001 狀態已有（`systems/sai-core-runtime-ui`）。本 overnight **未**實測安裝／更新／備份還原 | **UNVERIFIED（桌面實測）** |
| 7 | 全部通過才 SUCCESS + ROADMAP v2 shipped | 未全部通過 → 依票面與 Owner 選項 A：**PARTIAL**，**不改 ROADMAP** | **PARTIAL** |

## 掃描產物

- `scan.json` — `data-mock` 計數與檔案、MOCK 開關引用、fixture／backup 存在性  
- `scan_gate.py` — 可重跑的一鍵掃描（非正式產品腳本）

## 建議後續修正單（本票不開碼）

1. **刪除「顯示 MOCK」與剩餘 `data-mock` 示範殼**（閘門 #1）  
2. **五種資料量 UI 走查＋截圖包**（閘門 #2，可重用 `ui_fixtures.py`）  
3. **第一次使用全新資料走查**（閘門 #3）  
4. **Owner 真資料打分場次**（閘門 #4）  
5. **桌面匯出／整個刪除／備份還原實測紀錄**（閘門 #5–6）

## 不做（本 overnight）

- 不改產品程式碼、不改 ROADMAP、不標 v2 shipped  
- 不停／不重啟 8787  
- 不呼叫真模型打分  

## 測試指引：無

（本票為驗收報告；無新可見產品變更。）
