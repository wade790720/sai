# Chat

The user asks Sai something, sees the question and Sai's answer in a thread, and finds the thread again in 對話. With the fake model the answer is always `MOCK 回答：這是測試用的模擬模型。`.

## Sub-features

- `chat-ask-today`: ask from the 今天 composer; the app switches to 對話 with the new thread.
- `chat-ask-thread`: ask a follow-up in an open thread.
- `chat-new`: start an empty thread with `新對話` in the 對話 list.
- `chat-list`: the new thread appears at the top of the list under 今天.
- `chat-image`: attach an image and see its routes in the Settings order, move 本機模型 to the top in 設定 and see the routes follow, tick routes and see the notice name only the ticked ones, and get an answer that quotes the image's text.

## How to get to it (user POV)

- The composer on 今天 (textbox `跟 Sai 說說…`, send button `↑`).
- Sidebar `對話`, then `新對話`, then the composer `問 Sai…` at the bottom of the thread.
- An existing thread in the 對話 list.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline, scenario `1m` (40 seeded threads).

- **Ask from 今天.** `page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill(q)`, then `page.getByRole('button', { name: '↑' }).click()`.
- **See the thread.** `page.getByRole('region', { name: '對話內容' })` holds a heading named `q` and the text of the mock reply; the breadcrumb shows `對話`.
- **Orb.** Before sending, the orb (`.v84r`, attribute `data-orb`) is `idle`. A MutationObserver records its changes: it must pass `think`, then `answer`, and end on `idle`. `meta.json` keeps the sequence under `orb`.
- **Stored.** `api('/v1/conversations?limit=500')` count grows by one; the thread whose title starts with `q` has both texts in `api('/v1/conversations/<id>/messages')`.
- **Proof.** `node .claude/skills/verify/scripts/drive.mjs chat` does all of the above and prints `PASS chat`.
- **Stream.** In 對話, `新對話`, ask from `問 Sai…` with `送出`. The status line says `正在檔案庫裡找相關的內容…` or `找到 N 段可以參考的內容，正在寫回答…` with the seconds so far, then the mock reply arrives in pieces and the whole reply stays. A second question is stopped with `停止` after the first piece: no error line, the stored assistant message is only the piece that arrived and is marked stopped, and a third question still gets the whole reply. The stopped answer shows the badge `已停止`, and its `詳細` does not say `模型自己的知識，沒有引用來源`, which the first answer's `詳細` does; the first question sits at least 16 px under the thread header; the newest answer has the group `這個回答有用嗎？` with the buttons `有用` and `沒用`; the 對話 list row shows today's time. A fourth question, `MOCK 步驟`, gets a reply with a numbered list and a bulleted list (the fake model's `MOCK_STEPS`), and their computed markers are `decimal` and `disc`. A fifth question, `MOCK 引用 行銷 設計 資料`, gets a reply that cites two retrieved sources, the later one first (`MOCK_CITED`); the 來源 list under it has one row per source, labelled by its `[n]`, and no list marker (computed `none`). `drive.mjs chat-stream` does this. The event frames are in that journey's `meta.json` under `sse`.

- **Image.** In 對話, `新對話`, then the composer's `加入檔案和工具` menu (`data-testid="composer-plus"`), menu item `新增檔案或相片`, and a PNG through the file chooser. The journey first saves a fake Groq key and the built-in order. The group `附件會送到哪裡` has one checkbox per route, in the order 設定 shows: `同意送到 Groq · qwen/qwen3.8-27b（127.0.0.1） · 要交給本機的模型`, then `同意送到 qwen2.5:7b（本機）（127.0.0.1） · 要交給本機的模型`. In 設定, `編輯 qwen2.5:7b（本機）` and `上移` until it is first; a new attachment then lists the local route first. The notice names only the ticked routes: with only the Groq fallback checked it says `會送到 Groq · qwen/qwen3.8-27b（127.0.0.1）`; then check the local route, uncheck the fallback, ask `圖上寫什麼`, press `送出`. For an image, the fake model returns the vision JSON with `MOCK 圖上文字：總額 NT$ 1,280`, and a chat prompt that carries that text gets a reply quoting it and citing its `[S#]`. The thread shows `由 qwen2.5:7b（本機） 辨識`, the reply and the mark `來源 1：<file> · 模型文字辨識`; the stored messages hold the text. `drive.mjs chat-image` does this.
- **Growth note once.** Launch with `VERIFY_GROW=1`: the run's `config/sai.yaml` turns conversation growth on, and the fake model answers the extraction of a turn that says `MOCK 長出 <name>` with that concept. The journey asks two such turns from 今天. After the first, the line under the sidebar orb (`#pstat`) reads `新長出的概念到星圖上了`; opening `星圖` clears it. After the second it stays clear, because the note shows once per page load. It waits for both `grow` endings on `/v1/events?stream=jobs` before checking. `drive.mjs grow-note` does this.
- **Fallback past the subscription.** Launch with `VERIFY_CODEX=1 VERIFY_CODEX_FAIL=1`. The journey puts the ChatGPT subscription first, before 本機模型, and asks twice from 今天. The first answer's `詳細` carries the note `ChatGPT 訂閱 額度用完，改用 <local model>`. The second turn skips the cooling subscription, so retrieval gets the smaller model's budget, and its note ends `這次讀的檔案庫內容比平常少`. `drive.mjs route-fallback` does this.

## Gotchas

- `?limit=` defaults to 50; with larger scenarios the new thread may not be in a short list. The script asks for 500.
- The answer shows 背景工作尚未完成… for a moment after the reply; wait for the reply text, not for that line to go away.
- The vision route exists only because launch copies `scripts/vision-models.yaml` (local and Groq read images; launch points `GROQ_BASE_URL` at the fake model) into the run's `config/`; the e2e suite does not, so its runtime has no vision route.
- `chat-ask-thread` and `chat-new` have no journey in `drive.mjs` yet; drive them by hand from this file and add one when they matter.
