最後對照程式碼：2026-11-13

# 詞彙表（Glossary）

這一頁是 Sai 名詞的唯一依據。介面、手冊與工單都照這裡的寫法。新增或改名一個名詞時，先改這一頁的名詞表與停用名詞清單，再改介面與手冊。

## 名詞表

一個東西只有一個名稱。程式裡的英文識別字不改名；下表寫明它們各自對應哪個名詞。

| 名詞 | 英文介面 | 程式識別字 | 停用的舊名詞 | 意思 |
|------|----------|------------|--------------|------|
| **檔案庫** | Archive | `library` | 圖書館 | 原件清單。可以匯入、閱讀、刪除、匯出。Sai 不改動原件 |
| **星圖** | Star map | 畫面 `city`，資料 `universe` | 知識宇宙、3D 知識宇宙、宇宙、星系、知識星系、星群 | 畫出 Sai 產出的東西：區域、概念與連結 |
| **區域** | Region | `DomainCandidate`、`dom_`，畫面 `district` | 領域、主題（指分類層時）、書架 | 唯一的分類。由 Sai 長出來，是連結密集處的鄰里。檔案庫與星圖共用 |
| **主區域** | Primary region | 讀取時推導，不儲存 | 無 | 一份來源在檔案庫與匯出中歸入的那一個區域 |
| **來源** | Source | `source` | 無 | 匯入的一份原件 |
| **來源資料夾** | Source folder | 來源的相對路徑 | 無 | 原件匯入時的相對資料夾。它是原件的事實，不是分類 |
| **概念** | Concept | `concept` | 無 | 知識的單位 |
| **連結** | Link | `relation` | 無 | 兩個概念之間的關係。有類型，也有原文依據 |
| **主張** | Claim | `claim` | 無 | 一句可以被支持或質疑的說法 |
| **證據** | Evidence | `evidence` | 無 | 支持或質疑一個主張的原文 |
| **提煉稿** | Refined draft | `refine`、`ref_` | 無 | Sai 把一份來源重新編排後的稿。提煉稿不算證據 |
| **提煉** | Refine | `refine` | 整編（當介面動作時）、還沒提煉 | 產生提煉稿的動作，也是按鈕上的字。狀態是「已提煉」（Refined）和「待提煉」（Not refined yet） |
| **整編、匯編** | 不出現在介面 | 無 | 無 | 提煉的兩種做法。只出現在這一頁 |
| **精華** | Essence | `essence` | 無 | Sai 從一個區域或自選的一組來源萃取的重點。動詞是「萃取」（Extract） |
| **未歸屬** | Unplaced | 沒有區域歸屬 | 未分類、待歸架 | 沒有區域的來源、概念、提煉稿或主張。檔案庫與星圖共用 |
| **待複核** | Needs review | `needs_review` | 無 | 證據的來源已改版或已不存在（例如來源被刪除） |
| **個人脈絡** | Personal Context | `personal_context` | 無 | 關於你的條目。「脈絡」只用在這個詞裡 |

## 停用名詞清單

這是唯一的停用名詞清單。自動檢查 `tests/test_terminology.py` 讀這張表。介面翻譯檔、介面程式與手冊出現停用名詞時，檢查失敗，並指出檔案、行號和改用的名詞。

- 範圍「全部」：掃 `ui/src/locales` 的翻譯文字、`ui/src` 的程式檔（`.ts`、`.tsx`、`.js`、`.jsx`、`.html`、`.css`，整個檔案逐行掃，註解也算；測試檔、`ui/src/test` 與 `ui/src/generated` 除外），以及 `docs/handbook`（這一頁除外）。
- 範圍「翻譯檔與程式字串」：掃 `ui/src/locales` 的翻譯文字，以及 `ui/src` 程式檔裡用引號包起來的字串（同一行內的 `'…'`、`"…"`、`` `…` ``；註解與識別字不算）。程式字串裡的英文名詞分大小寫，所以 `'library'` 這類路由與 key 不算。這些詞也有一般語意，所以另有一張允許清單。手冊不掃，因為手冊裡的「脈絡」多半在講個人脈絡。
- 範圍「翻譯檔」：只掃 `ui/src/locales` 的翻譯文字。
- 不掃歷史紀錄：`docs/source/LOG.jsonl`、`docs/reports`、`docs/source/decisions`。
- 英文名詞比對整個字；翻譯檔與手冊不分大小寫。同一行有較長的停用名詞時，只報較長的那個。

