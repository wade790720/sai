最後對照程式碼：2026-10-25，基線 8807db6

# Knowledge（知識）

## 白話

Knowledge 是你交給 Sai、已經啟用的資料。你放進來的資料到達時就啟用，你可以再停用。它不是聊天紀錄，也不是 Runtime History。

## 從匯入到使用

```mermaid
flowchart LR
  In[匯入] --> ST[STAGING]
  ST --> Val[驗證]
  Val --> Act[activate / promote：放進來就啟用]
  Act --> WS[Workspace Knowledge]
  WS --> Ret[請求時檢索]
```

1. 匯入的資料先進 STAGING，STAGING 不會長出任何東西。
2. 啟用後，資料才變成 Workspace Knowledge（ADR-028）。檔案庫匯入、Drive 匯入與分類為個人的檔案都在到達時啟用（ADR-134、ADR-138）。文字有亂碼的也啟用，來源頁會說明。
3. 每輪對話都用詞彙比對檢索（SPEC `workspace_knowledge_retrieval`）。你同意「用語意找資料」後，再加上語意檢索，兩邊找到的段落一起重排（SPEC `hybrid_retrieval`）。檢索服務沒有回應時，那一輪只用詞彙比對。

## 成長治理（SPEC `knowledge_growth`）

- 模型只提議，不寫入，只有 CognitivePlane 能寫。
- 新物件都是 Candidate，只有你能確認或拒絕。候選不排隊等你：今天頁沒有待確認清單，出現的地方有「不對」「對」，週回顧有「Sai 這週學到的」（ADR-134）。
- 開著「讓 Sai 自動整理新資料」時，新來源在那份常設同意下整理成筆記與成長，只送給它指定的服務，不再逐份問你。選「只處理之後加入的來源」時，按下同意那一刻還在匯入的檔案也不會自動整理。想整理時，打開來源按「整理成筆記」。
- 一般對話預設不長出 Knowledge，`growth.conversation` 預設是 false（ADR-064）。
- `growth.conversation` 關閉時，成長只來自已啟用的資料。
- Candidate 在提示裡有自己的區塊，不混進 Workspace Knowledge。

圖：成長只走一條路。模型提議，CognitivePlane 寫入，你確認。

```mermaid
flowchart LR
  SRC[已啟用的資料] --> GE[growth_engine 提議]
  CONV[一般對話] -.->|growth.conversation 預設 false| GE
  GE --> CP[CognitivePlane：唯一寫入者]
  CP --> CAND[Candidate<br/>概念 / 區域 / 連結]
  CAND -->|你確認| KO[Workspace Knowledge 物件]
  CAND -->|你拒絕| X[捨棄]
  CAND -.->|提示裡自己一區，不混進 Knowledge| PR[提示]
  KO -->|請求時檢索| PR
```

## 跨語言查詢改寫（ADR-071）

中文問題可能找不到英文資料。這時 Sai 可以改寫查詢一次：

- 只在第一次檢索是空的時候才改寫。
- 問題的文字系統要和資料標題不同，例如中文對英文。
- 模型只看到問題本身，最多回 8 個詞。
- 改寫的詞不存檔，不進提示，也不是證據。
- 第二次找到的資料只能用來發現，不能當成長材料。
- 只允許本機模型時，不做改寫。

## 先答再關聯（ADR-076）

- 沒有問題分類。每輪對話都走同一條路，檔案庫和個人脈絡都會找，和問題有關的才放進提示（ADR-110）。
- 旗標 `runtime.answer_then_relate` 預設開，只控制回答後的這次關聯，不影響提示帶什麼。
- 回答後，Librarian 從最多 8 筆目錄裡挑出最多 4 筆，放在「詳細」裡的「跟你有關」，只列回答沒引用的來源。

## 技術細節

- 檢索：`sai/runtime/knowledge_retriever.py`，不呼叫模型。
- 改寫：`sai/runtime/query_rewrite.py`，由 `ContextAssembler` 呼叫。
- 成長：`sai/runtime/growth_service.py`、`sai/cognition/growth_engine.py`。
- 範圍：`KnowledgeBundle.scope` 是 workspace、knowledge_pack 或 staging（ADR-022）。
