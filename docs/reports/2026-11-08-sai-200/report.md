# SAI-200 畫面證據（矛盾與相反證據）

環境：isolated runtime，worktree 自己的埠（5231／5232、8831／8832）與 vite cacheDir，資料由 `scripts/ui_fixtures.py`（VERSION 4）產生。

| 檔案 | 情境 | 內容 |
|---|---|---|
| sparse-contradiction.jpg | sparse，行銷01 › 主題1 | 「矛盾與相反證據」區塊列出 12 小時與 24 小時兩筆候選主張。每筆顯示兩邊的引文、來源版本與兩個決定按鈕。由本機檢查找到，沒有呼叫模型。 |
| sparse-after-owner-decides.jpg | sparse | 按「主張成立」之後，12 小時那筆離開區塊。主張清單顯示「你已確認 · 第 2 版」，反例 1 還在。 |
| heavy-cross-topic.jpg | heavy，心理學02 › 主題1 | 同一對矛盾出現在另一個領域的主題頁。 |

empty 情境沒有主題，所以沒有主題頁截圖。heavy 的行銷01 › 主題1 有 12 份資料、41 筆主張，畫面正常。打開「請模型找可能的矛盾…」只會呼叫預覽，不會送出。

## 基準測試

指令：`library_benchmark --spawn --answer-providers qwen --phases conflicts --contradiction-check`，在隔離的暫存根目錄。

結果：衝突分數仍是 0/13。本質萃取在 100 份文件只提出 16 筆主張，13 對標準答案沒有一對兩邊都成為主張，所以每個主題的模型檢查都沒有東西可問。另外 13 對裡有 10 對是英文對中文，本機的字詞重疊配不起來。

要提高這個分數需要 Owner 決定：讓本質萃取每個主題提出更多主張，或直接比對來源句子（r3 沒有定義）。
