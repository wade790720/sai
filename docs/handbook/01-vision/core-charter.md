# 核心憲章

> **這份文件屬於核心層。**
>
> 手冊的「從這裡開始」、「願景」、「如何運作」三部分是核心層：產品方向以這裡為準，只由 Owner 修改。
> 實作細節以 `docs/source/` 的規格為準；兩者衝突時停下來，交給 Owner 決定。
> 這裡保存的是**為什麼要做 Sai**、**Sai 是什麼**、**什麼不該被做**。
>
> 提出重大產品能力之前，請先讀這一頁。
> 一般的程式修正、重構、bug fix 不需要。

---

## 如果你只記得一頁

**為什麼存在？**
人腦**無法全盤細節地記住**自己學過的東西。書、筆記、經驗、方法論都還在，但**做決定的當下想不起來**，於是等於沒學過。

**Sai 是什麼？**
個人認知作業系統（Personal Cognitive Operating System）。

**解決什麼問題？**
把已經累積的知識與經驗，在**正確的時機**帶回你面前，並且把它們**連結、綜合、升級**成更好的判斷。

**永遠不能忘記的事：**
模型是可替換的引擎；Sai 的身分、記憶、經驗、知識模型、世界模型屬於 Sai。
Sai 可以變得更會思考，但**不可以擅自默默地改寫自己**。

**不該只因為做得到就做的事：**
更多面板、更多圖表、更多 agent、更多整合。
這些是表面與能力，不是目的。能力必須服務認知目的。

---

## 1. 核心初衷

> 做一個真正長期陪伴、理解你、會累積經驗，
> 而且能幫你看見自己看不到東西的認知夥伴。

Sai 的氣質來自三個概念性靈感。**這些是概念參照，不是要模仿角色**：

| 靈感 | 來源 | 取用的特質 |
| --- | --- | --- |
| **佐為 Sai** | 棋靈王 | 陪伴成長、提醒、教學、建設性挑戰 |
| **賈維斯 Jarvis** | 鋼鐵人 | 理解情境、管理風險、處理事情、主動協助 |
| **拉斐爾 Raphael** | 史萊姆 | 持續消化累積知識、重組、抽象化、升級，從既有認知進化出新能力 |

合起來，Sai 要成為**可信的策略夥伴**。MVP 要證明一條安全的個人認知迴圈：

```
Know me → Use knowledge → Help me → Remember → Learn → Improve
   → Review → Propose → Wait for approval
```

---

## 2. 產品定義

**Sai = Personal Cognitive Operating System**

不是：
- Second Brain
- 又一個 chatbot
- 只是 RAG
- 只是記憶層
- 基礎模型（foundation model）

差別不在儲存多少，而在**知識有沒有真的參與思考**。

**模型可以換，你的脈絡、知識與經驗屬於你，不屬於任何一家模型。** 這是產品定義的基本前提，不是差異化。比較表見 [Sai 是什麼？](../00-start-here/what-is-sai.md)。

---

## 3. 核心信念

信念全文只寫在一處：[為什麼需要 Sai？](../00-start-here/why-sai-exists.md) 的「核心信念」。包括：記憶屬於 Sai、模型可換、建設性反對、可以說「我不知道」、從結果學習、提案要人批准。

這裡只補兩條憲章層級的方向：

1. **Sai 應該逐步建立四個模型**：你（Self）、你的世界（World）、知識（Knowledge）、目標（Goals）。用它們協助理解、決策、風控、行動、學習與成長。這四個模型多數還是設計，見 §13。
2. **長期體驗應該像一個與你一起成長的個人世界**，而不是一堆筆記或一堆聊天紀錄。這是概念隱喻，不是要做成生態缸 UI 的規格。

---

## 4. 核心使用情境

| | 情境 | 說明 |
| --- | --- | --- |
| A | **思考／決策支援** | 結合目標、限制、過往經驗、知識與當前情境，協助判斷該怎麼做 |
| B | **長期專案夥伴** | 跨月跨年記得專案脈絡，使用者不必反覆重講歷史 |
| C | **知識工作** | 書、筆記、文章、方法、個人洞見主動參與思考，而非被動儲存 |
| D | **以結果為基礎的學習** | 結果成為經驗；經驗可能成為 CASE、PATTERN、PROCEDURE、乃至未來的技能與原則 |
| E | **反思／挑戰** | 協助揭露盲點、矛盾、風險與其他解釋方式 |
| F | **持續陪伴** | 打開 Sai 應該像回到「我的認知世界」，而不是打開一個用完即丟的聊天頁 |
| G | **收錄** | 在閱讀或對話中畫重點、寫心得；Sai 負責歸檔建議、連結與在對的時機喚回 |

