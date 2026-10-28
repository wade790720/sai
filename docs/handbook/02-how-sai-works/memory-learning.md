# 記憶：理解一個人，也保留修正的空間

記得一句話，不等於理解一個人。嚴謹的個人理解應能說明依據、限定情境、預測可觀察的選擇，也能在出現反例時承認不確定並更新。

## 從互動到可修正的理解

```sai-flow
memory
```

這是個人理解的概念模型，不是已實作的 Personal Understanding Engine。底部更新回路表示新證據會改變假說；確認不是永久定論，沉默也不是確認。

## 觀察、假說、確認要分開

| 層次 | 保存什麼 | 不可跨越的邊界 |
| --- | --- | --- |
| 長期互動觀察 | 來源、日期、情境、原話、行動與結果 | AI 對過去的回憶不是原始證據；同一事件被重述不能重複計數 |
| 個人假說 | 有情境限制的 if–then 規律、支持證據、反例、替代解釋 | 不能從工作行為推成全人格，也不能編造心理成因 |
| 明確確認 | 本人確認了哪一句、何時、適用情境 | 模型信心、重複引用、沒有反對都不等於本人確認 |
| 不確定性 | 證據缺口、衝突、時間效力、待驗證預測 | 解釋力、預測力與因果支持分開，不壓成一個「很懂你」分數 |
| 動態更新 | 新證據、修正理由、被取代的版本與歷史 | 不悄悄覆寫過去，不把舊標籤當永久身分 |

只有在答案影響實際建議時，才適時提出能區分假說的問題。觀察未來選擇是否符合預測，並檢查反例是情境不同、價值排序改變，還是原假說錯誤。使用者應能查看、更正、拒絕或刪除可管理的推測；不以這個模型進行未經同意的敏感推論或操控。

## 原 session 的方法，如何落地成閱讀模型

已成功回收「AI理解個人理論」原始 session。它提出個體特異性研究、CAPS 情境—反應、價值取捨、敘事認同、個人建構與貝氏偏好更新，作為研究方向。本頁提煉其工程要求，不將聊天中未重新查核的研究數字當成科學結論，也不將其中對使用者的個人分析寫成 Sai 的通用邏輯。

例如，假想使用者在實驗階段選擇快速推出，在代表專業聲譽的作品上選擇打磨。可提出「品質門檻隨階段與風險改變」的假說，而非直接貼上完美主義標籤。支持證據需連回各次事件；反例可能是高風險時仍選速度。預先記錄下次預測與適用條件，取得明確確認後仍允許修正。這是示意，不是 Owner 的人物檔案。

## Sai 現有記憶如何形成

Runtime History 保存事件；Outcome 保存結果或回饋；MemoryRecord 保存經驗。三者不是同一份資料。現有 learning.py 的規則是：

1. run 的持久歷史可信且 COMPLETE，加上 Outcome，可形成 CASE，狀態永遠為 OBSERVED。
2. 同 Workspace、同結果類型與能力，至少兩個獨立 run 的相似 CASE，才形成 PATTERN CANDIDATE。同一 run 的兩筆 CASE 只算一次。
3. PROCEDURE 需明確建立，仍是 CANDIDATE。只有本人能將 PATTERN／PROCEDURE 確認或拒絕；不會自動 CONFIRMED。
4. 每日回顧的 REFLECTION 沒有 run，不自動進入這條學習路徑。本人明確要求建立 review CASE 時，以日期判定獨立性。

既有 Personal Context 的 origin 區分 DECLARED 與 INFERRED；MemoryRecord 的 OBSERVED 是生命週期狀態，經驗不自動變成宣告事實。Self document 是讀取時的投影，敘事句需引用已確認的項目。更正採 supersede：寫入新版本並保留舊內容的變更脈絡。

## 現有能力與研究方向的界線

現有規則可追溯 CASE、候選模式與人工確認；它不是完整的心理假說資料庫或預測校準系統。本次不新增敏感推論、人格評分、自動記憶升級或模型訓練。理想驗收應看未來情境的預測、個人辨識度、來源可追溯、情境解釋與承認錯誤的能力；感覺被理解本身不足以證明正確。

## 每日想起與使用

每日想起最多提供一段至少 14 天未被想起的有效劃線，先看今日計畫、再看未歸檔與最舊項目；不呼叫模型。USED、NOT_USED、NOT_NEEDED 第一個回答算數，NOT_NEEDED 刪除該劃線。PERSONAL 問題的 Learned Experience 最多帶 3 CASE、2 PATTERN、1 PROCEDURE，拒絕項目不帶入，候選不當作事實。

## 對照依據

2026-10-28，main ac358d6：SPEC self_document、daily_sync 與記憶契約；sai/runtime/learning.py、memory.py、daily.py、personal_context.py。完整狀態見 CURRENT_STATE。舊 sai/core/ 的 MemoryManager／LearningEngine 不在 runtime 路徑。參閱 [Personal Context](./personal-context.md)、[信任與完整性](../03-architecture/trust-integrity.md)。
