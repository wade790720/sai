import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

for (const width of [1440, 761, 760, 375]) test(`檔案庫的提示卡不蓋住標題，離開檔案庫就收起（寬 ${width}）`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 })
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  await expect(page.getByRole('navigation', { name: '目前位置與導覽路徑' })).toContainText('今天', { timeout: 30_000 })
  const hint = page.locator('#hint')
  await page.locator('#bLib').click()
  await expect(hint).toHaveClass(/\bon\b/, { timeout: 30_000 })
  const title = (await page.locator('#docView h1').first().boundingBox())!
  const card = (await hint.boundingBox())!
  expect(card.x).toBeGreaterThanOrEqual((await page.locator('#stage').boundingBox())!.x)
  const composer = await page.locator('#composer').boundingBox()
  if (composer && await page.locator('#composer').isVisible()) expect(card.y + card.height <= composer.y || card.x >= composer.x + composer.width).toBe(true)
  expect(card.x >= title.x + title.width || card.y >= title.y + title.height || card.y + card.height <= title.y).toBe(true)
  await page.locator('#bSelf').click()
  // The card closes by itself after 8 seconds, so a longer wait would pass without the fix.
  await expect(hint).not.toHaveClass(/\bon\b/, { timeout: 2_000 })
})

test('提示卡出現前就離開檔案庫，它不會跑到別頁', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  await expect(page.getByRole('navigation', { name: '目前位置與導覽路徑' })).toContainText('今天', { timeout: 30_000 })
  await page.evaluate(() => { document.getElementById('bLib')!.click(); document.getElementById('bSelf')!.click() })
  await page.waitForTimeout(1_500)
  await expect(page.locator('#hint')).not.toHaveClass(/\bon\b/)
})