---

## 5. 產品承諾

使用者已經累積了書、筆記、洞見、專案經驗與方法。但做決定的當下，常常想不起來「我幾年前其實學過跟這件事有關的東西」。存下來的知識，等於沒有被使用。下面四個承諾就是要解決這件事。

> **Remember more.**
> **Recall at the right time.**
> **Synthesize what you know.**
> **Evolve how you think.**

**Remember more — 記得更多**
關於你的背景、偏好、目標與經驗，Sai 自己記住，你可以確認、修正或拒絕。知識則從你標記的地方保存（畫重點、寫心得），Sai 負責整理、連結與喚回；哪些知識重要由你決定（ADR-064）。

**Recall at the right time — 在對的時機想起來**
知識應該依情境浮現。**即使你根本不記得該搜尋什麼**，它也要出現。

**Synthesize what you know — 綜合你已知的**
把書、筆記、經驗、情境與結果結合成新的理解，而不只是把片段找出來。

**Evolve how you think — 讓思考方式進化**
從累積的證據中，可能長出新的原則、流程、技能與更好的認知策略。

---

## 6. Raphael 式的認知演化

Sai 的長期方向是走出「搜尋 + 回想」，走向一個完整的循環：

```
Acquire → Remember → Recall → Connect → Synthesize
   → Evolve → Apply → Observe Outcome → Learn again
```

三個層次必須分清楚：

| 層次 | 意思 |
| --- | --- |
| **Retrieval（檢索）** | 找出已經知道的東西 |
| **Synthesis（綜合）** | 把已知的東西組合成新的答案 |
| **Evolution（演化）** | 把反覆的綜合與結果，變成更強、可重複使用的認知結構 |

演化出來的結構可能包括：Pattern、Principle、Procedure、Skill、Strategy。

