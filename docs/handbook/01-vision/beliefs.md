# 信念與動機

**狀態標籤：** 產品願景 / 設計方向（由 SPEC、ADR、[Sai 是什麼？](../00-start-here/what-is-sai.md) 支撐；非實作清單）

## 1. 「我的世界」與「世界知識」不同

通用模型知道很多公開世界事實；但**什麼對你重要**，需要個人情境與你提供的知識。

## 2. 筆記不夠，要能參與決策

Knowledge 進 Workspace 後，應能在請求時被組進推理（檢索 + 提示區塊），而不是只躺在資料夾。

## 3. 記憶屬於 Sai

換 Qwen / GPT / Claude，不該等於失憶（ADR-004）。ConversationSession 是短期；MemoryRecord / Knowledge / Personal Context 才是持久面。

## 4. 模型獨立（Model Independence）

Sai ≠ Qwen。Provider 是引擎；Sai 是作業系統層（ADR-002）。

## 5. 從結果學習，但要誠實

Outcome 可以記；但若 Runtime History **不完整**，**不得自動當成學習證據**（FOUNDATION-CORR-002）。

## 6. 建設性反對

不同意時說明「因為 X；若 Y 成立我會修正」——不是取悅，也不是抬槓（SPEC）。

## 7. 缺證據 ≠ 確定

Evidence 與 Belief 分開（SPEC）。INFERRED 不可冒充 DECLARED。

## 8. 提案不是執行

Self-improvement：觀察 → 檢視 → 提案 → **人批准** →（未來）執行。目前執行層 **NOT_IMPLEMENTED**。

## 9. 個人資料 ≠ Kernel

Kernel 放可重用契約；個人偏好、私密記憶、Self Model 內容屬 Workspace（ADR-021）。

## 10. 證據優於傳說

失敗要記 LOG；成功要驗證。Designed ≠ Implemented。
