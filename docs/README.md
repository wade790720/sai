# Sai 文件入口

**一句話：** Sai 是個人認知作業系統（Personal Cognitive Operating System）——不是另一個聊天機器人，也不是單一模型的外殼。

> Canonical（機器權威）：`docs/source/*`  
> 人類可讀手冊：[`docs/handbook/`](./handbook/)  
> 活文件系統 UI：Sai 應用程式 `/docs` → **手冊**

> 🧭 **提出重大產品能力之前，先讀 [核心憲章 Core Charter](./handbook/01-vision/core-charter.md)。**
> 它保存 Sai 為什麼存在、是什麼、以及什麼不該被做。
> 一般的程式修正、重構與 bug fix 不需要。

---

## 從這裡開始（約 5 分鐘）

1. [Sai 是什麼？](./handbook/00-start-here/what-is-sai.md)
2. [為什麼需要 Sai？](./handbook/00-start-here/why-sai-exists.md)
3. [MVP 五分鐘導覽](./handbook/00-start-here/mvp-in-5-minutes.md)
4. [詞彙表](./handbook/00-start-here/glossary.md)

## 想看願景

- [**核心憲章 Core Charter**](./handbook/01-vision/core-charter.md) ← 產品初衷、邊界與治理
- [願景總覽](./handbook/01-vision/vision.md)
- [信念與動機](./handbook/01-vision/beliefs.md)
- [未來：Cognitive Economy（非 MVP）](./handbook/01-vision/future-cognitive-economy.md)

## 想看它怎麼運作

- [運作總覽](./handbook/02-how-sai-works/overview.md)
- [Personal Context](./handbook/02-how-sai-works/personal-context.md)
- [Knowledge](./handbook/02-how-sai-works/knowledge.md)
- [Memory / Learning](./handbook/02-how-sai-works/memory-learning.md)
- [Model Router](./handbook/02-how-sai-works/model-router.md)
- [Self Review](./handbook/02-how-sai-works/self-review.md)

## 想看架構與邊界

- [系統架構](./handbook/03-architecture/system-overview.md)
- [資料邊界](./handbook/03-architecture/data-boundaries.md)
- [信任與歷史完整性](./handbook/03-architecture/trust-integrity.md)
- [Legacy 提醒](./handbook/03-architecture/legacy.md)

## 目前 MVP

- [範圍](./handbook/04-mvp/scope.md)
- [現況摘要](./handbook/04-mvp/current-status.md)（細節以 `/docs/state` 為準）
- [端到端流程](./handbook/04-mvp/e2e-flow.md)

## 開發者

- [上手](./handbook/05-developer/getting-started.md)
- [倉庫地圖](./handbook/05-developer/repository-map.md)
- [關鍵決策](./handbook/05-developer/key-decisions.md)
- [如何改文件](./handbook/05-developer/working-with-docs.md)

---

## 狀態標籤（閱讀時請記住）

| 標籤 | 意思 |
|------|------|
| **VERIFIED** | 已對當前範圍驗證通過 |
| **IMPLEMENTED** | 有程式，未必完整驗證 |
| **PARTIAL** | 部分完成 |
| **PLANNED** | 路線圖計畫中 |
| **FUTURE** | 長期願景，非 MVP |
| **LEGACY** | 舊路徑，勿當現行 SaiCore 主幹 |

手冊是**解說**；實作狀態以 `docs/source/CURRENT_STATE.json` 與 UI `/docs/state` 為準。
