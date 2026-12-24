import { expect, test, type Page } from '@playwright/test'
import { MOCK_REPLY } from './fakeModel.mjs'
import { setFirstRun, skipFirstRun } from './firstRun'

const side = (page: Page) => page.getByRole('complementary').first().getByRole('navigation')
const crumbs = (page: Page) => page.getByRole('navigation', { name: '目前位置與導覽路徑' })

async function open(page: Page) {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  await expect(crumbs(page).getByRole('button')).toHaveText(['今天'], { timeout: 30_000 })
}

/** The standing grant first run writes with its switch on. Run alone, no earlier test finished first run: finish it the same way. */
async function standingOn(page: Page) {
  const api = process.env.E2E_API
  const headers = { Origin: `http://127.0.0.1:${process.env.E2E_UI_PORT}` }
  const growth = await (await page.request.get(`${api}/v1/library/auto-growth`, { headers })).json()
  if (!growth.on) {
    const done = await page.request.post(`${api}/v1/first-run`, {
      headers,
      data: { auto_organize: true, provider: growth.preview.provider, egress_host: growth.preview.egress_host },
    })
    expect(done.status()).toBe(200)
  }
  return { api, headers }
}

test('第一次使用走完', async ({ page }) => {
  await setFirstRun(page, true)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  const dialog = page.locator('.sn-set-modal')
  await expect(dialog.getByRole('heading', { name: 'Sai 是什麼' })).toBeVisible({ timeout: 30_000 })
  await expect(dialog.getByRole('img', { name: '第 1 步，共 4 步' })).toBeVisible()
  await dialog.getByRole('button', { name: '下一步', exact: true }).click()
  for (const step of [2, 3, 4]) {
    await expect(dialog.getByRole('img', { name: `第 ${step} 步，共 4 步` })).toBeVisible()
    // The route line is the consent; the last 略過 stays disabled until it is shown.
    if (step === 4) await expect(dialog.getByTestId('first-run-auto-route')).toBeVisible()
    await dialog.getByRole('button', { name: '略過', exact: true }).click()
  }
  await expect(dialog).toBeHidden()
  await expect(crumbs(page).getByRole('button')).toHaveText(['今天'])
})

test('送出一則對話並看到回答', async ({ page }) => {
  await open(page)
  await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill('E2E 測試的問題')
  await page.getByRole('button', { name: '送出（Enter）' }).click()
  const thread = page.getByRole('region', { name: '對話內容' })
  await expect(thread.getByRole('heading', { name: 'E2E 測試的問題' })).toBeVisible({ timeout: 30_000 })
  await expect(thread.getByText(MOCK_REPLY)).toBeVisible({ timeout: 30_000 })
  await expect(crumbs(page).getByRole('button', { name: '對話' })).toBeVisible()
})

test('匯入一份檔案並在檔案庫看到它', async ({ page }) => {
  await open(page)
  await side(page).getByRole('button', { name: '檔案庫' }).click()
  const name = 'e2e 匯入的筆記'
  const pickFile = async () => {
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: '匯入檔案', exact: true }).click()
    await (await chooser).setFiles({ name: `${name}.txt`, mimeType: 'text/plain', buffer: Buffer.from('這是 E2E 匯入的一份原件。\n第二行。') })
  }
  const report = page.getByTestId('v85-lib-import-report')
  // With the grant first run wrote, Sai may already have placed it in a region (SAI-681), so look in the whole Library.
  const listed = page.getByTestId('v85-lib-home').getByRole('button', { name: new RegExp(`^${name}`) }).first()
  await pickFile()
  await expect(report.getByRole('listitem')).toHaveText(`${name}.txt 已放進檔案庫，在「未歸屬」。 打開`, { timeout: 30_000 })
  await expect(listed).toBeVisible()
  await pickFile()
  await expect(report.getByRole('listitem')).toHaveText(`${name}.txt 已經在檔案庫，沒有再存一份。 打開`, { timeout: 30_000 })
  await expect(report.getByTestId('v85-lib-import-summary')).toHaveCount(0)
  await expect(listed).toBeVisible()
})

