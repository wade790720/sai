# Sai 文件入口

**一句話：** Sai 是個人認知作業系統（Personal Cognitive Operating System）——不是另一個聊天機器人，也不是單一模型的外殼。

> 核心層（產品方向的權威，只由 Owner 修改）：手冊的 `00-start-here`、`01-vision`、`02-how-sai-works`  
> Canonical（實作細節的權威與紀錄）：`docs/source/*`  
> 人類可讀手冊：[`docs/handbook/`](./handbook/)  
> 在介面裡看：開發版文件入口（`/next?view=docs`），只在開發版

> 🧭 **提出重大產品能力之前，先讀 [核心憲章](./handbook/01-vision/core-charter.md)。**
> 它保存 Sai 為什麼存在、是什麼、以及什麼不該被做。
> 一般的程式修正、重構與 bug fix 不需要。

---

## 從這裡開始（約 5 分鐘）

1. [Sai 是什麼？](./handbook/00-start-here/what-is-sai.md)
2. [為什麼需要 Sai？](./handbook/00-start-here/why-sai-exists.md)
3. [詞彙表](./handbook/00-start-here/glossary.md)

## 想看願景

- [**核心憲章**](./handbook/01-vision/core-charter.md) ← 產品初衷、邊界、現況與長期方向
- [產品原則](./handbook/01-vision/product-principles.md)
- [產品策略與定位](./handbook/01-vision/strategy.md) ← 受眾、定位、差異化、護城河、風險

## 想看它怎麼運作

- [運作總覽](./handbook/02-how-sai-works/overview.md)
- [認知迴圈](./handbook/02-how-sai-works/cognitive-loop.md)
- [Personal Context](./handbook/02-how-sai-works/personal-context.md)
- [Knowledge](./handbook/02-how-sai-works/knowledge.md)
- [Memory / Learning](./handbook/02-how-sai-works/memory-learning.md)
- [Model Router](./handbook/02-how-sai-works/model-router.md)
- [Self Review](./handbook/02-how-sai-works/self-review.md)

## 想看架構與邊界

- [架構圖：現在、為什麼、最終](./handbook/03-architecture/architecture.md)
- [資料邊界](./handbook/03-architecture/data-boundaries.md)
- [信任與歷史完整性](./handbook/03-architecture/trust-integrity.md)
- [Legacy 提醒](./handbook/03-architecture/legacy.md)

## 目前狀態

- MVP 的認知迴圈：[核心憲章 §1](./handbook/01-vision/core-charter.md#1-核心初衷)
- 現況以 `docs/source/CURRENT_STATE.json` 為準（開發版文件入口（`/next?view=docs`）的「狀態」頁可看）

## 開發者

- [上手](./handbook/04-developer/getting-started.md)
- [倉庫地圖](./handbook/04-developer/repository-map.md)
- [如何改文件](./handbook/04-developer/working-with-docs.md)
- [Google Drive 設定](./handbook/04-developer/google-drive-setup.md)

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

手冊是**解說**；實作狀態以 `docs/source/CURRENT_STATE.json` 為準（開發版文件入口（`/next?view=docs`）可看）。
