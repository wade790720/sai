# Settings keys

設定 lists what leaves the user's computer and lets them paste or remove API keys. Saving a key stores it for this Sai only; removing it brings the paste box back.

## Sub-features

- `settings-key-save`: paste a Tavily key and `儲存`; a remove button appears.
- `settings-key-remove`: `移除 Tavily 金鑰`; the paste box returns.

## How to get to it (user POV)

- Sidebar `設定`, region `哪些東西會離開你的電腦`.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline.

- **Save.** `side.getByRole('button', { name: '設定' }).click()`. In `getByRole('region', { name: '哪些東西會離開你的電腦' })` fill `getByRole('textbox', { name: '貼上你的 Tavily API 金鑰' })` with `tvly-verify-not-a-real-key-0000`, click `儲存` (exact).
- **Stored.** `getByRole('button', { name: '移除 Tavily 金鑰' })` is visible within 20 s; `api('/v1/providers/keys')` lists Tavily as set without showing the value.
- **Remove.** Click it; it disappears and the paste box is back.

## Gotchas

- Use only the made-up key above. Never paste a real key into a verify run.
- The key is written under the scratch `SAI_ROOT`; cleanup deletes it.
