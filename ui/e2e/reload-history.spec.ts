import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

const entries = (page: Page) => page.evaluate(() => history.length)
const crumb = (page: Page) => page.locator('#ladder .current')
const address = async (page: Page) => { await expect(page.locator('#v84recent[data-sync-pending="false"]')).toHaveCount(1); return page.evaluate(() => location.hash) }

/** 今天, 檔案庫, a region, then one of its sources. Returns what the breadcrumb and the address say on the last three. */
async function openSource(page: Page) {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  await expect(crumb(page)).toHaveText('今天', { timeout: 30_000 })
  await page.locator('#bLib').click()
  await expect(page).toHaveURL(/#\/library$/)
  await page.getByTestId('v85-region-name').first().click()
  await expect(page).toHaveURL(/#\/library\/shelf\//)
  const region = await address(page), regionName = await crumb(page).innerText()
  await page.locator('#docView [data-go^="src:"]').first().click()
  await expect(page).toHaveURL(/#\/library\/source\//)
  return { region, regionName, source: await address(page), sourceName: await crumb(page).innerText() }
}
/** The engine opens the page of the address in two steps after a load, and writes the address back at the end. */
const loaded = async (page: Page, name: string, hash: string) => {
  await expect(crumb(page)).toHaveText(name, { timeout: 30_000 })
  await expect.poll(() => address(page)).toBe(hash)
}
const reload = async (page: Page, name: string, hash: string) => {
  await page.reload()
  await loaded(page, name, hash)
}

test('重新載入後返回，再開同一個來源，網址會更新，返回一次回到區域頁', async ({ page }) => {
  const { region, regionName, source, sourceName } = await openSource(page)
  await reload(page, sourceName, source)
  await page.goBack()
  await expect(crumb(page)).toHaveText(regionName)
  const before = await entries(page)
  await page.locator('#docView [data-go^="src:"]').first().click()
  await expect(crumb(page)).toHaveText(sourceName)
  await expect.poll(() => address(page)).toBe(source)
  // The new entry takes the place of the reloaded page, which was ahead.
  expect(await entries(page)).toBe(before)
  await page.goBack()
  await expect(crumb(page)).toHaveText(regionName)
  expect(await address(page)).toBe(region)
})

test('重新載入後，← → 照原來的順序走', async ({ page }) => {
  const { region, regionName, source, sourceName } = await openSource(page)
  await page.goBack()
  await expect(crumb(page)).toHaveText(regionName)
  await reload(page, regionName, region)
  const back = page.locator('#v84back'), forward = page.locator('#v84forward')
  await expect(forward).toBeEnabled()
  await forward.click()
  await expect(crumb(page)).toHaveText(sourceName)
  expect(await address(page)).toBe(source)
  await expect(forward).toBeDisabled()
  await back.click()
  await expect(crumb(page)).toHaveText(regionName)
  expect(await address(page)).toBe(region)
  await back.click()
  await expect(crumb(page)).toHaveText('檔案庫')
  await back.click()
  await expect(crumb(page)).toHaveText('今天')
  await expect(back).toBeDisabled()
})

test('在這個分頁開別的網址再返回，瀏覽器丟掉的頁面不會留在 →', async ({ page }) => {
  const { region, regionName } = await openSource(page)
  await page.goBack()
  await expect(crumb(page)).toHaveText(regionName)
  await page.goto(`${process.env.E2E_API}/v1/status`)
  await page.goBack()
  await loaded(page, regionName, region)
  await expect(page.locator('#v84forward')).toBeDisabled()
  await page.locator('#v84back').click()
  await expect(crumb(page)).toHaveText('檔案庫')
})
