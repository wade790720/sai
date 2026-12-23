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

test('沒有個人脈絡時，「你」這一側的兩行字在任何縮放都不重疊', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.route('**/v1/claims?*', (route) => route.fulfill({ json: { ok: true, claims: [] }, headers: { 'access-control-allow-origin': '*' } }))
  await page.goto('/?view=knowledge')
  await expect(page.locator('#map .ystart')).toBeAttached({ timeout: 30_000 })
  const gaps = await page.locator('#map').evaluate((map: SVGSVGElement) => {
    const ik = +(map.style.getPropertyValue('--ik') || 1)
    return [0.5, 1, 2].map((zoom) => {
      map.style.setProperty('--ik', String(ik * zoom))
      const gap = map.querySelector('.ystart')!.getBoundingClientRect().top - map.querySelector('.yempty')!.getBoundingClientRect().bottom
      map.style.setProperty('--ik', String(ik))
      return gap
    })
  })
  for (const gap of gaps) expect(gap).toBeGreaterThanOrEqual(0)
})

test('視窗 768 寬時，星圖看得到，輸入框可以打字並送出', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.setViewportSize({ width: 768, height: 1024 })
  await page.goto('/?view=knowledge')
  const map = page.locator('#map'), box = page.locator('#composer .cbox'), panel = page.locator('#mapside')
  await expect(map.locator('.dist .dl').first()).toBeAttached({ timeout: 30_000 })
  const [m, b, p] = [await map.boundingBox(), await box.boundingBox(), await panel.boundingBox()]
  expect(m!.width).toBeGreaterThanOrEqual(300)
  expect(m!.height).toBeGreaterThanOrEqual(300)
  expect(p!.width).toBeGreaterThanOrEqual(300)
  // The composer lies on the map, not on the panel under it.
  expect(b!.y + b!.height).toBeLessThanOrEqual(p!.y)
  const field = await page.locator('#cin').boundingBox()
  await page.mouse.click(field!.x + field!.width / 2, field!.y + field!.height / 2)
  await page.keyboard.type('從星圖問一句')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('region', { name: '對話內容' }).getByRole('heading', { name: '從星圖問一句' })).toBeVisible({ timeout: 30_000 })
})

// A side panel under the map leaves it 293px high here, and a region then shows 1 or 2 of its concept names.
test('視窗 960×540 時，每個區域頁都至少看得到 4 個概念名稱', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.setViewportSize({ width: 960, height: 540 })
  await page.goto('/?view=knowledge')
  const regions = page.locator('#map .dist:not(.you)')
  await expect(regions.first()).toBeAttached({ timeout: 30_000 })
  for (const id of await regions.evaluateAll((all) => all.map((e) => (e as SVGElement).dataset.id))) {
    await page.goto(`/?go=${encodeURIComponent(`district:${id}`)}`)
    await expect(page.locator('#stage.lv-district #map .dist.foc .top').first()).toBeAttached({ timeout: 30_000 })
    await expect.poll(() => page.locator('#map .dist.foc .top .tlb').evaluateAll((names) =>
      names.filter((e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true })).length), { message: id }).toBeGreaterThanOrEqual(4)
  }
})
