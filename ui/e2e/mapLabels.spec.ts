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

// The browser drags selected text in place of the map. A drag that ended above the map left names selected, and Ctrl+A selects them too.
for (const [view, root, layer, start] of [['star', '#map', '#world', 0.1], ['terrain', '#terrain', '#terrain .tin', 0.9]] as const) test(`連續拖曳兩次，第二次也完整移動（${view}）`, async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/?view=knowledge')
  await expect(page.locator('#map .dist .dl').first()).toBeAttached({ timeout: 30_000 })
  await page.locator(`#mapside [data-vm="${view}"]`).click()
  await expect(page.locator(`${root} text`).first()).toBeAttached()
  await page.waitForTimeout(1_500)
  const at = () => page.locator(layer).evaluate((e) => {
    const m = e instanceof SVGGraphicsElement ? e.getScreenCTM()! : new DOMMatrix(getComputedStyle(e).transform)
    return { x: m.e, y: m.f }
  })
  const drag = async (which: string, from: { x: number; y: number }, to: { x: number; y: number }) => {
    const before = await at()
    await page.mouse.move(from.x, from.y)
    await page.mouse.down()
    await page.mouse.move(to.x, to.y, { steps: 10 })
    await page.mouse.up()
    const after = await at()
    expect(Math.abs(after.x - before.x - (to.x - from.x)), `${which} drag, x`).toBeLessThan(2)
    expect(Math.abs(after.y - before.y - (to.y - from.y)), `${which} drag, y`).toBeLessThan(2)
  }
  const map = (await page.locator(root).boundingBox())!, above = (await page.locator('#ladder').boundingBox())!
  const top = (across: number) => ({ x: Math.round(map.x + map.width * across), y: Math.round(map.y + map.height * 0.1) })
  const end = { x: Math.round(above.x + above.width / 2), y: Math.round(above.y + above.height / 2) }
  await drag('first', top(start), end)
  // The second press lands on a name, a selected one if there is any.
  const name = await page.locator(root).evaluate((svg) => {
    const sel = getSelection()!
    const names = [...svg.querySelectorAll('text')].filter((t) => t.textContent!.trim()).map((t) => {
      const r = t.getBoundingClientRect()
      return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), selected: !sel.isCollapsed && sel.containsNode(t, true) }
    }).filter((p) => svg.contains(document.elementFromPoint(p.x, p.y)))
    return names.find((p) => p.selected) ?? names[0]
  })
  await drag('second', name, { x: name.x + 100, y: name.y + 60 })
  await page.keyboard.press('Control+a')
  await drag('after Ctrl+A, the', top(0.5), { x: top(0.5).x + 100, y: top(0.5).y + 60 })
})
