# Sai Atlas

`sai-atlas.html` 是 Owner 看 Sai 全貌的一頁：架構畫布與開發進度。用瀏覽器直接開。

它是釐清架構的輔助工具，不是規範。工單、ADR、SPEC 不引用它。定案的部分照正常的路進 repo：方向寫進核心手冊，決定寫成 ADR，規格寫進 SPEC。

## 卡片上的進度條

每張卡片連到它涵蓋的 ROADMAP 項目，再加上這張卡片自己列出的缺口。

- 綠色：已完成。ROADMAP 是 `shipped`，或缺口已做完。
- 黃色：做一半。ROADMAP 是 `in_progress`，或缺口正在做。
- 空白：還沒做。ROADMAP 是 `planned`、`future`，或缺口還沒開始。

點一張卡片，右邊的詳情會列出每一項，以及相關的工單。工單連到 Notion 的「Sai Development Tickets」；沒有 Notion 頁面的工單連到它的 PR，或只顯示名稱。

## 資料放在哪裡

頁面裡有一段 `<script type="application/json" id="progress">`：

- `cards`：卡片 id 對到 ROADMAP id（`r`）、卡片自己的缺口（`g`：文字、`d`／`h`／`t`、工單），以及其他相關工單（`k`）。手動維護。
- `tickets`：工單 id 對到 Notion 狀態（`s`）與連結（`u`）。照 Notion 手動維護。
- `roadmap`、`asOf`：由腳本寫入。

## 更新

ROADMAP.yaml 改了之後，在 repo 根目錄執行：

```bash
python docs/atlas/sync_progress.py
```

腳本會重寫 ROADMAP 的快照。卡片指到不存在的 ROADMAP id 時，腳本會停下來並列出這些 id。

改了畫布或卡片內容，種子資料（`id="seed"`）就變了。這時要把 `const STORAGE` 的鍵改成新種子的 sha1 前 10 碼。不改的話，看過舊版的瀏覽器會繼續顯示舊的草稿。
