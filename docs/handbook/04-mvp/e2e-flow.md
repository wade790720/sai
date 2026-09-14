# MVP 端到端流程

## 故事版

1. **Know me** — 寫入 DECLARED Personal Context。  
2. **Knowledge** — ingest → STAGING → promote。  
3. **Help me** — `POST /v1/chat`（或 UI 指令列）→ SaiCore → ModelRouter → Provider。  
4. **Remember** — RuntimeEvents 落盤；integrity finalize。  
5. **Outcome** — 記錄成功 / 拒絕 / 修正…  
6. **Learn** — 僅 COMPLETE 歷史 → CASE；重複 → PATTERN CANDIDATE。  
7. **Review / Propose** — Self Review → Adjustment Proposal。  
8. **Approve** — 人批准或拒絕；**無自動套用**。

```mermaid
flowchart TD
  A[Know me] --> B[Use Knowledge]
  B --> C[Help me]
  C --> D[Runtime History]
  D --> E[Outcome]
  E --> F{COMPLETE?}
  F -->|是| G[CASE / PATTERN]
  F -->|否| H[Skip learning]
  G --> I[Self Review]
  I --> J[Proposal]
  J --> K[Human approval]
```

**問題這張圖回答：** E2E 驗收時，檢查清單應覆蓋哪些站點？

## 安全提醒

瀏覽器永遠不應持有 Provider 密鑰。本機 loopback runtime 才行。
