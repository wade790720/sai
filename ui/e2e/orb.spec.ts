import { expect, test } from '@playwright/test'
import { MOCK_REPLY } from './fakeModel.mjs'
import { skipFirstRun } from './firstRun'

test('送出後 orb 經過思考中、回答中，再回到原本的狀態', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  const root = page.locator('.v84r')
  // 今天 lists the fixture's proposals and counts them seen after a second; read the orb once it has settled.
  await expect(root).toHaveAttribute('data-orb', 'idle', { timeout: 30_000 })
  const before = await root.getAttribute('data-orb')

  await page.evaluate(() => {
    const w = window as unknown as { orbSeen: string[] }
    w.orbSeen = []
    const el = document.querySelector('.v84r')!
    new MutationObserver(() => w.orbSeen.push(el.getAttribute('data-orb') ?? '')).observe(el, { attributes: true, attributeFilter: ['data-orb'] })
  })
  await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill('E2E orb 的問題')
  await page.getByRole('button', { name: '送出（Enter）' }).click()

  const thread = page.getByRole('region', { name: '對話內容' })
  await expect(thread.getByText(MOCK_REPLY).first()).toBeVisible({ timeout: 30_000 })
  await expect(root).toHaveAttribute('data-orb', before!, { timeout: 10_000 })
  const seen = await page.evaluate(() => (window as unknown as { orbSeen: string[] }).orbSeen)
  expect(seen).toContain('think')
  expect(seen).toContain('answer')
  expect(seen.indexOf('think')).toBeLessThan(seen.indexOf('answer'))
  expect(seen.at(-1)).toBe(before)
})
