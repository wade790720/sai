# SAI-308 畫面證據（主題頁：摘要版本與主張）

環境：isolated runtime，埠 8791，`SAI_ROOT` 在 worktree 的 `.scratch-fx/<情境>`，資料由 `scripts/ui_fixtures.py` 產生。UI：vite 埠 5191，用自己的 cacheDir。沒有呼叫任何模型，也沒有按過送出鈕。

| 檔案 | 情境 | 內容 |
|---|---|---|
| empty-library.jpg | empty | 沒有任何主題，所以沒有主題頁。圖書館說明下一步。 |
| sparse-topic-without-claims.jpg | sparse，主題2 | 沒有版本、沒有主張：每一塊都是真的空狀態，附下一步。 |
| sparse-confirm-before.jpg | sparse，主題1 | 主張甲是候選：虛線標記，按鈕確認、更正、拒絕、收起。 |
| sparse-confirm-after.jpg | sparse，主題1 | 按確認之後：主張甲顯示「你已確認 · 第 2 版」。計數不變：引文對得上 1、支持 0。 |
| sparse-correct-before.jpg | sparse，主題1 | 主張乙打開更正框。 |
| sparse-correct-after.jpg | sparse，主題1 | 按「存成新版」之後：主張乙顯示「第 3 版」與新寫法。 |
| heavy-topic-claims.jpg | heavy，主題1 | 60 筆主張。看得到一筆有 ENTAILED 的已確認主張、一筆有新反例的已確認主張（紅色標記與新反例那一行），以及一筆 400 字的主張正常換行。 |

紅色標記只出現在 review 是 disputed 的已確認主張上。打開頁面沒有發出任何模型請求。

沒有涵蓋：empty 情境沒有主題，所以沒有主題頁截圖（主題頁的空狀態看 sparse 的主題2），被拒絕但帶舊爭議標記的主張也沒有截圖，由 vitest 涵蓋。
