# v2 夜間執行報告（2026-11-08）

Owner 的目標：睡醒時，Notion 上 v2 的 Todo 工單都做完、各自一個 PR、CI 全綠、通過獨立審查後 squash 合併進 main，既有產物不變，卡住的地方要有決策紀錄。

## 結論

- 合併了 16 個 PR（#95–#110），CI 全綠，每個都經過獨立審查（多數審查要求修正後再審一次）。
- 不需要 Owner 的工單都已合併。需要 Owner 的工單停在關卡，交付物已放上 Notion。
- 一次事故：一個 PR 分支被腳本誤推成 main 的 commit 約一分鐘，已還原，沒有在錯誤狀態下合併（見決策紀錄第 28 列）。

## 工單狀態

| 工單 | PR | main commit | Notion | 說明 |
|---|---|---|---|---|
| SAI-299 空狀態與「顯示 MOCK」 | #99 | 03a1bcd7 | Done | |
| SAI-302 變更紀錄 | #96 | a982f218 | Done | 「新概念／新領域」在提出候選時就記，等 Owner 決定 |
| SAI-303 版本與快照 | #95 | 5774b46d | Done | |
| SAI-300 三種資料情境 | #100、#110 | 4fd76dbd、456a2eaa | In Progress | 三種情境的截圖併入 SAI-315 |
| SAI-313 Instagram 匯入 | #97（+#107） | 0186d248 | Done（PARTIAL） | 沒有用真的匯出檔驗證 |
| SAI-314 第一段：分歧報告 | #98 | 668d7e9c | Blocked | 7 個上線條件等 Owner 批准 |
| SAI-304 主張與證據 | 無（只交設計） | | Todo | 設計在 Notion「設計（待 Owner 批准）」，6 個問題 |
| SAI-292 語意找資料同意區塊 | #102 | 3896c80a | In Progress | 引用檢查要真模型與 Owner 在畫面上同意 |
| SAI-307 來源比例與接著問 | #101 | 9e948534 | Done | 已用 qwen3.5-plus 實測 |
| SAI-305 今天的信 | #103 | 03f1bde6 | In Progress | 矛盾、背景工作計數與「回答變成候選」未做；已用 qwen-max 實測 |
| SAI-306 週回顧 | #105 | 9b3acf24 | Done | 摘要改成按鈕觸發，等 Owner 決定 |
| SAI-310 星圖連結與邊界 | #104 | 38837d76 | Done | 連結定義等 Owner 決定 |
| SAI-312 第一次使用 | #107 | 8210f160 | Done | |
| SAI-309 區域頁 | #108 | 22971f3f | Done（PARTIAL） | 自動化程度只存下來，還沒有行為 |
| SAI-52 星圖時間軸 | #109 | 9eda0796 | Done | |
| SAI-316 圖書館來源清單效能（新開） | #106 | b7fc88bc | Done | heavy 從約 28 秒降到 1.5–3 秒 |
| SAI-301 初始養分 | | | Todo | Owner 親自做 |
| SAI-308、SAI-200、SAI-311 | | | Todo | 等 SAI-304 批准 |
| SAI-314 第二段 | | | Todo | 等第一段批准 |
| SAI-182 v1.5 驗收 | | | Backlog | Owner 說之後再做 |
| SAI-315 v2 驗收 | | | Todo | 等以上全部 |

## 等 Owner 決定

1. SAI-304：批准設計，並回答 Notion 上的 6 個問題。批准後才能開始 SAI-308、SAI-200、SAI-311。
2. SAI-314：回答 7 個上線條件。只有 3 筆影子紀錄，量不出一致率。
3. SAI-310：連結要用「同一個概念放在兩個領域」（目前，與快照一致），還是改成「共用 key 或別名」（工單原文）？
4. SAI-306：週回顧摘要要不要在週結束時自動寫一次？目前是按按鈕才寫。
5. SAI-302：「新概念」「新領域」要在 Sai 提出候選時記，還是 Owner 確認時才記？
6. SAI-312：v8.4 沒有檢視個人脈絡候選的畫面，Instagram 候選要到舊版確認。要開工單嗎？

## 建議另開的工單

- `ui/e2e/dropdowns.spec.ts`、`m1-home.spec.ts` 從 #82 起對著舊版首頁，在 main 上也會失敗，CI 沒有跑 Playwright。
- heavy 第一次載入圖書館仍約 8 秒：回應邊界的 `scrub_secrets` 每個字串都查環境變數；第一次解析 1800 份暫存 YAML。
- Python 3.10.9 的 `html.parser` 在惡意 HTML 上是超線性時間（`extract_page` 本來就有）。
- ADR-110 的 consequences 還寫著「沒有同意畫面」。

## 怎麼驗證

- 每個 PR 的 CI：validate_docs + 完整 pytest、UI vitest + lint + build、candidate-trace，三項全綠才合併。
- 每個 PR 都有一位沒寫程式的審查者。FIX FIRST 之後由新的 worker 修正，同一位審查者再看一次。
- 本機 `pytest -m quick` 一直有 10–16 個已知的本機失敗（serve_ui、sec_http_host、attachment_composer_003d、test_isolation_002），在 CI 是綠的，不是今晚造成的。
- 舊 API 殘留掃描：`sai.firstRun.done`、`sai.v84.mock`、`nomock`、`markFirstRunDone`、`needsFirstRun` 在 main 上只剩歷史說明與一支故意設定舊鍵的測試。

## 決策紀錄

見同資料夾 `2026-11-08-v2-overnight-decisions.md`。
