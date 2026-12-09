# SAI-544 介面字串檢查：zh-TW 翻譯檔

**日期：** 2026-12-09
**Ticket：** SAI-544（清理 6：四條介面流程的審查報告）
**檢查方法。** review-gates 的中文分工，先用 `better-writing` 看介面用語，再用 `zh-tw-writing` 看台灣用法、標點與 AI 腔。依 ticket，不看逗號句號比例

## 範圍

`ui/src/locales/zh-TW/` 的 11 個檔案（`board`、`common`、`docs`、`home`、`saiChat`、`saiHighlight`、`saiKnowledge`、`saiSelf`、`saiSetup`、`saiShell`、`saiWorkspace`），共 2,705 個字串，全部看過一次。做法是把每個字串攤平成一行，另存一份「行號、key」對照表，再逐段讀，並用 `zh-tw-writing` 的 `scripts/check_zh.py` 跑一次。

不在範圍內的：`ui/src/features/settings/` 的中文直接寫在 `settingsCopy.ts` 與 `copy('…')` 裡，不經過 locales（例如設定頁的「Sai 由上往下試。拖拉調整順序；…」），這次沒有逐條檢查。設定報告裡引用到的那幾句除外。

## 已經列在流程報告的字串

下面兩組字串的問題已經在流程報告裡算過一次，這裡只列出 key，不重複計算。

| 問題 | key | 見 |
| --- | --- | --- |
| 把英文錯誤碼 `{{code}}` 直接給使用者看 | `saiShell.library.import.outcome.failed`、`saiShell.library.import.batchFailed`、`saiShell.library.job.why.provider_error`、`saiSetup.first.social.error.other` | 匯入報告第 1 項 |
| 要使用者去改 `.env.local` | `saiSetup.outbound.reflexNoKey`、`saiSetup.drive.setupHint`、`saiSetup.drive.pickerHint`、`common.settings.webSearch.noKey` | 設定報告第 1 項 |
| Windows 上顯示 ⌘ | `saiWorkspace.composer.hint`、`saiWorkspace.help.keys1` | 首頁提問報告第 11 項 |
| 兩個輸入框的 placeholder 不同 | `saiWorkspace.composer.placeholder`、`home.input.placeholder` | 首頁提問報告第 12 項 |

## 問題

依嚴重度排序。這份報告的「來源」都是翻譯檔本身。

