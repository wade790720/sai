import { chromium, type FullConfig } from '@playwright/test'

const COLD_START_MS = 120_000

// vite transforms each module on its first request. On a cold start the first page loads hundreds
// of them and a late lazy module can time out, so one page loads the app (and 設定) before any test.
export default async function warmup(config: FullConfig) {
  const { baseURL, channel } = config.projects[0].use
  const browser = await chromium.launch({ channel })
  const page = await browser.newPage({ baseURL })
  await page.route('**/v1/first-run', (route) => route.fulfill({ json: { ok: true, done: true, empty: false, needed: false } }))
  await page.goto('/', { timeout: COLD_START_MS })
  await page.getByRole('navigation', { name: /目前位置|Current location/ }).waitFor({ timeout: COLD_START_MS })
  await page.getByRole('complementary').first().getByRole('navigation').getByRole('button', { name: /^(設定|Settings)$/ }).click()
  await page.locator('.sai-chain__row').first().waitFor({ timeout: 60_000 })
  await browser.close()
}
