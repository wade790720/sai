import fs from 'node:fs'
import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// Baseline screenshots of every screen, in both themes, with no data and with 3 months of data: the sidebar pages,
// the 所有畫面 overlay and the screens reached from it or from a page, plus the shared-component showcase.
// Linux only (playwright.config.ts): the images are rendered on sai-wsl. Update them there as ghrunner (ui/README.md).

const PAGES = [['today', '今天'], ['chats', '對話'], ['library', '檔案庫'], ['review', '週回顧'], ['about', '關於你'], ['map', '星圖'], ['settings', '設定']] as const
const VOLUMES = { empty: process.env.E2E_SCREENS_EMPTY!, heavy: process.env.E2E_SCREENS_HEAVY! }
// The fixtures' as-of time; the screen runtimes' clock starts there too (playwright.config.ts).
const NOW = new Date('2026-11-01T09:00:00+08:00')

const side = (page: Page) => page.getByRole('complementary').first().getByRole('navigation')
const crumbs = (page: Page) => page.getByRole('navigation', { name: '目前位置與導覽路徑' })
const index = (page: Page) => page.locator('#v84index')
// A long screen is shot longer: the window grows until the screen's own scroll box shows all of it, up to three windows
// (2700 px; 檔案庫 and 新進來源 go on with rows of the same shape). The sidebar timeline, the conversation list and
// the star map's side list stay cut at the fold.
const LONG = '#docView .grid, #topicView .grid, .v84r-panelbody, .sn-rv, #v84indexList'
const measure = (page: Page) => page.locator(LONG).evaluateAll((els) => Math.max(0, ...els
  .filter((el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
  .map((el) => el.scrollHeight - el.clientHeight)))
// Masked: the spinner turns through an SVG animation in its mask, which disabling CSS animations does not stop.
// A busy runner takes seconds per screenshot, and a match needs two in a row, so wait longer than the default 5 s.
// A PNG keeps its height in bytes 20-23 of the IHDR chunk.
const baselineHeight = (name: string) => {
  const file = test.info().snapshotPath(name, { kind: 'screenshot' })
  return fs.existsSync(file) ? fs.readFileSync(file).readUInt32BE(20) : undefined
}

async function shot(page: Page, name: string) {
  // A view fades in and its data arrives after the heading. With a baseline, wait until the screen reaches the
  // baseline's height (a slow runner cannot shoot it short); without one, until two readings agree.
  const want = baselineHeight(name)
  const tall = async () => Math.min(2700, 900 + (await measure(page)))
  let height = -1
  if (want !== undefined) await expect.poll(async () => (height = await tall()), { intervals: [700], timeout: 20_000 }).toBe(want).catch(() => {})
  else await expect.poll(async () => height === (height = await tall()), { intervals: [700], timeout: 20_000 }).toBe(true)
  // 最近造訪 updates once the shown page is committed to history, a moment after the view settles.
  await expect(page.locator('#v84recent[data-sync-pending="true"]')).toHaveCount(0, { timeout: 20_000 })
  if (height > 900) await page.setViewportSize({ width: 1440, height })
  await page.evaluate(() => document.fonts.ready)
  await expect.soft(page).toHaveScreenshot(name, { mask: [page.locator('.d-loading')], timeout: 30_000 })
  if (height > 900) await page.setViewportSize({ width: 1440, height: 900 })
}

// The star map and the orb draw on a canvas every frame; with reduced motion they hold still.
test.use({ reducedMotion: 'reduce' })

test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(NOW)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
})

async function start(page: Page, url: string, theme: string) {
  test.setTimeout(300_000)
  await skipFirstRun(page)
  await page.addInitScript((t) => localStorage.setItem('sai-theme', t), theme)
  await page.goto(url)
  // The screen servers start cold: the first load waits for vite to transform every module.
  await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', '今天'], { timeout: 120_000 })
  await mapRead(page)
  await expect(page.locator('[data-theme]').first()).toHaveAttribute('data-theme', theme)
}

// Data that lands restarts the map, and a restart redraws it and empties 最近造訪 and the ←/→ history. On a busy runner
// it lands after the next steps have moved on, so wait until the workspace has read it (data-map leaves 'loading').
const mapRead = (page: Page) => expect(page.locator('.v84-workspace')).toHaveAttribute('data-map', /^(current|held)$/, { timeout: 60_000 })

/** Opens 所有畫面 and the entry whose route starts with `route`. */
async function viaIndex(page: Page, route: string) {
  await page.locator('#v84indexOpen').click()
  await index(page).locator(`[data-v84nav^="${route}"]`).click()
  await expect(index(page)).not.toHaveClass(/\bon\b/)
}

