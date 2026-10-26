# TRIGGERED-DISCOVERY-001 執行者報告

分支：`triggered-discovery-001`（自 `essence-synthesis-001` 的 `af0c0cc` 開出）。這張票單獨一個 commit，不推送。

## 做了什麼

PERSONAL 的問題如果明顯落在一個領域，而另一個領域的來源跟它共享概念鍵或別名，回答下面最多出現兩條「也許有關」。沒有共享就不會出現。這一步不呼叫模型，也不寫入。

- `sai/runtime/discovery.py`：強命中是命中數嚴格多於其他領域。跨領域來源依共享鍵數與分數取前兩條。
- 對話回應的 `discovery` 欄位，存進訊息，重放也帶著。
- 回答用過的那一列下面，有「也許有關」。
- 測試：兩個領域共享概念 → 一條；沒有共享 → 沒有；平手不算強命中；最多兩條；router 呼叫次數是 0。

`CURRENT_STATE` 的 `triggered-discovery` 從 planned 改成 partial，note 改成這張票做了什麼。沒有新增 system 鍵。

## 沒做什麼

- 沒有隨機推薦。
- 沒有呼叫模型。
- 沒有寫成關係候選。票上說可以等 Owner 確認再寫，這張票先不寫。
- 沒有改 SPEC、ROADMAP，也沒碰受保護路徑。
- 沒有停、也沒有重開 8787。

## 要人決定什麼

要不要把這兩條寫成關係候選、等 Owner 確認。這張票沒有寫。

`triggered-discovery` 現在是 partial。若要標成 verified，要人定。

## 四項檢查

- `python scripts/validate_docs.py`：PASS。
- `pytest -q`：3207 passed，1 skipped，1259.57s。
- `npx vitest run --dir src`（ui）：35 files，197 passed。
- `npx vite build`（ui）：成功，1.05s。既有的 500 kB chunk 警告還在。
