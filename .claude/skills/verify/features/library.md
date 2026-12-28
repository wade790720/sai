# Library

檔案庫 holds the user's untouched originals. The user imports files, opens a source, asks Sai to refine it (整理成筆記) into its notes (筆記), takes away a claim that is not right, and accepts or declines Sai's reorganize proposals (整理提議).

## Sub-features

- `library-import`: `匯入檔案` adds an original; importing the same file again stores nothing new.
- `library-reimport`: a zip of two files imported again with one file changed reports one updated original and one already in the archive, none new.
- `library-image`: an imported image waits until a route is ticked under `讀取圖片文字`; its text then becomes a source whose page shows it, and chat cites it.
- `library-scan`: a 3-page scanned PDF (image pages, no text) waits the same way; once read, its source page shows each page's text under 第 N 頁.
- `library-refine`: `整理成筆記` on a source, consent, then `打開筆記` shows the refined body.
- `library-claims`: a claim card shows `不對` and `詳細資料` and nothing to confirm (a merged one says `不對，N 種寫法都拿掉`); `不對` removes the sentence, also after reload; a region with two opposite sources asks one question.
- `library-proposals`: `送出並取得提議`; Sai places a 未歸屬 source in an existing region, 檔案庫 shows it there, 週回顧 lists it, and `移出` takes it out (SAI-681).
- `library-layout`: 檔案庫 shows a source row inside the first 1440x900 screen, every 需要你 item has a link, at most 3 claims show before `看全部 N 條`; a region page lists its sources before the essence, and an empty essence is one line. Opened by its name, the region page starts at the top; the journey then extracts the essence (the fake model answers with one sentence), moves a source out so the essence goes stale, and checks that 再做一次 on 檔案庫 opens the region page with the essence in view.
- `essence-fallback`: launch with `VERIFY_CODEX=1 VERIFY_CODEX_FAIL=1`. With the local model first, a region's 跨書整理 has no model line. With the failing subscription first, `ChatGPT 訂閱 額度用完，改用 <local model>` stands under the character count, `。這次讀的檔案庫內容比平常少` follows once the subscription cools down, and the line is the same after a reload.

## How to get to it (user POV)

- Sidebar `檔案庫` for import, sources and claims.
- Sidebar `所有畫面`, then `整理提議` in the index, for proposals.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline, scenario `1m`. Steps mirror `ui/e2e/smoke.spec.ts`.

- **Import.** Click `side.getByRole('button', { name: '檔案庫' })`. Start `page.waitForEvent('filechooser')`, click `getByRole('button', { name: '匯入檔案', exact: true })`, `setFiles({ name, mimeType: 'text/plain', buffer })`. One file gets one sentence and no counts: the report's `status` reads `<name>.txt 已放進檔案庫，在「未歸屬」。 打開`; `getByTestId('v85-lib-unplaced')` has one button starting with the file name. A second import reads `<name>.txt 已經在檔案庫，沒有再存一份。 打開`, and `打開` leads to the copy already there.
- **Re-import.** Pick a zip `<tag>.zip` holding `<tag>/a.txt` and `<tag>/b.txt`; the summary reads `匯入完成：新增 2 份原件，0 份已在檔案庫，0 份沒有匯入。`. Pick it again with `a.txt` changed: `匯入完成：新增 0 份原件，更新 1 份原件，1 份已在檔案庫，0 份沒有匯入。`; the `revised` row reads `內容改過，存成這份原件的新版本，舊版本還在。`.
- **Image.** Import a PNG the same way (bytes after IEND make each run's file new). The row reads `圖片還沒讀。…`; the group `讀取圖片文字` has the checkbox `同意送到 qwen2.5:7b（本機）（127.0.0.1） · 要交給本機的模型` and a disabled `讀取圖片文字` button until it is ticked. After the click the report has one `li[data-outcome="added"]`. `打開` leads to the source page, where `getByTestId('v85-source-ocr')` shows `MOCK 圖上文字：總額 NT$ 1,280`, the route line `由 qwen2.5:7b（本機） 從圖片辨識出來` and `MOCK 圖片描述` apart. The import is active at once, so there is no `啟用這份`. `問這份` and a question: the answer quotes the image text and a `來源 N：verify-image-…` button cites it.
- **Refine.** Open `getByRole('button', { name: /^行銷retention 0007( |$)/ })`; heading level 1 `行銷retention 0007`. Click `整理成筆記`, check `我同意把上面寫的內容送給模型`, click `送出並整理`, then `打開筆記` (up to 30 s). `getByTestId('v85-refined-body')` has heading level 5 `這是第 7 份來源的第 3 段`.
- **Claim.** On 檔案庫, heading level 3 `檔案庫的主張（N 條）`. The card with text `這是第 0 份來源的第 0 段（甲）` has the buttons `不對` and `詳細資料`. Click `不對`; the status line reads `已拿掉：「…」`, the count in the heading falls by one, and the card stays away after `page.reload()`. Then open regions until `兩份來源說法相反` shows a question, and answer it.
- **Proposals.** Import a text file; without the standing grant that finishing first run writes, it stays 未歸屬. Open `所有畫面` → `#v84index` button `/^整理提議/`; heading `Sai 的整理提議`. Check the consent box, click `送出並取得提議` and wait for the job to reach `SUCCEEDED`. `GET /v1/reviews/weekly` lists the source in `placed`; 檔案庫 shows it in that region; 週回顧 shows `：放進「<region>」` on its `wk-placed` row. Click `移出`; the row goes away and the weekly response no longer lists it.
- **Side effects.** `api('/v1/library')`: group counts grow by one after the import.

## Gotchas

- Finishing first run writes the standing grant (SAI-679). With it Sai refines and places active sources with no consent box. Every journey starts without it, so `library-refine`, `library-proposals` and `essence-fallback` check the box; `ui/e2e/smoke.spec.ts` covers the path with the grant.
- Refine and proposals depend on the fake model's parsers in `ui/e2e/fakeModel.mjs`. If a prompt format changes, the fake model returns an empty answer and the journey fails there: a real finding, not a driver bug.
- In scenario `empty` there is no `行銷retention 0007` and no claims; only `library-import`, `library-reimport`, `library-image` and `library-scan` apply.
