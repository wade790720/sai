import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// SETTINGS-ENGINES-V4-001: one card per cloud provider, with the unset status words.
test('settings lists one engine card per provider', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'zh-TW')
  })
  await page.goto('/?view=settings')

  const api = process.env.E2E_API ?? 'http://127.0.0.1:8795'
  const view = await (await page.request.get(`${api}/v1/providers`)).json()
  const expected = (view.providers as { kind: string; id: string }[])
    .filter((p) => p.id !== 'mock' && (p.kind === 'cloud' || p.kind === 'local'))

  const cards = page.locator('.sai-engine-card')
  await expect(cards).toHaveCount(expected.length, { timeout: 20_000 })
  const count = await cards.count()
  for (let i = 0; i < count; i++) {
    await expect(cards.nth(i).locator('.sai-engines__pill')).toHaveText(/尚未連接|尚未檢查/)
  }
})
