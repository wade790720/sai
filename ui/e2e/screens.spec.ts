import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// Baseline screenshots of every sidebar page, in both themes, with no data and with 3 months of data,
// plus the shared-component showcase. Linux only (playwright.config.ts): the images are rendered on sai-wsl.
// Update after an intended change, on sai-wsl: npx playwright test --project screens --update-snapshots

const PAGES = [['today', '今天'], ['chats', '對話'], ['library', '檔案庫'], ['review', '週回顧'], ['about', '關於你'], ['map', '星圖'], ['settings', '設定']] as const
const VOLUMES = { empty: process.env.E2E_SCREENS_EMPTY!, heavy: process.env.E2E_SCREENS_HEAVY! }
// The fixtures' as-of time; the screen runtimes' clock starts there too (playwright.config.ts).
const NOW = new Date('2026-11-01T09:00:00+08:00')

const side = (page: Page) => page.getByRole('complementary').first().getByRole('navigation')
const crumbs = (page: Page) => page.getByRole('navigation', { name: '目前位置與導覽路徑' })
// Masked: the spinner turns through an SVG animation in its mask, which disabling CSS animations does not stop;
// 最近造訪 sometimes misses the 星圖 visit when the next click comes quickly (followups.md), so its rows vary between runs.
// A busy runner takes seconds per screenshot, and a match needs two in a row, so wait longer than the default 5 s.
const shot = (page: Page, name: string) => expect.soft(page).toHaveScreenshot(name, { mask: [page.locator('.d-loading, #v84recent')], timeout: 30_000 })

// The star map and the orb draw on a canvas every frame; with reduced motion they hold still.
test.use({ reducedMotion: 'reduce' })

test.beforeEach(async ({ page }) => {
  // index.html asks Google Fonts for Inter and Noto Sans TC. Whether that answers in time changed the text between runs,
  // so the screens always use the runner's own fonts.
  await page.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, (route) => route.abort())
  await page.clock.setFixedTime(NOW)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
})

for (const [volume, url] of Object.entries(VOLUMES)) {
  for (const theme of ['dark', 'light']) {
    test(`畫面 ${volume} ${theme}`, async ({ page }) => {
      test.setTimeout(300_000)
      await skipFirstRun(page)
      await page.addInitScript((t) => localStorage.setItem('sai-theme', t), theme)
      await page.goto(url)
      // The screen servers start cold: the first load waits for vite to transform every module.
      await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', '今天'], { timeout: 120_000 })
      await expect(page.locator('[data-theme]').first()).toHaveAttribute('data-theme', theme)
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
