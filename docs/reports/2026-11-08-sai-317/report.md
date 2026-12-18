# SAI-317 審查推測：畫面證據

環境：isolated runtime（埠 8831 到 8833），`SAI_ROOT` 在 worktree 的 `.sai-fixtures/`，自己的 vite cacheDir，Playwright headless，1280×900。

## 三種資料情境

- `empty.png`：empty 情境。顯示「沒有待審的推測。」與下一步說明，沒有 MOCK、沒有全選列。
- `sparse.png`：3 條脈絡，1 條 CANDIDATE。顯示「興趣 · 1」，來源行「來自 2024-03 的 Instagram 貼文 · 建立於 2026-11-08」，四個按鈕。
- `heavy.png`：200 條脈絡，66 條 CANDIDATE。顯示「全選（66）」與「偏好 · 22」，長標題不破版。heavy 工作區載入很慢（`GET /v1/library` 約 45 秒），和審查畫面無關。

## SAI-313 Instagram 端到端

資料在 `tests/fixtures/instagram_export`，腳本是同資料夾的 `import_instagram.py`，埠 8831。

1. create → attachments（posts 5、files 4）→ inventory → release → confirm，得到 4 條 CANDIDATE。
2. 在 UI 上確認第一條、劃掉第二條：
   - `PATCH /v1/context/ctx_02f16cf7ff92 {"confirm": true}` → 200
   - `PATCH /v1/context/ctx_b06fca8d2727 {"reject": true, "reason": ""}` → 200
3. `instagram-candidates.png` 是動作前，`instagram-after-confirm-and-crossout.png` 是動作後（剩 2 條）。API 顯示一條 CONFIRMED、兩條 CANDIDATE。

## 觀察

- Instagram 候選的標題是檔名（例如 `instagram-2024-05`），內容是整個月的原文，要改需要動匯入端，不在本票範圍。
- 收起來（DELETE）在後端沒有還原路徑，待 Owner 決定。
