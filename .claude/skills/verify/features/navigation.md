# Navigation

The user moves between screens with the sidebar, sees where they are in the breadcrumb, opens the 所有畫面 index, and switches dark and light themes.

## Sub-features

- `nav-sidebar`: each sidebar entry opens its screen and the breadcrumb reads `Sai / <name>`.
- `nav-index`: `所有畫面` opens the screen index; Escape closes it.
- `nav-theme`: `切換深色/淺色（T）` flips `data-theme` and the change survives a reload.

## How to get to it (user POV)

- Sidebar buttons: 今天, 對話, 檔案庫, 週回顧, 關於你, 星圖, 所有畫面 (key G), 設定.
- The moon button at the top right, or the T key.

## Driving it with Playwright (drive.mjs)

Preconditions: baseline.

- **Sidebar.** For each of `對話`, `檔案庫`, `週回顧`, `關於你`, `星圖`, `設定`, `今天`: `side.getByRole('button', { name: new RegExp('^' + name) }).click()`; `crumbs.getByRole('button')` texts are `['Sai', name]`. Retry the click for up to 20 s, because lazy screens load on first visit.
- **Index.** Click `/^所有畫面/`; `getByRole('button', { name: '關閉畫面索引' })` is visible. `page.keyboard.press('Escape')`; it is hidden and the breadcrumb is back to `Sai / 今天`.
- **Theme.** Read `page.locator('[data-theme]').first()` attribute, click `getByRole('button', { name: '切換深色/淺色（T）' })`; the attribute flips and the computed background colour changes. After `page.reload()` the new theme is still set. Click again to restore.

## Gotchas

- Sidebar names carry badges (`週回顧` shows `NEW`, `R`), so match with `^name`, not exact.
- Lazy screens load on first visit, so a click can land before the screen is ready; that is why the sidebar step retries.
