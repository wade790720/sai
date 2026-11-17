import { expect, test, type Page } from '@playwright/test'
import { MOCK_REPLY } from './fakeModel.mjs'
import { setFirstRun, skipFirstRun } from './firstRun'

// Ten smoke flows, one test each, against the isolated runtime that playwright.config.ts starts
// (1-month test data, the MOCK model in fakeModel.mjs). They share one runtime and run in file order:
// a flow that changes data (refine, organise, a key) comes after the flows that read that data.

const side = (page: Page) => page.getByRole('complementary').first().getByRole('navigation')
const crumbs = (page: Page) => page.getByRole('navigation', { name: '目前位置與導覽路徑' })

async function open(page: Page) {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  // The greeting changes with the hour; the breadcrumb does not.
  await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', '今天'], { timeout: 30_000 })
}

test('第一次使用走完', async ({ page }) => {
  await setFirstRun(page, true)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  const dialog = page.locator('.sn-set-modal')
  await expect(dialog.getByRole('heading', { name: 'Sai 是什麼' })).toBeVisible({ timeout: 30_000 })
  await expect(dialog.getByRole('img', { name: '第 1 步，共 4 步' })).toBeVisible()
  await dialog.getByRole('button', { name: '下一步', exact: true }).click()
  // 連結社群 and 個人脈絡: skip each; the last step is the key, skipped too.
  for (const step of [2, 3, 4]) {
    await expect(dialog.getByRole('img', { name: `第 ${step} 步，共 4 步` })).toBeVisible()
    await dialog.getByRole('button', { name: '略過', exact: true }).click()
  }
  await expect(dialog).toBeHidden()
  await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', '今天'])
})

test('送出一則對話並看到回答', async ({ page }) => {
  await open(page)
  await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill('E2E 測試的問題')
  await page.getByRole('button', { name: '↑' }).click()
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
  const unplaced = page.getByTestId('v85-lib-unplaced')
  await pickFile()
  await expect(report.getByTestId('v85-lib-import-summary')).toHaveText('匯入完成：新增 1 份原件，0 份已在檔案庫，0 份沒有匯入。', { timeout: 30_000 })
  // No reload: the new original is listed under 未歸屬.
  await expect(unplaced.getByRole('button', { name: new RegExp(`^${name}`) })).toHaveCount(1)
  // The same file again is not a second original.
  await pickFile()
  await expect(report.getByTestId('v85-lib-import-summary')).toHaveText('匯入完成：新增 0 份原件，1 份已在檔案庫，0 份沒有匯入。', { timeout: 30_000 })
  await expect(report.getByRole('listitem')).toHaveText(`${name}.txt 已經在檔案庫。沒有再存一份。`)
  await expect(unplaced.getByRole('button', { name: new RegExp(`^${name}`) })).toHaveCount(1)
})

test('提煉一份原件', async ({ page }) => {
  await open(page)
  await side(page).getByRole('button', { name: '檔案庫' }).click()
  await page.getByRole('button', { name: /^行銷retention 0007 文章/ }).click()
  await expect(page.getByRole('heading', { name: /^行銷retention 0007/, level: 1 })).toBeVisible()
  await page.getByRole('button', { name: '提煉', exact: true }).click()
  await page.getByRole('checkbox', { name: '我同意把上面寫的內容送給模型' }).check()
  await page.getByRole('button', { name: '送出並提煉' }).click()
  await page.getByRole('button', { name: '打開提煉稿' }).click({ timeout: 30_000 })
  await expect(page.getByText('MOCK 重點').first()).toBeVisible({ timeout: 30_000 })
})

