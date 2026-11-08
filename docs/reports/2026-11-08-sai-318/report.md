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

## 修正輪

獨立審查發現被拒絕的名稱會進到模型提示。修正後，今天的信不收被拒絕概念的任何紀錄，只有拒絕的那一天不呼叫模型；週回顧把這些紀錄換成不含名稱的「退回了一項提案」。

## 刪除

無。

## 需要決定

1. 按「+ 新概念」也會寫 `concept_created`，所以週回顧的「提出」裡包含 Owner 自己建立的概念。要分開，需要另開工單。
2. Self 文件的變更清單把確認顯示成「新增」，要不要修。

## 測試指引

1. 用 sparse 情境打開週回顧。預期：變更清單上方有「全部、提出、採納、拒絕」。
2. 選「採納」。預期：只剩採納的計數。
3. 選一個沒有資料的事件。預期：顯示沒有資料的說明，不是空白。
4. 拒絕一個概念，隔天打開今天的信。預期：信裡沒有這個概念的名稱。
5. 不要做：不要用真的 `data/` 跑測試。
