# Settings keys

設定 lists what leaves the user's computer and lets them paste or remove API keys. Saving a key stores it for this Sai only; removing it brings the paste box back.

## Sub-features

- `settings-engines`: one row per model provider (cloud, local, subscription; not the mock), exactly one marked 可用.
- `settings-add-provider`: `+ 新增供應商` opens on Groq; Qwen sits last before 自訂.
- `settings-key-save`: paste a Tavily key and `儲存`; a remove button appears.
- `settings-key-remove`: `移除 Tavily 金鑰`; the paste box returns.

## How to get to it (user POV)

- Sidebar `設定`, region `哪些東西會離開你的電腦`.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline.

- **Engines.** After `side.getByRole('button', { name: '設定' }).click()`, `.sai-chain__row` has as many rows as `api('/v1/providers')` lists with kind `cloud`, `local` or `subscription` (id not `mock`). In `[data-testid="provider-status"]`, one says `可用`; the rest say 未設定金鑰, 停用 or 尚未檢查.
- **Add provider.** Click `+ 新增供應商`; in `getByRole('dialog', { name: '新增供應商' })` the combobox `服務商` reads `Groq`. Opened, its last option is 自訂. Escape closes the list, `關閉` the dialog.
- **Save.** In `getByRole('region', { name: '哪些東西會離開你的電腦' })` fill `getByRole('textbox', { name: '貼上你的 Tavily API 金鑰' })` with `tvly-verify-not-a-real-key-0000`, click `儲存` (exact).
- **Stored.** `getByRole('button', { name: '移除 Tavily 金鑰' })` is visible within 20 s; `api('/v1/providers/keys')` lists Tavily as set without showing the value.
- **Remove.** Click it; it disappears and the paste box is back.

## Gotchas

- Use only the made-up key above. Never paste a real key into a verify run.
- The key is written under the scratch `SAI_ROOT`; cleanup deletes it.
