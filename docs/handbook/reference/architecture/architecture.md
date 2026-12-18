最後對照程式碼：2026-10-26，基線 c38d4f8

# 架構圖：現在、為什麼、最終

這一頁有三張圖，第一張是現在一個問題怎麼走過 Sai，第二張是資料與治理的邊界，第三張是預計的最終架構。每張圖下面寫三件事：為什麼這樣設計、哪些 ADR 決定的、跟上一版差在哪。

Roadmap 地圖（開發版文件入口（`/next?view=docs`）的「Roadmap」）回答「做到哪、為了什麼」，這一頁回答「怎麼接、為什麼這樣接」，兩邊的「為什麼」必須一致。

## 圖一：現在的請求路徑（SPEC 0.17）

```mermaid
flowchart TB
  UI[V4 首頁 /next<br/>球、對話框、面板] -->|HTTP 127.0.0.1:8787| S[runtime/server.py]
  S --> C[SaiCore.chat<br/>runtime/core.py]
  C --> Q{question_type<br/>WORLD 或 PERSONAL}
  Q -->|WORLD| CA0[ContextAssembler<br/>不帶任何個人資料]
  Q -->|PERSONAL| CA[ContextAssembler · runtime/context.py<br/>Personal Context · 知識檢索 · 候選回想 · 記憶 · 技能]
  CA0 --> R
  CA --> R[ModelRouter · models/routing.py<br/>隱私白名單 → 供應商 → 模型鏈]
  R --> P[(供應商<br/>Anthropic · Qwen · 本機 …)]
  P --> A[回答 + 引用目錄<br/>runtime/citations.py]
  A --> L[Librarian · runtime/librarian.py<br/>答完才判斷「哪些資料有關」]
  L --> UI
  C -. 旁路，不改結果 .-> X[Reflex 影子 · runtime/reflex.py<br/>Jev 的決定 vs 規則的決定，只記錄比對]
  A --> G[回合後認知<br/>growth_service · world_router · outcome<br/>候選 → 你確認 → 知識 / 區域 / 記憶]
  G --> WS[(Workspace 資料<br/>data/ · JSONL append-only)]
  WS --> CA
```

**為什麼這樣設計**

- **先分 WORLD / PERSONAL**（ADR-076）。回答不該為了湊你的資料而扭曲，所以 WORLD 問題不帶任何個人資料進 prompt，這一刀同時解決品質與隱私。
- **只有 ContextAssembler 組 prompt**（RUNTIME-002）。個人資料是資料，不是程式碼，它由 Workspace 讀進來，永遠不寫死在 system prompt 或 adapter 裡。
- **ModelRouter 一層硬約束隱私**。`local_only` 的內容不會漏到雲端。模型鏈（ADR-077）放在供應商之下：額度用完換下一個模型，不換供應商，因為金鑰與隱私等級跟著供應商走。
- **Librarian 在回答之後**（ADR-076）。這是一次有界判斷，沒有工具迴圈、沒有改寫。它只能選引用目錄裡已有的 id，所以它說「有關」的東西一定看得到出處。
- **Reflex 是旁路**（ADR-073、ADR-074）。這是新的一層，先讓 Jev 在旁邊做同一個決定，量它跟規則差多少，再決定要不要讓它當正式決策。它關閉時 Sai 的行為完全不變。資料邊界：預設關閉，開了只送回合文字，本機只留雜湊、決定與時間。
- **回合後認知在回答之後**。你先拿到答案，成長才跑，失敗被隔離在 growth_service 裡。長出來的東西先是候選，你確認了才算知識（Proposal ≠ Execution）。

**跟上一版差在哪**

Reflex 層、WORLD / PERSONAL 分流、Librarian、模型鏈都是 2026 年 10 月新增。v0.1 的 Universe Router 與 Decision Orchestrator 已不在路徑上（見「Legacy 路徑」）。

## 圖二：資料與治理邊界

