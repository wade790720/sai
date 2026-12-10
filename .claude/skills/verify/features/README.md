# Sai verification map

The maintained list of user-facing Sai journeys and how to prove each one. Read this index, then the feature file.

## Baseline preconditions

- A run launched with `scripts/launch.mjs` (scenario `1m` unless the feature says otherwise) and `scripts/doctor.mjs` PASS.
- The page is opened with `openSai()` from `scripts/_page.mjs`: Edge, 1440×900, `sai.ui.locale=zh-TW`, `GET /v1/first-run` answered `needed:false`, landing on `Sai / 今天`.
- Fixture names come from `scripts/ui_fixtures.py` at seed 300 and are the same every run (for example the source `行銷retention 0007 文章` and the claim `這是第 0 份來源的第 0 段（甲）`).
- Never drive the Owner's Sai on `:8787` / `:5173`.

## Driving conventions

- Start from the baseline unless a file lists other preconditions.
- Labels are zh-TW. With `locale: 'en'` the labels change; the selectors here assume zh-TW.
- Prefer role + accessible name; use `data-testid` (`v85-*`) only where the file names one.
- Each mutation is checked twice: once on screen, once through `api()` or after `page.reload()`.
- Mutations stay in the scratch `SAI_ROOT`, which cleanup deletes. Evidence stays.

## Proof and skip reporting

- One `proof()` per step: before, action, result.
- `meta()` records the feature ID, the entry point used and the side-effect check result.
- An entry point you could not reach is reported as a failure with the missing precondition. Another entry point does not stand in for it.

## Features

- [Chat](./chat.md): ask Sai from 今天 or 對話, see the answer, find the stored thread. Driven by `scripts/drive-chat.mjs`.
- [Library](./library.md): import a file, refine a source, review a claim, accept a reorganize proposal in 檔案庫.
- [Navigation](./navigation.md): sidebar, breadcrumb, 所有畫面 index, theme toggle.
- [About you](./about-you.md): write a note in 關於你 that survives a reload.
- [Settings keys](./settings-keys.md): save and remove a search API key in 設定 without any outbound call.
