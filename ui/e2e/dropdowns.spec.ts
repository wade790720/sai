import { expect, test, type Locator, type Page } from '@playwright/test'
import { setFirstRun, skipFirstRun } from './firstRun'

// Every dropdown is a themed list, not the OS-drawn <select> popup, and its
// open list is inside the viewport and on top of everything over its whole area.
// A list with the shared look is drawn inside the workspace and follows its theme (light or dark);
// a list with the look from before the shared controls is drawn on <body> and is always dark.
// `npm run test:e2e` starts the isolated runtime and its test data (playwright.config.ts).
// E2E_SHOTS, when set, is a folder for a screenshot of each open list.

const SHOTS = process.env.E2E_SHOTS

test.beforeEach(async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'en')
  })
})

/** The open list next to `trigger`: its aria-controls, else the one listbox or menu on the page. */
async function listOf(page: Page, trigger: Locator): Promise<Locator> {
  const id = await trigger.getAttribute('aria-controls')
  return id ? page.locator(`[id="${id}"]`) : page.locator('[role="listbox"], [role="menu"]').first()
}

/** Open the list and check it: themed, inside the viewport, topmost at its top, middle and bottom. */
async function openAndCheck(page: Page, trigger: Locator, shot?: string): Promise<Locator> {
  // The control holds no native <select> any more.
  expect(await trigger.evaluate((el) => el.tagName)).not.toBe('SELECT')
  expect(await trigger.evaluate((el) => (el.closest('.sai-picker, .sn-hl-pick') ?? el.parentElement!).querySelectorAll('select').length)).toBe(0)
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  const list = await listOf(page, trigger)
  await expect(list).toBeVisible()
  await page.waitForTimeout(250) // the open animation
  const report = await list.evaluate((el) => {
    // Themed: the first opaque background around the list has the theme's lightness.
    let bg = 'rgba(0, 0, 0, 0)'
    for (let n: Element | null = el; n && /rgba\(.*, 0\)|transparent/.test(bg); n = n.parentElement) bg = getComputedStyle(n).backgroundColor
    const [r, g, b] = (bg.match(/[\d.]+/g) ?? ['255', '255', '255']).map(Number)
    const pop = (el.closest('.sai-picker__pop, .p-panel, .sn-chat-menu, .sai-search') ?? el).getBoundingClientRect()
    const box = el.getBoundingClientRect()
    const top = Math.max(box.top, pop.top), bottom = Math.min(box.bottom, pop.bottom)
    const left = Math.max(box.left, 0) + 12, right = Math.min(box.right, innerWidth) - 12
    // The top, middle and bottom rows, plus every 16px between, each at the left, centre and right.
    const ys = [top + 6, (top + bottom) / 2, bottom - 6]
    for (let y = top + 22; y < bottom - 6; y += 16) ys.push(y)
    const points = ys.flatMap((y) => [left, (left + right) / 2, right].map((x) => ({ x, y })))
    return {
      role: el.getAttribute('role'),
      light: el.closest('[data-theme]')?.getAttribute('data-theme') === 'light',
      luminance: (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255,
      pop: { left: pop.left, top: pop.top, right: pop.right, bottom: pop.bottom },
      viewport: { w: innerWidth, h: innerHeight },
      hits: points.map(({ x, y }) => {
        const hit = document.elementFromPoint(x, y)
        return { x: Math.round(x), y: Math.round(y), inside: !!hit && el.contains(hit), at: hit ? `${hit.tagName}.${hit.className}` : 'none' }
      }),
    }
  })
  expect(['listbox', 'menu']).toContain(report.role)
  if (report.light) expect(report.luminance, 'the open list has the light theme\'s ground').toBeGreaterThan(0.75)
  else expect(report.luminance, 'the open list is dark, not the white OS popup').toBeLessThan(0.25)
  expect(report.pop.left).toBeGreaterThanOrEqual(0)
  expect(report.pop.top).toBeGreaterThanOrEqual(0)
  expect(report.pop.right).toBeLessThanOrEqual(report.viewport.w)
  expect(report.pop.bottom).toBeLessThanOrEqual(report.viewport.h)
  expect(report.hits.filter((h) => !h.inside), 'points of the open list that something else covers').toEqual([])
  if (SHOTS && shot) await page.screenshot({ path: `${SHOTS}/${shot}-${report.viewport.w}x${report.viewport.h}.png` })
  return list
}

const closed = async (trigger: Locator) => expect(trigger).toHaveAttribute('aria-expanded', 'false')

/** ArrowDown (ArrowUp on the last row) + Enter picks the next row. Returns that row's text. */
async function pickNext(page: Page, trigger: Locator, list: Locator): Promise<string> {
  const rows = list.getByRole('option')
  const texts = await rows.allInnerTexts()
  const at = Math.max(0, await rows.evaluateAll((els) => els.findIndex((e) => e.getAttribute('aria-selected') === 'true')))
  const down = at + 1 < texts.length
  const next = texts[down ? at + 1 : at - 1]
  await page.keyboard.press(down ? 'ArrowDown' : 'ArrowUp')
  await page.keyboard.press('Enter')
  await closed(trigger)
  return next.split('\n')[0].trim()
}

/** Escape closes without a change; so does a press outside. */
async function escapeAndOutside(page: Page, trigger: Locator, outside: { x: number; y: number }) {
  const before = await trigger.innerText()
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await page.keyboard.press('Escape')
  await closed(trigger)
  expect(await trigger.innerText()).toBe(before)
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await page.mouse.click(outside.x, outside.y)
  await closed(trigger)
  expect(await trigger.innerText()).toBe(before)
}

/** The whole check for a themed Select. */
async function exercise(page: Page, trigger: Locator, shot: string, outside = { x: 6, y: 6 }, expectShown = true) {
  const list = await openAndCheck(page, trigger, shot)
  const picked = await pickNext(page, trigger, list)
  if (expectShown) await expect(trigger).toContainText(picked)
  await escapeAndOutside(page, trigger, outside)
  return picked
}

/** The workspace opens its settings panel from ?view=settings. */
const openView = (page: Page, view: 'settings') => page.goto(`/?view=${view}`)

for (const viewport of [{ width: 1440, height: 900 }, { width: 1300, height: 850 }]) {
  test.describe(`${viewport.width}x${viewport.height}`, () => {
    test.use({ viewport })
    const corner = { x: viewport.width - 6, y: viewport.height - 6 }

    test('Settings › Development › Editor', async ({ page }) => {
      await openView(page, 'settings')
      const trigger = page.getByRole('combobox', { name: 'Editor' })
      await trigger.scrollIntoViewIfNeeded()
      const before = await trigger.innerText()
      const picked = await exercise(page, trigger, 'settings-editor', corner)
      expect(picked).not.toBe(before)
      expect(await page.evaluate(() => Object.entries(localStorage).find(([k]) => /editor/i.test(k))?.[1])).toBe(picked)
    })

    test('First run: the provider', async ({ page }) => {
      await setFirstRun(page, true)
      await page.goto('/')
      // The provider list is the last of the four steps: tour, 連結社群, 個人脈絡, key.
      await page.getByRole('button', { name: 'Next', exact: true }).click({ timeout: 15_000 })
      await page.getByRole('button', { name: 'Skip', exact: true }).click()
      await page.getByRole('button', { name: 'Skip', exact: true }).click()
      const trigger = page.getByRole('combobox', { name: 'Provider' })
      await expect(trigger).toBeVisible({ timeout: 15_000 })
      await exercise(page, trigger, 'first-run-provider', corner)
    })

    test('Quick search', async ({ page }) => {
      await page.goto('/')
      await page.keyboard.press('Control+k')
      const search = page.getByRole('combobox', { name: /search/i }).last()
      // A word the test data has, so the list holds rows.
      await search.fill('ledger')
      const results = page.locator('#sai-search-results')
      await expect(results.getByRole('option').first()).toBeVisible()
      // Polled: the dialog may still be opening.
      await expect.poll(() => results.evaluate((el) => { const r = el.getBoundingClientRect(); return r.bottom <= innerHeight && el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + 10)) })).toBe(true)
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/quick-search-${viewport.width}x${viewport.height}.png` })
      await page.keyboard.press('Escape')
      await expect(results).toBeHidden()
    })
  })
}
