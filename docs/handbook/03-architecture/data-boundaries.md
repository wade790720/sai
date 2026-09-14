# 資料邊界（極重要）

## 一張表分清楚

| 名稱 | 回答的問題 | 不是什麼 |
|------|------------|----------|
| **SaiIdentity** | Sai 是誰 | 不是你的個人檔案 |
| **ConversationSession** | 這幾輪聊了什麼（短期） | 不是長期記憶 |
| **Personal Context** | 你的世界裡什麼重要 | 不是原始文件庫 |
| **Workspace Knowledge** | 你給並啟用的資訊 | 不是執行 log |
| **Runtime History** | 執行時發生了什麼事件 | 不是「學到的教訓」本身 |
| **Outcome** | 結果如何 | 不是提示詞全文檔 |
| **MemoryRecord** | 選擇保留的經驗 | 不是所有歷史的複本 |
| **Self Review** | 自我檢視結論 | 不是自動改碼 |
| **Adjustment Proposal** | 建議未來怎麼改 | **不是執行** |

```mermaid
flowchart TB
  ID[SaiIdentity] --- Sess[ConversationSession]
  PC[Personal Context]
  KN[Workspace Knowledge]
  RH[Runtime History]
  OC[Outcome]
  MR[MemoryRecord]
  SR[Self Review]
  AP[Adjustment Proposal]
  RH --> OC
  OC --> MR
  RH --> SR
  OC --> SR
  SR --> AP
```

**問題這張圖回答：** 為什麼「有跑過」不等於「已經學會」？

## Writer / Reader（概念）

- Personal Context：人（或明確 API）寫；Assembler 讀  
- Knowledge：ingest / promote 寫；檢索讀  
- Runtime History：runtime 寫；status / learning 閘門讀  
- Outcome：人確認或 API 寫；learning 讀  
- Proposal：self_review 寫 PROPOSED；人批准；**無 executor 讀了就改系統**