```mermaid
flowchart LR
  subgraph K[Kernel：可給下一個使用者的程式]
    SPEC[SPEC / schemas]
    RT[runtime 程式]
    AD[provider adapters]
  end
  subgraph W[Workspace：你的資料，本機 data/]
    PC[Personal Context]
    KN[Knowledge<br/>概念 · 區域 · 引用]
    CAND[候選<br/>知識 / 區域 / 記憶，未確認]
    MEM[Memory<br/>CASE · PATTERN · PROCEDURE]
    OUT[Outcome 與 Runtime History]
    DEC[治理旗標與紀錄<br/>B1 / B2 · Reflex 開關 · 決策]
  end
  K -->|讀| W
  CAND -->|你確認| KN
  CAND -->|你確認| MEM
  OUT -->|learning：刻意，不自動| MEM
  W -. 永不 .-> K
```

**為什麼這樣設計**

- **個人資料不得變成 Kernel 邏輯**（SPEC `kernel_workspace_boundary`），這條線決定了什麼能重用給下一個使用者。
- **候選與確認分開**。每一句知識都要能回答「誰說的」，你沒確認的，Sai 只能當候選回想，不能當事實。錯了，你改候選，不改程式。
- **Outcome、Memory、History 三者分開**（MVP-004）。發生了什麼、Sai 選擇留下什麼、你怎麼評價，是三件事，learning 把可信的（Outcome, run）刻意變成 CASE，不自動。
- **現在用 append-only JSONL 是對的**，因為單人、本機、可 diff、可快照。2026-10-24 清掉那批簡體匯入，靠的就是先快照、再只刪一組。
- **它的極限**是多 Workspace 與查詢，所以有 ADR-059（SQLite）與 ADR-062（Workspace 隔離）。

## 圖三：預計的最終架構（以終為始）

```mermaid
flowchart TB
  subgraph Shell[一個應用程式：Tauri 殼]
    UI2[V4 介面]
    SC[Python runtime 作為 sidecar<br/>同一個 SaiCore，不重寫]
  end
  UI2 <--> SC
  SC --> WS1[(Workspace A<br/>一個 SQLite 檔 · ADR-059 Hybrid C)]
  SC --> WS2[(Workspace B)]
  SC --> R2[ModelRouter + 模型鏈<br/>+ Reflex 正式層：有界決策，可回退規則]
  SC --> T[工具迴圈<br/>新的權限層：每個工具一條權限、一條收據]
  subgraph SaaS[SaaS（之後）：同一個 Kernel]
    ID[身分與租戶]
    SYNC[Workspace 同步 / 備份]
  end
  WS1 -. 搬家 = 複製一個檔 .-> SYNC
  ID --> SC
```

**為什麼是這個終點**

- **一個應用程式**。Owner 用的 Windows Tauri 殼啟動或接上本機 Python runtime，打包 Python sidecar、讓第二個人安裝仍是後續工作。RUST-TRUSTED-KERNEL-SPIKE-001 的結論是不遷 Rust：現在的痛點在測試與審查量，不在語言。
- **一個 Workspace 一個 SQLite 檔**（ADR-059、ADR-062）。隔離、查詢、備份、搬家都變成檔案操作。這是安裝版與 SaaS 共用的資料路徑，所以要在單機就切好。
- **Reflex 從旁路變正式層的條件。**影子比對達到門檻，而且隨時能回退到規則，不達標就一直是旁路。
- **工具迴圈前有權限、後有收據**。Sai 真的動手之前，權限層先問，做完留一條收據。這是「錯了能改」延伸到行動上。舊的 PermissionLayer 沒有接上任何工具，SAI-459 刪掉了它。
- **SaaS 不換 Kernel**，只加身分、租戶、同步。SaaS 假設清單（`e2e/SAAS_ASSUMPTIONS_INVENTORY`）列的就是現在哪些地方假設了「只有一個人、只在本機」。

**不在最終圖裡的東西。**Rust 核心、Universe 系統、Companion 角色美術。球就是角色。

## 這一頁怎麼維護

架構改了，先改這頁的圖，再改 Roadmap 節點的 `why`。來源是 `docs/source/SPEC.yaml` 與 `docs/source/DECISIONS.json`，這頁只解釋，不另立事實。
