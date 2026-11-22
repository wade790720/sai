import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// The star map keeps each name one screen size by scaling its font with --ik (1 / zoom), and the name declutter
// measures the names in the same task that sets --ik. With reduced motion a name must take its new size at once:
// a transition on font-size left it at the old size, so the declutter hid too few names and they overlapped (SAI-503).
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
