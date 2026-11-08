# SAI-311「Sai 眼中的你」畫面證據（修正輪）

環境：isolated runtime（`SAI_AUTOSTART=isolated`），`SAI_ROOT` 在 worktree 的 `.sai-fixtures-311/fix-<情境>`，runtime 埠 8911 到 8913，UI 埠 5311 到 5313，vite 用自己的 cacheDir。資料由 `scripts/ui_fixtures.py --scenario empty|sparse|heavy` 產生。MOCK 關閉。視窗 1440 × 900，playwright-core 加 Chromium。

| 檔案 | 情境 | 內容 |
|---|---|---|
| 01-empty.png | empty | 空狀態：「Sai 還不認識你。」與下一步「寫下第一條個人脈絡」。 |
| 02-sparse-before.png | sparse | 動作前的 3 句。 |
| 03-sparse-after-confirm.png | sparse | 對一筆候選按確認：確認按鈕消失，標記變成「你已確認」。 |
| 04-sparse-after-crossout.png | sparse | 對另一句按劃掉：它離開清單；提示「已劃掉。Sai 不再用這一句。它在變更紀錄裡留 30 天。」 |
| 05-sparse-change-list.png | sparse | 兩個動作之後打開變更紀錄。 |
| 06-heavy.png | heavy | 184 句，沒有水平溢出（scrollWidth 等於 clientWidth）。 |

這裡沒有涵蓋：在瀏覽器裡按更正（由測試涵蓋）、Owner 自己的資料、真模型寫的敘述。

觀察：變更紀錄把「確認」顯示成「新增」（見 05）。不在本票範圍，已記在 LOG。