test('執行整理並接受一個提議', async ({ page }) => {
  await open(page)
  const openProposals = async () => {
    await side(page).getByRole('button', { name: /^所有畫面/ }).click()
    await page.locator('#v84index').getByRole('button', { name: /^整理提議/ }).click()
    await expect(page.getByRole('heading', { name: 'Sai 的整理提議', level: 1 })).toBeVisible()
  }
  await openProposals()
  await page.getByRole('checkbox', { name: '我同意把上面寫的內容送給模型' }).check()
  await page.getByRole('button', { name: '送出並取得提議' }).click()
  const first = page.getByTestId('v85-proposal').first()
  await expect(first).toContainText('MOCK 提議', { timeout: 60_000 })
  // The list re-sorts once a proposal is decided, so follow this one by its id.
  const id = await first.getAttribute('data-proposal-id')
  const proposal = page.locator(`[data-proposal-id="${id}"]`)
  const accepted = page.waitForResponse((r) => r.url().endsWith(`/v1/library/proposals/${id}/accept`) && r.request().method() === 'POST')
  // The accept moves a source, so the Library reads its regions again; the row must outlast that read.
  const reread = page.waitForResponse((r) => new URL(r.url()).pathname === '/v1/library' && r.request().method() === 'GET')
  await proposal.getByRole('button', { name: '接受', exact: true }).click()
  expect((await accepted).ok()).toBe(true)
  await expect(proposal).toContainText('已接受')
  await reread
  await expect(proposal).toContainText('已接受')
  await expect(proposal.getByRole('button', { name: '接受', exact: true })).toHaveCount(0)
  // After a reload the page lists only the stored pending proposals: the others are there, the accepted one is not.
  await page.reload()
  await openProposals()
  await expect(page.getByRole('heading', { name: /^提議 · \d+ 筆待決定$/, level: 3 })).toBeVisible({ timeout: 30_000 })
  await expect(page.getByTestId('v85-proposal').first()).toBeVisible()
  await expect(proposal).toHaveCount(0)
})

test('在主張審查頁確認一條主張', async ({ page }) => {
  await open(page)
  await side(page).getByRole('button', { name: '檔案庫' }).click()
  await expect(page.getByRole('heading', { name: '檔案庫的主張', level: 3 })).toBeVisible()
  const claim = page.getByText('這是第 0 份來源的第 0 段（甲）', { exact: true })
  const row = page.locator('div, li, article').filter({ has: claim }).filter({ has: page.getByRole('button', { name: '看證據（1）' }) }).last()
  await expect(row).toContainText('Sai 提出，你還沒表態')
  await row.getByRole('button', { name: '確認', exact: true }).click()
  await expect(row).toContainText('你已確認')
  await expect(row.getByRole('button', { name: '確認', exact: true })).toHaveCount(0)
  await page.reload()
  await side(page).getByRole('button', { name: '檔案庫' }).click()
  await expect(row).toContainText('你已確認', { timeout: 30_000 })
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
  // The loading screen already shows the saved theme. The workspace replaces it after the data arrives,
  // which can take more than 5 s on a busy runner, so wait for it as open() does, then check the theme again.
  await expect(root).toHaveAttribute('data-theme', other)
  await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', '今天'], { timeout: 30_000 })
  await expect(root).toHaveAttribute('data-theme', other)
  await toggle.click()
  await expect(root).toHaveAttribute('data-theme', first!)
})

test('用側欄走過每一頁並檢查麵包屑', async ({ page }) => {
  await open(page)
  for (const name of ['對話', '檔案庫', '週回顧', '關於你', '星圖', '設定', '今天']) {
    // 「Sai / 頁名」: two crumbs, Sai then the page. A click during the 星圖 zoom is dropped, so click again until it lands.
    await expect(async () => {
      await side(page).getByRole('button', { name: new RegExp(`^${name}`) }).click()
      await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', name], { timeout: 2_000 })
    }).toPass({ timeout: 20_000 })
  }
  // 所有畫面 is the screen index over the current page, not a page of its own.
  await side(page).getByRole('button', { name: /^所有畫面/ }).click()
  await expect(page.getByRole('button', { name: '關閉畫面索引' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: '關閉畫面索引' })).toBeHidden()
  await expect(crumbs(page).getByRole('button')).toHaveText(['Sai', '今天'])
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
