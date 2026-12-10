# About you

關於你 shows what Sai knows about the user. In the tab `你認識的你` the user writes their own note, which saves as they type and is still there after a reload.

## Sub-features

- `about-note`: type in the note editor; status `已儲存`; text survives reload.

## How to get to it (user POV)

- Sidebar `關於你`, then the tab `你認識的你`.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline.

- **Open.** `side.getByRole('button', { name: '關於你' }).click()`, then `page.getByRole('tab', { name: '你認識的你' }).click()`.
- **Write.** Click `getByRole('textbox', { name: '你認識的你' })`, start `page.waitForResponse` for `PUT /v1/about-you/note` ok, `page.keyboard.type(note)`.
- **Saved.** `getByRole('tabpanel', { name: '你認識的你' }).getByRole('status')` reads `已儲存`.
- **Persisted.** `page.reload()`, open the tab again; the textbox contains `note`.

## Gotchas

- Type with the keyboard after clicking the editor, as `ui/e2e/smoke.spec.ts` does; that path is the one known to fire the save.
- Wait for the PUT before reloading, or the reload races the save.
