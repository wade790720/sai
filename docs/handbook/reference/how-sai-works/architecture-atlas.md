# Sai 全貌 / Architecture Atlas

從全域邊界到九個系統、局部架構、端到端旅程與證據，逐層理解 Sai 如何運作，以及為什麼這樣設計。這頁承接桌面圖版 V3，圖版編號不代表 Sai 的產品版本。

各頁使用與全貌相同的內容寬度，完整呈現現有支點與未來設計。相關能力、進度與狀態引用同一份正式資料；main 的程式、工程驗證與 Owner 產品驗收分開閱讀，沒有明確驗收記錄就不推定通過。

```sai-atlas
architecture-atlas
```

## 閱讀方式

- **全貌 L0／L1**：信任、Workspace／Runtime 邊界與九個系統。四模型是認知責任，九系統是導航；它們不強制對應四份資料庫或九個服務。
- **局部架構 L2**：點進系統，查看 WHAT／HOW／WHY、不變量、守護依據與能力映射。
- **運作旅程 L3**：檔案庫匯入、個人理解、對話、Research、Self Review 的端到端流程與治理條件。
- **證據 L4**：以穩定 Atlas node id 對應 Roadmap capability id，再連到 Docs、程式、測試與 ADR。關聯可以多對多。

## V3 閱讀與證據

保留圖版的四層理解、Library 七環節、九系統三層敘事與 27 條不變量、版本路線及設計取捨。主幹先說明責任與取捨；能力進度、工程驗證和產品驗收放在可展開的證據區，不以能力計數代替設計方向。

LIB-IDEAL-001～010 保留工單目標；缺少 canonical Roadmap 的正式連結映射時，明示未另列，不推定 Notion 即時狀態或沿用舊排期。

## 狀態與限制

ROADMAP 的進度、CURRENT_STATE 的工程記錄及明確的驗收欄位各自保留。`shipped` 不自動表示 Owner 產品驗收；`fable_verified` 表示代驗記錄，不能推定本人親驗。PR-only 需要明確 PR 證據，不能由測試通過推定已進 main。

ADR-084／085 已是 accepted 設計，相關能力仍依 Roadmap 顯示未完成程度；不因此宣稱假說共用契約或授權原語已實作。回饋訊號更新哪一種判斷保留開放。V3 的衍生物升格規則在此作為設計依據，不新增正式 SPEC 契約。

舊 canonical Scene 的內容與 Legacy 路徑不改標 current。工單只沿用 canonical Roadmap 的連結與資料，不複製桌面 V3 的歷史 Notion 狀態，也不改 Notion。

## 繼續閱讀

[運作總覽](../../how-sai-works.md) · [Personal Context](personal-context.md) · [Library](sources-library.md) · [Memory](memory-learning.md) · [版本路線](../../../legacy/handbook/01-vision/roadmap.md) · [Legacy 路徑](../architecture/legacy.md)