| 停用名詞 | 改用 | 範圍 |
|----------|------|------|
| 圖書館 | 檔案庫 | 全部 |
| 3D 知識宇宙 | 星圖 | 全部 |
| 知識宇宙 | 星圖 | 全部 |
| 宇宙 | 星圖 | 全部 |
| 知識星系 | 星圖 | 全部 |
| 星系 | 星圖或區域 | 全部 |
| 星群 | 區域 | 全部 |
| 書架 | 區域 | 全部 |
| 待歸架 | 未歸屬 | 全部 |
| 未分類 | 未歸屬 | 全部 |
| 還沒提煉 | 待提煉 | 全部 |
| 整編 | 提煉 | 全部 |
| 匯編 | 提煉 | 全部 |
| 領域 | 區域 | 翻譯檔與程式字串 |
| 主題 | 區域 | 翻譯檔與程式字串 |
| 脈絡 | 個人脈絡，或依意思改寫（例如歷史紀錄、來源出處） | 翻譯檔與程式字串 |
| Knowledge Universe | Star map | 翻譯檔 |
| Universe | Star map | 翻譯檔 |
| Universes | Star map | 翻譯檔 |
| Galaxy | Star map 或 Region | 翻譯檔 |
| Galaxies | Star map 或 Region | 翻譯檔 |
| Constellation | Region | 翻譯檔 |
| Constellations | Region | 翻譯檔 |
| Domain | Region | 翻譯檔 |
| Domains | Region | 翻譯檔 |
| Topic | Region | 翻譯檔 |
| Topics | Region | 翻譯檔 |
| Shelf | Region | 翻譯檔 |
| Shelves | Region | 翻譯檔 |
| Library | Archive | 翻譯檔與程式字串 |

## 允許清單

下面的字串在一般語意下使用停用名詞，不算違規。檢查時先拿掉這些字串，再找停用名詞。每一列是含上下文的整段字串，要整段相同才算；例如「多次聊到同一個主題」允許，「把來源移到同一個主題」不允許。新增一列時，寫進足夠的上下文，讓它只對到那一句的一般語意。

| 允許的字串 | 為什麼 |
|------------|--------|
| 外觀主題 | 介面的顏色主題，不是分類 |
| 導覽主題 | 導覽的題目，不是分類 |
| tour topic | 導覽的題目，不是分類 |
| 多次聊到同一個主題 | 一般語意：聊天時反覆談到的事 |
| such as a recurring topic | 一般語意：聊天時反覆談到的事 |
| 個人脈絡 | 「脈絡」只用在這個詞裡 |

## 其他名詞

技術識別字保持英文。

| 詞 | 白話 |
|----|------|
| **Sai Core** | 處理一輪對話的中樞：分類問題、組裝情境、呼叫模型、發出事件 |
| **PERSONAL / WORLD** | 每輪問題的兩種類型；WORLD 問題不帶你的資料 |
| **Librarian** | 回答後判斷哪些筆記「跟你有關」的一次模型判斷 |
| **DECLARED / INFERRED** | 你說過的 / Sai 推測的 |
| **CANDIDATE / CONFIRMED** | 等你確認 / 你確認過；只有你能確認 |
| **自我文件** | 「Sai 怎麼看我」，從個人脈絡即時組出，不存檔 |
| **supersede** | 寫一條新條目取代舊條目；舊條目退休，不改寫 |
| **Workspace Knowledge** | 你明確啟用的資料 |
| **STAGING** | 匯入後、啟用前的暫存區；不會長出任何東西 |
| **Candidate** | Sai 提議的新知識；只有你能確認或拒絕 |
| **Excerpt（劃線）** | 你標記的段落；不是證據 |
| **Runtime History** | 一輪實際發生的事件紀錄 |
| **history_integrity** | 紀錄能不能當證據：COMPLETE / INCOMPLETE / UNKNOWN |
| **Outcome** | 一輪之後的結果 |
| **MemoryRecord** | Sai 留下的經驗：CASE / PATTERN / PROCEDURE |
| **CASE** | 一個可信 run 的一次經驗 |
| **PATTERN** | 至少兩個獨立 run 重複出現的模式；先是 CANDIDATE |
| **PROCEDURE** | 可重複的做法；只能明確建立 |
| **Self Review** | 用可信證據做的自我檢視 |
| **Adjustment Proposal** | 調整提案；不是執行 |
| **ModelRouter** | 依能力與隱私選供應商（Provider）與模型 |
| **模型鏈 model_chain** | 同一供應商內依序嘗試的模型 |
| **SaiIdentity** | Sai 自己是誰；不是你的檔案 |
| **ConversationSession** | 這幾輪的短期上下文；不是長期記憶 |
| **Kernel** | 可重用的契約與程式；不含個人資料 |
| **Workspace** | 一個人的資料邊界；由伺服器決定 |
| **Knowledge Universe（SPEC 用法）** | 型別化的知識物件集合與它的資料模型。程式與 SPEC 沿用這個英文名；介面上是星圖 |
| **Knowledge Pack** | 可安裝的知識包；runtime 還沒實作 |
| **LEGACY** | 舊模組或舊路由 |
