// The library-proposals journey: an imported source with no region is organised, shows in the region Sai picked and on 週回顧, and 移出 takes it out.
import { expect, importFile } from './_page.mjs'

export const LIBRARY_PROPOSALS = {
  async 'library-proposals'({ page, side, crumbs, goto, proof, meta, api }) {
    // SAI-681: organise places 未歸屬 sources in existing regions; the weekly review lists them with 移出.
    // No first run was finished here, so there is no standing grant: the import stays 未歸屬 and the run asks for consent.
    await goto()
    await side.getByRole('button', { name: '檔案庫' }).click()
    const name = `verify 整理 ${Date.now()}`
    await importFile(page, { name: `${name}.txt`, mimeType: 'text/plain', buffer: Buffer.from(`${name}：要整理的一份原件。`) })
    await expect(page.getByTestId('v85-lib-unplaced').getByRole('button', { name: new RegExp(`^${name}`) })).toBeVisible({ timeout: 30_000 })
    await side.getByRole('button', { name: /^所有畫面/ }).click()
    await page.locator('#v84index').getByRole('button', { name: /^整理提議/ }).click()
    await expect(page.getByRole('heading', { name: 'Sai 的整理提議', level: 1 })).toBeVisible()
    await page.getByRole('checkbox', { name: '我同意把上面寫的內容送給模型' }).check()
    await proof('consent')
    const done = page.waitForResponse(async (r) => /^\/v1\/library\/jobs\/[^/]+$/.test(new URL(r.url()).pathname) && (await r.json()).job?.state === 'SUCCEEDED', { timeout: 60_000 })
    await page.getByRole('button', { name: '送出並取得提議' }).click()
    await done
    const [placed] = (await api('/v1/reviews/weekly')).body?.placed ?? []
    if (placed?.title !== name) throw new Error(`the weekly review lists ${placed?.title ?? 'no source'} as placed, expected ${name}`)
    await side.getByRole('button', { name: '檔案庫' }).click()
    await page.getByRole('button', { name: placed.region_name, exact: true }).click()
    await expect(crumbs.getByRole('button', { name: placed.region_name })).toBeVisible({ timeout: 30_000 })
    const source = page.getByRole('main').getByRole('button', { name: new RegExp(`^${placed.title}`) })
    await expect(source).toBeVisible({ timeout: 30_000 })
    // The region page may redraw the row meanwhile, and the scroll does not look it up again.
    await expect(() => source.scrollIntoViewIfNeeded()).toPass({ timeout: 30_000 })
    await proof('library-region', { themes: true })
    // 週回顧 opens the newest ended week the first time and the current week, where the placement is, from then on.
    await side.getByRole('button', { name: '週回顧' }).click()
    await expect(page.getByRole('button', { name: '下一週 →' })).toBeVisible({ timeout: 30_000 })
    await goto()
    await side.getByRole('button', { name: '週回顧' }).click()
    const row = page.locator(`[data-testid="wk-placed"][data-source-id="${placed.source_id}"]`)
    await expect(row).toContainText(`：放進「${placed.region_name}」`, { timeout: 30_000 })
    await proof('weekly-placed', { themes: true })
    await row.getByRole('button', { name: '移出', exact: true }).click()
    await expect(row).toHaveCount(0, { timeout: 30_000 })
    await expect(page.getByText(/^正在讀/)).toHaveCount(0, { timeout: 30_000 })
    const after = (await api('/v1/reviews/weekly')).body?.placed ?? []
    if (after.some((p) => p.source_id === placed.source_id)) throw new Error('移出 left the placement active')
    await proof('weekly-moved-out')
    meta({ placed })
  },
}