for (const [volume, url] of Object.entries(VOLUMES)) {
  for (const theme of ['dark', 'light']) {
    test(`畫面 ${volume} ${theme}`, async ({ page }) => {
      await start(page, url, theme)
      // 週回顧 is in the sidebar only once there is something to look back on.
      for (const [id, name] of PAGES.filter(([id]) => volume !== 'empty' || id !== 'review')) {
        // A click during the 星圖 zoom is dropped, so click again until the breadcrumb follows.
        await expect(async () => {
          await side(page).getByRole('button', { name: new RegExp(`^${name}`) }).click()
          await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', name], { timeout: 2_000 })
        }).toPass({ timeout: 20_000 })
        if (id === 'library') {
          // 檔案庫 shows its first-visit tip 0.7 s after it opens, over this page or the next one: close it first.
          const tip = page.locator('#hint')
          await expect(tip).toHaveClass(/\bon\b/)
          await tip.getByRole('button', { name: '知道了' }).click()
          await expect(tip).not.toHaveClass(/\bon\b/)
        }
        await shot(page, `${id}-${volume}-${theme}.png`)
      }
    })

    test(`所有畫面 ${volume} ${theme}`, async ({ page }) => {
      await start(page, url, theme)
      await page.locator('#v84indexOpen').click()
      await expect(index(page)).toHaveClass(/\bon\b/)
      await shot(page, `index-${volume}-${theme}.png`)
      await page.keyboard.press('Escape')

      await viaIndex(page, 'doc:intake')
      await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', '檔案庫', '新進來源'])
      await shot(page, `intake-${volume}-${theme}.png`)

      await viaIndex(page, 'doc:reorg')
      await expect(page.getByRole('heading', { name: 'Sai 的整理提議', level: 1 })).toBeVisible()
      // The consent card asks the runtime what it would send; on a busy runner 正在確認 holds still long enough to be shot.
      await expect(page.getByText(/^正在確認要送出什麼/)).toHaveCount(0, { timeout: 20_000 })
      await shot(page, `reorg-${volume}-${theme}.png`)

      await viaIndex(page, 'panel:review')
      await expect(page.getByRole('heading', { name: '審查推測' })).toBeVisible()
      await shot(page, `pending-${volume}-${theme}.png`)
      await page.getByRole('button', { name: '關閉', exact: true }).click()
      await expect(page.getByRole('heading', { name: '審查推測' })).toHaveCount(0)

      await viaIndex(page, 'tour:first')
      const tour = page.getByRole('dialog').filter({ has: page.getByRole('heading', { name: 'Sai 是什麼' }) })
      await expect(tour).toBeVisible()
      await shot(page, `tour-${volume}-${theme}.png`)
      await page.keyboard.press('Escape')
      await expect(tour).toHaveCount(0)
      // Closing the tour reads the map data again.
      await mapRead(page)

      // With no data there is no 區域, 概念 or conversation: those routes fall back to 星圖 and 對話, shot above.
      if (volume === 'empty') return
      await viaIndex(page, 'district:')
      await expect(crumbs(page).getByRole('button')).toHaveCount(3)
      await shot(page, `district-${volume}-${theme}.png`)

      // The first concept of the 區域 opens its concept page (a refined document's entry would open the 檔案庫 instead).
      // A click during the 區域 zoom is dropped, as on 星圖 above.
      const concept = page.locator('#topicView h1')
      await expect(async () => {
        if (!(await concept.isVisible())) await page.locator('#mapside [data-t^="rc_cand_"]').first().click({ timeout: 2_000 })
        await expect(concept).toBeVisible({ timeout: 2_000 })
      }).toPass({ timeout: 20_000 })
      await shot(page, `topic-${volume}-${theme}.png`)

      await side(page).getByRole('button', { name: /^對話/ }).click()
      await page.getByText('關於設計的討論 149', { exact: true }).click()
      await expect(page.getByRole('region', { name: '對話內容' })).toContainText('關於設計的討論 149')
      await shot(page, `chat-${volume}-${theme}.png`)
    })
  }
}

for (const theme of ['dark', 'light']) {
  test(`共用元件展示頁 ${theme}`, async ({ page }) => {
    // The flow server runs in developer mode, the only mode that serves the showcase.
    await page.goto('/?view=components')
    const showcase = page.getByTestId('component-showcase')
    await expect(showcase).toBeVisible({ timeout: 60_000 })
    if (theme === 'light') await page.getByTestId('showcase-theme').click()
    await expect(showcase).toHaveAttribute('data-theme', theme)
    // The page scrolls inside its own box, so a full-page shot would stop at the fold: make the window as tall as the page.
    await page.setViewportSize({ width: 1440, height: await showcase.evaluate((el) => el.scrollHeight) })
    await shot(page, `showcase-${theme}.png`)
  })
}
