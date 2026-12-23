# Sai verification map

This page lists the user-facing Sai journeys and how to prove each one. Read this index, then the feature file.

## Baseline preconditions

- A run launched with `scripts/launch.mjs` (scenario `1m` unless the feature says otherwise) and `scripts/doctor.mjs` PASS.
- Each journey gets a fresh page from `openPage()` in `scripts/_page.mjs`: Edge, 1440×900, `sai.ui.locale=zh-TW`, `GET /v1/first-run` answered `needed:false`, landing on `今天`.
- Fixture names come from `scripts/ui_fixtures.py` at seed 300 and are the same every run (for example the source `行銷retention 0007` and the claim `這是第 0 份來源的第 0 段（甲）`).
- Never drive the Owner's Sai on `:8787` / `:5173`.

## Driving conventions

- Start from the baseline unless a file lists other preconditions.
- Labels are zh-TW. With `locale: 'en'` the labels change; the selectors here assume zh-TW.
- Prefer role + accessible name; use `data-testid` (`v85-*`) only where the file names one.
- Each mutation is checked twice: once on screen, once through `api()` or after `page.reload()`.
- Mutations stay in the scratch `SAI_ROOT`. The next journey starts from the launch files again, and cleanup deletes the folder. Evidence stays.

## Proof and skip reporting

- One `proof()` per step: before, action, result.
- `meta()` records the feature ID, the entry point used and the side-effect check result.
- An entry point you could not reach is reported as a failure with the missing precondition. Another entry point does not stand in for it.

## Features

The journey names in brackets are the arguments to `scripts/drive.mjs`; with no argument it runs all of them that the launch can run. `scripts/verify-all.mjs` runs every one.

- First run (`first-run`): the four-step tour on an empty first visit, walked with 下一步 and 略過. No feature file; the steps are in `drive.mjs`.
- [Chat](./chat.md) (`chat`, `chat-stream`, `chat-image`, `route-fallback`, `grow-note`): ask Sai from 今天 or 對話, see the answer and the orb's 思考中 and 回答中, find the stored thread; while a streamed reply is awaited, the status line says what Sai is doing and counts the seconds, then pieces come, and 停止 keeps a partial answer; attach an image, approve its route, and see the answer quote the image text; with the subscription failing, see the line that names the model that answered instead; with conversation growth on, see the star map note once for two growing turns.
- [Library](./library.md) (`library-import`, `library-reimport`, `library-image`, `library-scan`, `library-refine`, `library-proposals`, `library-claims`, `library-layout`, `essence-fallback`): import a file, read an image's or a scanned PDF's text, refine a source, review a claim, let organise place a 未歸屬 source and move it out on 週回顧.
- [Navigation](./navigation.md) (`theme`, `navigation`): sidebar, breadcrumb, 所有畫面 index, theme toggle.
- [About you](./about-you.md) (`about-you`, `style-image`): write a note in 關於你 that survives a reload; a first-person preference typed in chat shows `已採用` and `不對`; an imported style image shows its thumbnail, folder title and import line.
- [Settings keys](./settings-keys.md) (`settings-keys`, `subscription-order`): one engine row per provider, then save and remove a search API key in 設定 without any outbound call; drag the ChatGPT subscription below 本機模型 and see the next answer come from 本機模型.
- [Star map concept](./starmap.md) (`starmap-concept`): add a concept to a second 區域 from its page; it stays after a reload.
- [Star map labels](./starmap.md#star-map-labels) (`starmap-labels`): no map label on top of another and a side panel that never scrolls sideways, in both drawings at 1440 and 1024, in zh-TW and English.
- [Region labels](./starmap.md#region-labels) (`region-labels`): in every region at 1440 and 1024, in zh-TW and English, no label on top of another, the side panel, the zoom buttons or the composer, and every concept and refined document keeps its name.
- [Quick search](./quick-search.md) (`quick-search`): Ctrl+K, find a stored thread by its title, open it, and leave it with one Back.
- [Screens](./screens.md) (`screens`, `no-clutter`, `type-scale`, `narrow-screens`): every sidebar screen and the index screens in the scenario the run was launched with; the removed help column, hint card, keyboard hint row and other no-value parts stay gone; no text under 12px and section headings larger or bolder than the body text; nothing past the right edge or under the composer at 1440, 1024 and 768.