| # | 嚴重度 | 檢查 | 位置 | 問題 | 依據 | 方向 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | MEDIUM | better-writing | `saiHighlight.editor.save`「存到知識庫」、`saiWorkspace.note.topicSources`「描述與來源來自你的知識庫。主張在檔案庫的區域頁。」、`home.circuit.noPersonalKnowledge`、`home.research.proposal.blocked.KNOWLEDGE_UNAVAILABLE`、`board.chip.store_knowledge`、`board.desc.store_knowledge`、`board.desc.context`，共 7 處 | 「知識庫」不在 `docs/handbook/glossary.md` 的名詞表裡。`saiWorkspace.note.topicSources` 同一句裡「知識庫」和「檔案庫」並列，讀者分不出是不是同一個地方，畫線存檔寫「存到知識庫」，使用者在介面上找不到叫這個名字的頁面 | `better-writing`「One voice, one vocabulary」，glossary「一個東西只有一個名稱」 | 指的是原件清單就改成「檔案庫」，指的是另一個東西，就先寫進 glossary（見 Owner 決定） |
| 2 | MEDIUM | zh-tw-writing | 47 個字串用了分號，`home` 11 個、`board` 8 個、`saiShell` 8 個、`saiWorkspace` 7 個、`common` 5 個，其他分散。例如 `board.replayHint`「順序與結果來自真實事件；節奏為示意（整趟常常不到 1 秒）。」、`board.desc.router`「依備援順序挑要用的模型引擎；失敗會換下一個。」 | 這些分號連接的是前後有因果或補充關係的句子，不是句型相同、可以寫成清單的並列 | `zh-tw-writing`「分號少用」 | 依前後關係改成逗號或補上關聯詞，例如「依備援順序挑要用的模型引擎，失敗就換下一個。」不要直接換成句號 |
| 3 | LOW | zh-tw-writing | 刪節號有兩種寫法：52 個字串用「…」（例如 `連線中…`、`思考中…`），19 個用「⋯」（`saiShell` 15 個，例如 `saiShell.library.import.reading`「正在讀取檔案⋯」），其中 2 個寫成「⋯⋯」（`saiShell.library.retrieval.opening`「開啟中⋯⋯」） | 同一類「正在…」的狀態字用了三種刪節號，同一個畫面裡看得出來（檔案庫的「正在讀取檔案⋯」與輸入框的「跟 Sai 說說…」） | `zh-tw-writing`「刪節號寫成「……」」，`better-writing`「One voice, one vocabulary」 | 選一種寫法全部統一。狀態字空間小，用單一「…」較合適，這需要 Owner 確認是否接受與教育部手冊不同 |
| 4 | LOW | zh-tw-writing | `saiSelf.review.keys`「快捷鍵：↑ ↓ 移動 · …」，`common.status.ROLLED_BACK`「已回滾」 | 「快捷鍵」「回滾」是中國用語 | `zh-tw-writing` 第六節，`references/terms.md` | 改成「快速鍵」與「已還原」 |
| 5 | LOW | zh-tw-writing | `home.attachments.status.uploaded`「已上傳・傳送後才會讀取」、`home.attachments.status.uploadedImage`，`common.status.exists-unverified`「存在·未驗證」 | 前兩個用日文的「・」，其他字串都用前後有空格的「 · 」，`exists-unverified` 的「·」前後沒有空格 | `zh-tw-writing`「間隔號」，`better-writing`「One voice, one vocabulary」 | 都改成和其他字串相同的「 · 」，或改寫成「已上傳，傳送後才會讀取」 |
| 6 | LOW | better-writing | `saiWorkspace.frontier.near`「靠近「{{name}}」 · 」、`saiWorkspace.help.keys1`「− + 縮放 · ⌘ K 搜尋 · 」 | 字串以分隔符號結尾，表示程式把好幾段字串接成一句。換語言時語序沒辦法調整 | `better-writing`「Build strings whole」 | 整句寫成一個字串，用參數帶入變動的部分 |

## 檢查過、沒有問題的

- 沒有「您」，沒有驚嘆號，沒有「Oops」一類的說法。
- 中文字串裡沒有半形逗號或半形括號，同一個字串裡的中英文、中文與數字之間都有空格。`check_zh.py` 報的 91 處「中英文沒有空格」，都是把相鄰兩個字串接在一起造成的，不在同一個字串裡。
- glossary 的停用名詞（圖書館、待歸架、未分類、書架、整編、領域等）沒有出現。`tests/test_terminology.py` 已經在檢查這一項。
- AI 腔：沒有強提示。`check_zh.py` 報的 3 段「弱提示密集」，都是把不相干的字串接在一起後才湊滿的，單一字串裡沒有。
- `check_zh.py` 報的「域名」（2 處）、「存儲」、「文檔」都是跨字串或跨詞的誤判：「區域名稱」、「取消儲存」接「儲存中…」、「貼文」接「檔壞了」。
- 需要看語意的詞逐一回到句子看過：「文件」指文件（20 處）、「支持」指證據支持主張（29 處）、「保存」「通過」「項目」「程序」都是台灣的正常用法，不改。

## 沒有檢查的

- `ui/src/features/` 裡直接寫在程式碼的中文（見範圍）。
- 伺服器回傳、直接顯示在畫面上的中文。
- 英文翻譯檔。
- 逗號句號比例：ticket 指定不看。

## 驗證

| 檢查 | 結果 |
| --- | --- |
| `python -I locales_dump.py` | 從 11 個檔案攤平出 2,705 個字串 |
| `python -I -X utf8 check_zh.py zh-TW-strings.txt` | 分號 49 處（同一字串內有兩個分號的算兩處，字串數是 47）、間隔號 3 處、中國用語 6 處（其中 4 處是誤判）、需要看語意的詞 6 類 |
| 逐段閱讀 | 第 1、6 項與「已經列在流程報告的字串」來自這一步 |

## 結論

翻譯檔整體符合台灣用法，沒有 AI 腔。要處理的是「知識庫」這個沒有定義的名稱，以及 47 個分號，其餘是統一寫法的小修。
