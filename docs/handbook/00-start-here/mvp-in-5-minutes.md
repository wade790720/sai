# MVP 五分鐘導覽

**狀態標籤：** 依 `CURRENT_STATE`（2026-09-14 附近）— MVP 認知迴圈已標為 **VERIFIED**（含真實 Qwen 端到端）。細節以 `/docs/state` 為準。

## MVP 想證明什麼？

用一句流程記：

**Know me → Use my knowledge → Help me → Remember → Learn → Improve → Review itself → Propose adjustment → Wait for approval**

白話：

| 步驟 | 意思 | 大約對應 |
|------|------|----------|
| Know me | 認識你明確說過的偏好與約束 | Personal Context（DECLARED） |
| Use my knowledge | 使用你放進 Workspace 的知識 | Workspace Knowledge（需明確啟用） |
| Help me | 回答 / 協助當前問題 | SaiCore + ModelRouter |
| Remember | 記得這次執行發生了什麼 | Runtime History |
| Learn | 在歷史可信時，把結果變成經驗 | Outcome → CASE（信任閘門） |
| Improve | 重複證據可形成模式候選 | PATTERN CANDIDATE |
| Review | 用可觀察證據自我檢視 | Self Review |
| Propose | 提出未來調整建議 | Adjustment Proposal |
| Wait | **等人批准**；不自動改系統 | 無自動 Executor（**NOT_IMPLEMENTED**） |

## 概念圖（MVP）

```mermaid
flowchart TD
  U[使用者] --> PC[Personal Context]
  U --> KN[Workspace Knowledge]
  U --> ASK[提問]
  ASK --> CORE[Sai Core]
  PC --> CORE
  KN --> CORE
  LE[Learned Experience] --> CORE
  CORE --> MR[ModelRouter]
  MR --> PROV[Qwen / 其他 Provider]
  PROV --> RESP[回應]
  RESP --> OUT[Outcome]
  OUT --> GATE{歷史完整？}
  GATE -->|COMPLETE| CASE[CASE]
  GATE -->|INCOMPLETE / UNKNOWN| SKIP[跳過學習]
  CASE --> PAT[PATTERN 候選]
  CASE --> REV[Self Review]
  PAT --> REV
  REV --> PROP[Adjustment Proposal]
  PROP --> HUM[人類批准]
  HUM -.->|未來| EXE[Executor 未實作]
```

**問題這張圖回答：** MVP 的「幫助我」和「變聰明」中間，差了哪些安全閘門？

## 現在有、現在沒有

**大致已有（VERIFIED / IMPLEMENTED，見 CURRENT_STATE）：**

- 本地 runtime HTTP、ModelRouter、多 Provider（含 Qwen）
- Personal Context、Knowledge 檢索、Outcome / MemoryRecord
- Runtime History + **history_integrity**
- Self Review → Proposal（提案）

**明確還沒有 / 勿誤會：**

- 自動把 APPROVED 提案套用到程式或設定（**self-adjustment executor = NOT_IMPLEMENTED**）
- 完整 Self Model / Goal Model runtime
- Knowledge Pack 市集、多 Workspace 雲端帳號
- 把「生態系隱喻」做成必備 3D 生態缸 UI

## 一個故事串起來

1. 你宣告偏好：不喜歡一次大改 UI。  
2. 你 ingest 文件 → **STAGING** → 明確 **promote** 到 Workspace Knowledge。  
3. 你提問；Sai 組裝情境 + 知識 +（若有）學習經驗 → 呼叫 Qwen。  
4. 你標記結果為 REJECTED / SUCCESS…  
5. 若該次 run 歷史 **COMPLETE**，可產生 CASE；重複後可能出現 PATTERN CANDIDATE。  
6. Self Review 可能產出 Adjustment Proposal。  
7. 你批准或拒絕——**系統不會自己改碼。**

## 下一步

- [端到端細節](../04-mvp/e2e-flow.md)
- [信任閘門](../03-architecture/trust-integrity.md)
- [現況摘要](../04-mvp/current-status.md)