test('自動整理開著時，整理一份原件成筆記不問同意', async ({ page }) => {
  await open(page)
  const { api, headers } = await standingOn(page)
  // The standing grant covers active sources only; the fixture activates every other one. Source n has paragraphs
  // 0 to n % 4, so an active one with n % 4 == 2 ends on paragraph 2, which the fake model makes the heading.
  const active = await (await page.request.get(`${api}/v1/library/sources?active=1`, { headers })).json()
  const { id, title }: { id: string, title: string } = active.sources.find((s: { title: string, refined: unknown }) =>
    /^\S+ \d{4}$/.test(s.title) && !s.refined && Number(s.title.slice(-4)) % 4 === 2 && Number(s.title.slice(-4)) % 25 > 1)
  const n = Number(title.slice(-4))
  // By address: the Library home lists only the first rows of each region.
  await page.goto(`/?go=${encodeURIComponent(`src:${encodeURIComponent(id)}`)}`)
  await expect(page.getByRole('heading', { name: title, level: 1 })).toBeVisible()
  await page.getByRole('button', { name: '整理成筆記', exact: true }).click()
  await page.getByRole('button', { name: '打開筆記' }).click({ timeout: 30_000 })
  await expect(page.getByRole('checkbox', { name: '我同意把上面寫的內容送給模型' })).toHaveCount(0)
  const body = page.getByTestId('v85-refined-body')
  await expect(body.getByRole('heading', { name: `這是第 ${n} 份來源的第 2 段`, level: 5 })).toBeVisible({ timeout: 30_000 })
  await expect(body.getByText(new RegExp(`^這是第 ${n} 份來源的第 0 段，`))).toBeVisible()
})

test('匯入的來源由 Sai 放進已有區域，週回顧可以移出', async ({ page }) => {
  // 週回顧 opens on the newest ended week until it has been seen. The import is in this week.
  await page.addInitScript(() => localStorage.setItem('sai-weekly-seen', '9999-12-31'))
  await open(page)
  const { api, headers } = await standingOn(page)
  const name = 'e2e 讓 Sai 整理的筆記'
  await side(page).getByRole('button', { name: '檔案庫' }).click()
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '匯入檔案', exact: true }).click()
  await (await chooser).setFiles({ name: `${name}.txt`, mimeType: 'text/plain', buffer: Buffer.from('這是要讓 Sai 自己整理的一份原件。\n第二行。') })
  const placed = async () => ((await (await page.request.get(`${api}/v1/reviews/weekly`, { headers })).json()).placed ?? []).map((p: { title: string }) => p.title)
  await expect.poll(placed, { timeout: 60_000 }).toContain(name)
  await side(page).getByRole('button', { name: '週回顧' }).click()
  const row = page.getByTestId('wk-placed').filter({ hasText: name })
  await expect(row).toContainText('：放進「', { timeout: 30_000 })
  const moved = page.waitForResponse((r) => r.url().includes('/v1/world/placements/') && r.request().method() === 'PATCH')
  await row.getByRole('button', { name: '移出', exact: true }).click()
  expect((await moved).ok()).toBe(true)
  await expect(row).toHaveCount(0)
  expect(await placed()).not.toContain(name)
})

test('在檔案庫拿掉一條不對的主張', async ({ page }) => {
  await open(page)
  await side(page).getByRole('button', { name: '檔案庫' }).click()
  const heading = page.getByRole('heading', { name: /^檔案庫的主張（\d+ 條）$/, level: 3 })
  await expect(heading).toBeVisible()
  const text = '這是第 0 份來源的第 0 段（甲）'
  const card = page.getByTestId('v85-claim').filter({ has: page.getByText(text, { exact: true }) })
  await expect(card.getByRole('button')).toHaveText(['不對', '詳細資料'])
  await card.getByRole('button', { name: '不對' }).click()
  await expect(page.getByTestId('v85-library-claims-removed')).toHaveText(`已拿掉：「${text}」`)
  await expect(card).toHaveCount(0)
  await page.reload()
  await side(page).getByRole('button', { name: '檔案庫' }).click()
  await expect(heading).toBeVisible({ timeout: 30_000 })
  await expect(card).toHaveCount(0)
})