> ⚠️ **這是長期產品方向，不是目前的實作狀態。**
> 目前實作到哪裡，見 [§13 現況 vs 願景](#13-現況-vs-願景)。

---

## 7. 自我演化的邊界

這一節是**強制**的，而且是 Sai 最重要的安全分界。

### A. 認知演化（可以越來越自動）

Sai 可以逐步改進：pattern、principle、procedure、skill，並從結果中學習。

### B. 系統演化（不可以安靜自我修改）

以下變更**永遠不可以**由 Sai 自行靜默執行：

- 原始碼
- 持久化設定
- provider routing 政策
- 安全政策
- 權限
- 部署

目前的安全路徑是：

```
Observe → Self Review → Adjustment Proposal → Human Approval
   → （未來）隔離環境執行／評估 → merge 或 reject
```

> **Sai 可以變得更會思考，但不被允許擅自默默地改寫自己。**

---

## 8. 功能決策過濾器

在加入任何重大功能之前，先問這七個問題：

1. 這是否幫助 Sai 更理解使用者／世界？
2. 這是否幫助相關知識在對的時機出現？
3. 這是否改善認知的連結／綜合／演化？
4. 這是否改善決策品質、學習或長期陪伴？
5. 這個能力**本質上是 Sai**，還是任何一個通用 AI app 也有？
6. 這是否只增加複雜度，而沒有強化核心迴圈？
7. 這是否可以晚點再做，而不傷害核心體驗？

**如果多數問題的答案是否定的，預設決策是：現在不要做。**

---

## 9. 反目標

Sai **不應該**變成：

- 沒有連貫認知模型的功能集合
- 加了一顆球的 ChatGPT clone
- 通用生產力儀表板
- 有 AI 搜尋的筆記軟體
- 圖本身就是產品的圖形視覺化產品
- 模型供應商的包裝層
- 沒有治理就會自我改寫的自主系統

UI、圖、語音、agent、marketplace 都是**表面與能力**。
它們必須服務認知目的。**它們不是目的。**

---

## 10. 開發治理

產品負責人已經無法逐行驗證所有實作程式碼。**這是可以接受的**，但前提是正確性透過以下方式被治理：

```
產品契約 + 架構契約 + 自動化測試 + E2E 驗收
   + 獨立審查 + 可追溯的決策紀錄
```

使用者**不需要**親自理解每一個實作細節。

但對於每一個關鍵能力，以下必須成立：

- 預期行為必須可被理解
- 輸入／輸出必須可被觀察
- 安全邊界必須明確
- 測試必須證明契約
- 失敗必須是可見的
- 重要決策必須被記錄
- 審查者必須能獨立驗證聲稱

---

## 11. 開發的信任模型

| 層級 | 誰要理解 | 理解什麼 |
| --- | --- | --- |
| **Level 1 — 產品真相** | 產品負責人 | Sai 承諾什麼、做什麼、不做什麼 |
| **Level 2 — 架構真相** | 架構者／審查者 | 主要子系統如何分離、資料住在哪、信任邊界在哪 |
| **Level 3 — 實作細節** | 實作代理人 | 個別函式／類別／程式碼 |

Level 3 可以委派給實作代理人，**前提是 Level 1 與 Level 2 仍然成立，且由測試與審查驗證**。

這是關鍵分界：

> **不要求產品負責人成為這個 codebase 裡最強的工程師。**

---

## 12. 變更控制

以下項目的重大變更，需要明確的架構／產品審查：

- 核心產品定義
- Memory 語意
- Learning 語意
- Knowledge 真相模型
- 自我演化邊界
- 自主性／權限模型

**不要讓實作代理人安靜地重新定義這些。**

其餘實作變更，只要契約不變，可以正常進行。

---

## 13. 現況 vs 願景

> 本節只描述分界原則。**逐項的權威狀態一律以 `docs/source/CURRENT_STATE.json` 為準**，那裡才是機器真相；此處不重複列舉，以免兩邊漂移。

**目前已驗證（VERIFIED）的能力包括**（示例，非完整清單）：
Personal Context、Knowledge 檢索、對話連續性（conversation continuity）、Outcome 捕捉、CASE / Pattern candidate、Learned Experience、Self Review、Adjustment Proposal。

**目前為部分完成（PARTIAL）**：
Perception、Knowledge Observatory UI、Sai Core Runtime UI 等。（Decision Orchestrator 是 v0.1 的退役模組，不算部分完成；見 Legacy 路徑。）

**長期方向（尚未實作，不得宣稱已完成）**：

- 大規模個人圖書館
- 成熟的情境式喚回
- 跨領域綜合
- Principle / Skill 演化
- 進階 Cognitive Evolution Engine
- 有治理的自主實作迴圈
- 完整 Self Model / Goal Model runtime
- Proposal Executor（批准後才套用）
- 多 Workspace 註冊與雲端多租戶（目前刻意不做）

### 更遠的方向：Cognitive Economy

未來，人們或許可以建立結構化的認知模組（某種「專家推理系統」），安裝、分享、掛載到自己的 Workspace，形成知識包（Knowledge Pack）與模組經濟。SPEC 裡對應的概念是 Sai Kernel（可重用契約）、Sai Workspace（個人認知環境）、Knowledge Pack（可攜策展知識）與 Template（不含憑證與私密記憶的可重用設定）。

| 宣稱 | 真相 |
|------|------|
| 「已經有模組市集」 | **否** |
| 「已經能掛載第三方 Cognitive Module」 | **否** |
| 「Kernel / Workspace 邊界有 SPEC」 | **是（設計）** |
| 「目前 repo ≈ Kernel + 一個隱式 Workspace」 | **是（實作現況）** |

```mermaid
flowchart TB
  subgraph future [FUTURE 概念]
    Author[模組作者] --> Pack[Knowledge Pack / Cognitive Module]
    Pack --> Store[可能的分享 / 市集]
    Store --> WS[使用者 Workspace]
  end
  subgraph now [CURRENT]
    Local[本機隱式 Workspace]
    Core[Sai Kernel 契約 / 程式]
  end
  future -.->|尚未打通| now
```

**這張圖回答的問題：** 為什麼文件裡會提到市集，但產品現在沒有商店按鈕？

> **原則：不要高估目前的實作。**
> 願景寫在願景區，現況寫在現況區，兩者不可混談。

---

## 相關文件

- [Sai 是什麼？](../00-start-here/what-is-sai.md)
- [為什麼需要 Sai？](../00-start-here/why-sai-exists.md)（含核心信念全文）
- [產品原則](./product-principles.md)
- [產品策略與定位](./strategy.md)：受眾、定位、差異化與商業風險
- 機器真相：`docs/source/SPEC.yaml`、`docs/source/CURRENT_STATE.json`、`docs/source/DECISIONS.json`
