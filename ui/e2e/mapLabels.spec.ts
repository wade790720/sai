import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// SAI-503: with reduced motion a name must take its --ik font size at once. A font-size transition left the
// declutter measuring the old sizes, so it hid too few names and they overlapped.
test.use({ reducedMotion: 'reduce' })

test('減少動態時，星圖名稱的大小立刻跟著縮放', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/?view=knowledge')
  await expect(page.getByRole('navigation', { name: '目前位置與導覽路徑' })).toContainText('星圖', { timeout: 30_000 })
  await expect(page.locator('.v84r.rm #map .dist .dl').first()).toBeAttached()
  const size = await page.locator('#map').evaluate((map: SVGSVGElement) => {
    const name = map.querySelector('.dist .dl')!
    const ik = +(map.style.getPropertyValue('--ik') || 1)
    const before = parseFloat(getComputedStyle(name).fontSize)
    map.style.setProperty('--ik', String(ik * 2))
    const after = parseFloat(getComputedStyle(name).fontSize)
    map.style.setProperty('--ik', String(ik))
    return { before, after }
  })
  expect(size.after).toBeCloseTo(size.before * 2, 1)
})