test('在設定頁儲存和移除一個金鑰', async ({ page }) => {
  await open(page)
  await side(page).getByRole('button', { name: '設定' }).click()
  const outbound = page.getByRole('region', { name: '哪些東西會離開你的電腦' })
  await outbound.getByRole('textbox', { name: '貼上你的 Tavily API 金鑰' }).fill('tvly-e2e-not-a-real-key-0000')
  await outbound.getByRole('button', { name: '儲存', exact: true }).click()
  const remove = outbound.getByRole('button', { name: '移除 Tavily 金鑰' })
  await expect(remove).toBeVisible({ timeout: 20_000 })
  await remove.click()
  await expect(remove).toBeHidden({ timeout: 20_000 })
  await expect(outbound.getByRole('textbox', { name: '貼上你的 Tavily API 金鑰' })).toBeVisible()
})

test('切換深色和淺色主題', async ({ page }) => {
  await open(page)
  const root = page.locator('[data-theme]').first()
  const toggle = page.getByRole('button', { name: '切換深色/淺色（T）' })
  const first = await root.getAttribute('data-theme')
  expect(['dark', 'light']).toContain(first)
  const other = first === 'dark' ? 'light' : 'dark'
  const background = () => root.evaluate((el) => getComputedStyle(el).backgroundColor)
  const before = await background()
  await toggle.click()
  await expect(root).toHaveAttribute('data-theme', other)
  await expect.poll(background).not.toBe(before)
  await page.reload()
  await expect(root).toHaveAttribute('data-theme', other)
  await expect(crumbs(page).getByRole('button')).toHaveText(['今天'], { timeout: 30_000 })
  await expect(root).toHaveAttribute('data-theme', other)
  await toggle.click()
  await expect(root).toHaveAttribute('data-theme', first!)
})

test('用側欄走過每一頁並檢查麵包屑', async ({ page }) => {
  await open(page)
  for (const name of ['對話', '檔案庫', '週回顧', '關於你', '星圖', '設定', '今天']) {
    await expect(async () => {
      await side(page).getByRole('button', { name: new RegExp(`^${name}`) }).click()
      await expect(crumbs(page).getByRole('button')).toHaveText([name], { timeout: 2_000 })
    }).toPass({ timeout: 20_000 })
  }
  await side(page).getByRole('button', { name: /^所有畫面/ }).click()
  await expect(page.getByRole('button', { name: '關閉畫面索引' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: '關閉畫面索引' })).toBeHidden()
  await expect(crumbs(page).getByRole('button')).toHaveText(['今天'])
})

test('在「關於你」寫一段筆記並重新整理後還在', async ({ page }) => {
  const note = 'E2E 筆記：我喜歡在早上讀書。'
  await open(page)
  await side(page).getByRole('button', { name: '關於你' }).click()
  await page.getByRole('tab', { name: '你認識的你' }).click()
  const editor = page.getByRole('textbox', { name: '你認識的你' })
  await editor.click()
  const saved = page.waitForResponse((r) => r.url().endsWith('/v1/about-you/note') && r.request().method() === 'PUT' && r.ok())
  await page.keyboard.type(note)
  await saved
  await expect(page.getByRole('tabpanel', { name: '你認識的你' }).getByRole('status')).toHaveText('已儲存')
  await page.reload()
  await page.getByRole('tab', { name: '你認識的你' }).click()
  await expect(page.getByRole('textbox', { name: '你認識的你' })).toContainText(note)
})
