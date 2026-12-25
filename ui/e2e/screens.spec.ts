import fs from 'node:fs'
import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

const PAGES = [['today', '今天'], ['chats', '對話'], ['library', '檔案庫'], ['review', '週回顧'], ['about', '關於你'], ['map', '星圖'], ['settings', '設定']] as const
const VOLUMES = { empty: process.env.E2E_SCREENS_EMPTY!, heavy: process.env.E2E_SCREENS_HEAVY! }
const APIS = { [VOLUMES.empty]: process.env.E2E_SCREENS_EMPTY_API!, [VOLUMES.heavy]: process.env.E2E_SCREENS_HEAVY_API! }
const NOW = new Date('2026-11-01T09:00:00+08:00')

const side = (page: Page) => page.getByRole('complementary').first().getByRole('navigation')
const crumbs = (page: Page) => page.getByRole('navigation', { name: '目前位置與導覽路徑' })
const index = (page: Page) => page.locator('#v84index')
const LONG = '#docView .grid, #topicView .grid, .v84r-panelbody, #v84indexList'
const measure = (page: Page) => page.locator(LONG).evaluateAll((els) => Math.max(0, ...els
  .filter((el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
  .map((el) => el.scrollHeight - el.clientHeight)))
// A PNG keeps its height in bytes 20-23 of the IHDR chunk.
const baselineHeight = (name: string) => {
  const file = test.info().snapshotPath(name, { kind: 'screenshot' })
  return fs.existsSync(file) ? fs.readFileSync(file).readUInt32BE(20) : undefined
}

async function shot(page: Page, name: string) {
  const want = baselineHeight(name)
  const tall = async () => Math.min(2700, 900 + (await measure(page)))
  let height = -1
  if (want !== undefined) await expect.poll(async () => (height = await tall()), { intervals: [700], timeout: 20_000 }).toBe(want).catch(() => {})
  else await expect.poll(async () => height === (height = await tall()), { intervals: [700], timeout: 20_000 }).toBe(true)
  await expect(page.locator('#v84recent[data-sync-pending="true"]')).toHaveCount(0, { timeout: 20_000 })
  if (height > 900) await page.setViewportSize({ width: 1440, height })
  await page.evaluate(() => document.fonts.ready)
  // Masked: the spinner turns through an SVG animation in its mask, which disabling CSS animations does not stop.
  // A match needs two screenshots in a row and a busy runner takes seconds per screenshot, so wait past the default 5 s.
  await expect.soft(page).toHaveScreenshot(name, { mask: [page.locator('.d-loading')], timeout: 30_000 })
  if (height > 900) await page.setViewportSize({ width: 1440, height: 900 })
}

test.use({ reducedMotion: 'reduce' })

test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(NOW)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
})

async function start(page: Page, url: string, theme: string) {
  test.setTimeout(300_000)
  await skipFirstRun(page)
  await finishFirstRun(page, url)
  await page.addInitScript((t) => localStorage.setItem('sai-theme', t), theme)
  await page.goto(url)
  // The screen servers start cold: the first load waits for vite to transform every module.
  await expect(crumbs(page).getByRole('button')).toHaveText(['今天'], { timeout: 120_000 })
  await mapRead(page)
  if (url === VOLUMES.heavy) await expect(page.locator('#v84r-letter .sign')).toBeVisible({ timeout: 20_000 })
  await expect(page.locator('.v84-workspace')).toHaveAttribute('data-orb', 'idle', { timeout: 20_000 })
  await expect(page.locator('[data-theme]').first()).toHaveAttribute('data-theme', theme)
}

// Every shot shows a Workspace whose first run ended with the default switch on, so it holds the grant first run writes.
// Without this, the tour shot's Escape finishes first run and the grant appears only in shots taken after it.
async function finishFirstRun(page: Page, url: string) {
  const api = APIS[url]
  const headers = { Origin: url }
  const growth = await (await page.request.get(`${api}/v1/library/auto-growth`, { headers })).json()
  const done = await page.request.post(`${api}/v1/first-run`, {
    headers,
    data: { auto_organize: true, provider: growth.preview.provider, egress_host: growth.preview.egress_host },
  })
  expect(done.status()).toBe(200)
}

const mapRead = (page: Page) => expect(page.locator('.v84-workspace')).toHaveAttribute('data-map', /^(current|held)$/, { timeout: 60_000 })

async function viaIndex(page: Page, route: string) {
  await page.locator('#v84indexOpen').click()
  await index(page).locator(`[data-v84nav^="${route}"]`).click()
  await expect(index(page)).not.toHaveClass(/\bon\b/)
}

for (const [volume, url] of Object.entries(VOLUMES)) {
  for (const theme of ['dark', 'light']) {
    test(`畫面 ${volume} ${theme}`, async ({ page }) => {
      await start(page, url, theme)
      for (const [id, name] of PAGES.filter(([id]) => volume !== 'empty' || id !== 'review')) {
        await expect(async () => {
          await side(page).getByRole('button', { name: new RegExp(`^${name}`) }).click()
          await expect(crumbs(page).getByRole('button')).toHaveText([name], { timeout: 2_000 })
        }).toPass({ timeout: 20_000 })
        if (id === 'about') {
          await expect(page.locator('.sn-about').getByRole('button', { name: '變更紀錄' })).toBeVisible({ timeout: 20_000 })
          // Opening this page starts Sai writing its article, and 正在寫 stays until the next poll sees the end.
          // The mock model's reply is no article, so the write ends in this notice and is not tried again for an hour.
          await expect(page.locator(volume === 'empty' ? '.sn-portrait-empty' : '.sn-portrait-note.is-warn')).toBeVisible({ timeout: 20_000 })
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

      await viaIndex(page, 'doc:reorg')
      await expect(page.getByRole('heading', { name: 'Sai 的整理提議', level: 1 })).toBeVisible()
      await expect(page.getByText(/^正在確認要送出什麼/)).toHaveCount(0, { timeout: 20_000 })
      await shot(page, `reorg-${volume}-${theme}.png`)

      await viaIndex(page, 'tour:first')
      const tour = page.getByRole('dialog').filter({ has: page.getByRole('heading', { name: 'Sai 是什麼' }) })
      await expect(tour).toBeVisible()
      await expect(tour.getByTestId('first-run-auto-loading')).toHaveCount(0, { timeout: 20_000 })
      await shot(page, `tour-${volume}-${theme}.png`)
      await page.keyboard.press('Escape')
      await expect(tour).toHaveCount(0)
      await mapRead(page)

      if (volume === 'empty') return
      await viaIndex(page, 'district:')
      await expect(crumbs(page).getByRole('button')).toHaveCount(2)
      await shot(page, `district-${volume}-${theme}.png`)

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
    await page.goto('/?view=components')
    const showcase = page.getByTestId('component-showcase')
    await expect(showcase).toBeVisible({ timeout: 60_000 })
    if (theme === 'light') await page.getByTestId('showcase-theme').click()
    await expect(showcase).toHaveAttribute('data-theme', theme)
    await page.setViewportSize({ width: 1440, height: await showcase.evaluate((el) => el.scrollHeight) })
    await shot(page, `showcase-${theme}.png`)
  })
}
