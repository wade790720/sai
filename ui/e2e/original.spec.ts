import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

/** Imports one file and opens its source page. */
async function openOriginal(page: Page, name: string, text: string) {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  await page.getByRole('complementary').first().getByRole('navigation').getByRole('button', { name: '檔案庫' }).click({ timeout: 30_000 })
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '匯入檔案', exact: true }).click()
  await (await chooser).setFiles({ name, mimeType: 'text/plain', buffer: Buffer.from(text) })
  await page.getByTestId('v85-lib-import-report').getByRole('listitem').getByRole('button', { name: '打開', exact: true }).click({ timeout: 60_000 })
  const original = page.getByTestId('v85-original-text')
  await expect(original.locator('.lmd, .lplain').first()).toBeVisible({ timeout: 30_000 })
  await expect(original.getByRole('status')).toHaveCount(0, { timeout: 30_000 })
  return original
}

// The unit tests run the reader in their own thread, so only a browser shows that its worker starts.
test('很長的 Markdown 原文分段畫出來，每一段都在', async ({ page }) => {
  const original = await openOriginal(page, 'e2e 分段原文.md', `# 分段\n\n見[說明][far]。\n\n${Array.from({ length: 3000 }, (_, i) => `第 ${i} 段。\n\n`).join('')}[far]: https://a.example/far\n`)
  await expect(original.getByRole('heading', { name: '分段', level: 4 })).toBeVisible()
  await expect(original.getByRole('link', { name: '說明' })).toHaveAttribute('href', 'https://a.example/far')
  expect(await original.locator('p').allTextContents()).toEqual(['見說明。', ...Array.from({ length: 3000 }, (_, i) => `第 ${i} 段。`)])
  // Most of the text is not laid out. The browser still finds it and scrolls to its place.
  for (const i of [2999, 1500]) {
    const text = `第 ${i} 段。`
    expect(await page.evaluate((t) => (window as unknown as { find(text: string, matchCase: boolean, back: boolean, wrap: boolean): boolean }).find(t, true, false, true), text)).toBe(true)
    await original.getByText(text).evaluate((p) => p.scrollIntoView({ block: 'center' }))
    await page.waitForTimeout(300)
    await expect(original.getByText(text)).toBeInViewport()
  }
})

test('從很長的一行複製，不多出換行', async ({ page }) => {
  const line = '倉庫盤點。'.repeat(50_000)
  const text = `前面\n${line}\n\n後面`
  const original = await openOriginal(page, 'e2e 長行原文.txt', text)
  const copied = await original.evaluate((box) => {
    let got = ''
    document.addEventListener('copy', (e) => { got = e.clipboardData?.getData('text/plain') ?? '' }, { once: true })
    getSelection()!.selectAllChildren(box)
    document.execCommand('copy')
    return got
  })
  expect(copied.split('\n').map((l) => l.length)).toEqual([2, 250_000, 0, 2])
  expect(copied === text).toBe(true)
})
