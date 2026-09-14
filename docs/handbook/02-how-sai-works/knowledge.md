# Knowledge（知識）

## 白話

Knowledge 是你交給 Sai、希望它在思考時能用的**結構化資訊**。

它不是聊天紀錄，也不是 Runtime History。

## 漸進認識物件（不要一次吞完）

常見類型（Knowledge Data Model）：

- **Source** — 原始來源（檔案、網頁、筆記…）  
- **Evidence** — 可指向來源的證據片段  
- **Claim** — 主張  
- **Concept / Principle** — 概念與原則  
- 另有 Case、Context、Belief、Pattern、Hypothesis、Relation 等更豐富關係  

入門先記這條鏈：

```mermaid
flowchart TD
  S[Source] --> E[Evidence]
  E --> C[Claim]
  C --> Concept[Concept / Principle]
```

**問題這張圖回答：** 知識從「原料」到「可推理單元」大概怎麼變厚？

實際圖會更密；細節見 K-001 與 Knowledge Lens。

## STAGING → 啟用

```mermaid
flowchart LR
  In[匯入] --> ST[STAGING]
  ST --> Val[驗證]
  Val --> Act[明確 activate / promote]
  Act --> WS[Workspace Knowledge]
  WS --> Ret[請求時檢索]
```

**STAGING 不是自動可信的正式知識。** 必須明確提升後，才應被當成 Workspace Knowledge 使用。

狀態：K-003A staging **VERIFIED**；語意抽取 K-003B 多為 **PLANNED**；MVP 檢索路徑見 CURRENT_STATE。

## 技術細節

- 套件：`sai/knowledge/`
- 檢索：Workspace Knowledge store + 詞彙重疊（非 embeddings 主路徑）
- 範圍：`KnowledgeBundle.scope`（workspace / knowledge_pack / staging）
