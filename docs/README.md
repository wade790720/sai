# Sai 文件入口

**一句話：** Sai 是以使用者的知識為主體的個人智慧系統。它不是另一個聊天機器人，也不是單一模型的外殼。

> 核心層（產品方向的權威，只由 Owner 修改）：[`docs/handbook/`](./handbook/README.md) 第一層的八頁  
> Canonical（實作細節的權威與紀錄）：`docs/source/*`  
> 參考頁（只說明現況）：`docs/handbook/reference/`  
> 被取代的舊頁（不是依據）：[`docs/legacy/`](./legacy/README.md)  
> 在介面裡看：開發版文件入口（`/next?view=docs`），只在開發版

> 🧭 **提出重大產品能力之前，先讀 [核心憲章](./handbook/core-charter.md) 與 [使用情境](./handbook/usage-scenarios.md)。**
> 一般的程式修正、重構與 bug fix 不需要。

---

## 核心手冊

1. [閱讀入口](./handbook/README.md)
2. [核心憲章](./handbook/core-charter.md)：Sai 為何存在、不能犧牲什麼
3. [Sai 是什麼？](./handbook/what-is-sai.md)
4. [Sai 為誰而存在](./handbook/who-sai-serves.md)
5. [使用情境 S01–S08](./handbook/usage-scenarios.md)
6. [信任與邊界](./handbook/trust-and-boundaries.md)
7. [如何運作](./handbook/how-sai-works.md)
8. [詞彙表](./handbook/glossary.md)：名詞的唯一依據

## 參考：它現在怎麼運作

- [運作總覽](./handbook/reference/how-sai-works/overview.md)
- [認知迴圈](./handbook/reference/how-sai-works/cognitive-loop.md)
- [個人脈絡](./handbook/reference/how-sai-works/personal-context.md)
- [知識](./handbook/reference/how-sai-works/knowledge.md)
- [檔案庫](./handbook/reference/how-sai-works/sources-library.md)
- [記憶與學習](./handbook/reference/how-sai-works/memory-learning.md)
- [模型路由](./handbook/reference/how-sai-works/model-router.md)
- [自我檢視](./handbook/reference/how-sai-works/self-review.md)

## 參考：架構與邊界

- [架構圖：現在、為什麼、最終](./handbook/reference/architecture/architecture.md)
- [資料邊界](./handbook/reference/architecture/data-boundaries.md)
- [信任與歷史完整性](./handbook/reference/architecture/trust-integrity.md)
- [Legacy 提醒](./handbook/reference/architecture/legacy.md)

## 目前狀態

- 現況以 `docs/source/CURRENT_STATE.json` 為準（開發版文件入口（`/next?view=docs`）的「狀態」頁可看）

## 開發者與測試

- [上手](./handbook/reference/developer/getting-started.md)
- [倉庫地圖](./handbook/reference/developer/repository-map.md)
- [如何改文件](./handbook/reference/developer/working-with-docs.md)
- [資料安全：備份與還原](./handbook/reference/developer/data-safety.md)
- [Google Drive 設定](./handbook/reference/developer/google-drive-setup.md)
- [測試指引](./handbook/reference/tester/how-to-test.md)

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
