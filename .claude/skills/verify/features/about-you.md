# About you

關於你 shows what Sai knows about the user. In the tab `你認識的你` the user writes their own note, which saves as they type and is still there after a reload.

## Sub-features

- `about-note`: type in the note editor; status `已儲存`; text survives reload.
- `about-admitted`: type `我比較喜歡用表格整理資料。我正在做一個讀書會網站。我同學說我很會整理。` in a new chat; 關於你 shows the first two (the second under `專案`) with `已採用` and `不對`, and no `確認`. The third never shows `已採用`. `不對` on the project takes it off the page.
- `style-image`: an imported style image shows on `Sai 認識的你` as `風格參考圖 · 喜歡的貼文風格`, with `匯入自「喜歡的貼文風格」資料夾`, a thumbnail that opens large, and `這張圖找不到` when the file is gone.

## How to get to it (user POV)

- Sidebar `關於你`, then the tab `你認識的你`.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline.

- **Open.** `side.getByRole('button', { name: '關於你' }).click()`, then `page.getByRole('tab', { name: '你認識的你' }).click()`.
- **Write.** Click `getByRole('textbox', { name: '你認識的你' })`, start `page.waitForResponse` for `PUT /v1/about-you/note` ok, `page.keyboard.type(note)`.
- **Saved.** `getByRole('tabpanel', { name: '你認識的你' }).getByRole('status')` reads `已儲存`.
- **Persisted.** `page.reload()`, open the tab again; the textbox contains `note`.
- **Admitted.** Sidebar `對話`, `新對話`, type the three sentences, send. Wait until `GET /v1/claims?scope=personal_context` lists them. Open `關於你` › `Sai 認識的你`. The first two rows show `已採用` and `不對`, and no `確認`; the third has no `已採用`. Click `不對` on the project; its row leaves.

## Driving `style-image`

Preconditions: baseline. The journey imports one PNG through `/v1/collections` before opening the page, and posts one preference whose file is not in the collection.

- **Open.** Sidebar `關於你` (the default tab is `Sai 認識的你`).
- **Card.** Button `看大圖：風格參考圖 · 喜歡的貼文風格`, line `匯入自「喜歡的貼文風格」資料夾`, and `這張圖找不到` for the missing file.
- **Large.** Click the thumbnail. Dialog name `風格參考圖 · 喜歡的貼文風格`.

## Gotchas

- Type with the keyboard after clicking the editor, as `ui/e2e/smoke.spec.ts` does; that path is the one known to fire the save.
- Wait for the PUT before reloading, or the reload races the save.
