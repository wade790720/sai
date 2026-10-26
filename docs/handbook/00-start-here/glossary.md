最後對照程式碼：2026-10-25，基線 8807db6

# 詞彙表（Glossary）

技術識別子保持英文。權威定義在 `docs/source/SPEC.yaml` 與 `DECISIONS.json`。

| 詞 | 白話 |
|----|------|
| **Sai Core** | 處理一輪對話的中樞：分類問題、組裝情境、呼叫模型、發出事件 |
| **PERSONAL / WORLD** | 每輪問題的兩種類型；WORLD 問題不帶你的資料（ADR-076） |
| **Librarian** | 回答後判斷哪些筆記「跟你有關」的一次模型判斷（ADR-076） |
| **Personal Context** | 關於你的條目，有分類、origin 與 lifecycle（ADR-027） |
| **DECLARED / INFERRED** | 你說過的 / Sai 推測的 |
| **CANDIDATE / CONFIRMED** | 等你確認 / 你確認過；只有你能確認 |
| **自我文件** | 「Sai 怎麼看我」，從 Personal Context 即時組出，不存檔（ADR-075） |
| **supersede** | 寫一條新條目取代舊條目；舊條目退休，不改寫 |
| **Workspace Knowledge** | 你明確啟用的資料 |
| **STAGING** | 匯入後、啟用前的暫存區；不會長出任何東西 |
| **Candidate** | Sai 提議的新知識；只有你能確認或拒絕 |
| **Excerpt（劃線）** | 你標記的段落；不是 Evidence（ADR-064） |
| **Runtime History** | 一輪實際發生的事件紀錄 |
| **history_integrity** | 紀錄能不能當證據：COMPLETE / INCOMPLETE / UNKNOWN（ADR-030） |
| **Outcome** | 一輪之後的結果 |
| **MemoryRecord** | Sai 留下的經驗：CASE / PATTERN / PROCEDURE（ADR-031） |
| **CASE** | 一個可信 run 的一次經驗 |
| **PATTERN** | 至少兩個獨立 run 重複出現的模式；先是 CANDIDATE |
| **PROCEDURE** | 可重複的做法；只能明確建立 |
| **Self Review** | 用可信證據做的自我檢視 |
| **Adjustment Proposal** | 調整提案；不是執行（ADR-032） |
| **ModelRouter** | 依能力與隱私選供應商（Provider）與模型 |
| **模型鏈 model_chain** | 同一供應商內依序嘗試的模型（ADR-077） |
| **SaiIdentity** | Sai 自己是誰；不是你的檔案 |
| **ConversationSession** | 這幾輪的短期上下文；不是長期記憶（ADR-033） |
| **Kernel** | 可重用的契約與程式；不含個人資料（ADR-021） |
| **Workspace** | 一個人的資料邊界；由伺服器決定（ADR-062） |
| **知識宇宙** | 知識視圖的領域層（Knowledge → Domain）；舊的 3D 知識宇宙已退役（ADR-080） |
| **Knowledge Universe（SPEC 用法）** | 型別化的知識物件集合與它的資料模型（K-001 到 K-002.3）；不是產品語彙的知識宇宙 |
| **Personal Universe** | 這個 Workspace 的知識宇宙；一開始是空的（ADR-058） |
| **Domain（領域）** | 從重複出現的訊號長出的知識領域；名字由你確認（ADR-036） |
| **Concept（概念）** | 知識的導航單位；底下掛主張、證據與來源 |
| **Knowledge Pack** | 可安裝的知識包；runtime 還沒實作 |
| **LEGACY** | 舊模組或舊路由 |
