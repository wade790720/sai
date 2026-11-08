# SAI-318 報告

目標：變更紀錄分得出 Sai 提出了什麼、Owner 決定了什麼，週回顧的變更清單可以依事件類型過濾。

## 改了什麼

- 新增 `concept_accepted`、`concept_rejected`、`domain_accepted`、`domain_rejected`。每個決定只寫一次：概念在 `KnowledgeCandidateStore.set_status`，領域在 `DomainCandidateStore.confirm` 與 `reject`。`subject_id` 和提出時相同。
- 週回顧可以用「全部、提出、採納、拒絕」過濾計數。
- 今天的信與區域頁的計數不變，它們數的是提出。

## 證據

- `cand_fa61a3d6afcf`（睡眠節律）有 `concept_created` 與 `concept_accepted` 兩筆。
- 對 `dom_d2ea63d8dcd1` 第二次確認，沒有多一筆紀錄。
- 截圖 01、02 在同資料夾。

## 檢查

- 完整 pytest：4729 通過。1 個計時測試在機器忙碌時失敗，重跑通過。
- UI：vitest 451 通過；`tsc -b`、`vite build`、`validate_docs` 結束碼都是 0。

## 沒做的事

- Self 文件的變更清單把確認顯示成「新增」（`self_document.py:308` 與 `saiSelf.json`）。它不讀變更紀錄，要另外處理。
- 週回顧沒有逐筆變更的清單，過濾的是計數。
