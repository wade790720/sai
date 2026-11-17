import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// SETTINGS-ENGINES-V4-001: one row per provider in the model chain, each with an unset status word.
test('settings lists one engine row per provider', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'zh-TW')
  })
  // Asked before the page loads, not during its burst of requests to the runtime.
  const view = await (await page.request.get(`${process.env.E2E_API}/v1/providers`)).json()
  await page.goto('/?view=settings')
  const expected = (view.providers as { kind: string; id: string }[])
    .filter((p) => p.id !== 'mock' && ['cloud', 'local', 'subscription'].includes(p.kind))

  const rows = page.locator('.sai-chain__row')
  await expect(rows).toHaveCount(expected.length, { timeout: 20_000 })
  // The local row is the MOCK model the e2e runtime answers with (e2e/fakeModel.mjs), so it is the one 可用.
  const pills = rows.locator('[data-testid="provider-status"]')
  await expect(pills.filter({ hasText: /^可用$/ })).toHaveCount(1)
  await expect(pills.filter({ hasText: /未設定金鑰|停用|尚未檢查/ })).toHaveCount(expected.length - 1)
})
