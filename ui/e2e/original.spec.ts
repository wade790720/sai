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

/** What Ctrl+C puts on the clipboard for the selection of the page. */
const copied = (page: Page) => page.evaluate(() => {
  let got = ''
  document.addEventListener('copy', (e) => { got = e.clipboardData?.getData('text/plain') ?? '' }, { once: true })
  document.execCommand('copy')
  return got
})

test('從很長的一行複製，不多出換行', async ({ page }) => {
  const line = '倉庫盤點。'.repeat(50_000)
  const text = `前面\n${line}\n\n後面`
  const original = await openOriginal(page, 'e2e 長行原文.txt', text)
  await original.evaluate((box) => getSelection()!.selectAllChildren(box))
  const got = await copied(page)
  expect(got.split('\n').map((l) => l.length)).toEqual([2, 250_000, 0, 2])
  expect(got === text).toBe(true)
})

test('從很長的 Markdown 段落複製，字和空格都和原文一樣', async ({ page }) => {
  const sentence = 'The warehouse counts its stock every week and writes the result into the log of that week.'
  const original = await openOriginal(page, 'e2e 長段落.md', [
    `${sentence} **bold words** and \`code\` here. `.repeat(150),
    `${sentence} `.repeat(150),
    `${sentence}\n`.repeat(150),
  ].map((paragraph) => paragraph.trim()).join('\n\n'))
  const paragraphs = original.locator('p')
  await expect(paragraphs).toHaveCount(3)
  const borders = await original.locator('.lpiece + .lpiece').evaluateAll((all) => all.map((next) => [/\s$/.test(next.previousElementSibling!.textContent!), /^\s/.test(next.textContent!)].join()))
  expect(borders).toEqual(expect.arrayContaining(['true,false', 'false,true']))
  for (const i of [0, 1, 2]) for (const [from, to] of [[0, 0], [7, 5], [-7, -5]]) {
    // From inside the first piece to inside the last one, and the other way round.
    const text = await paragraphs.nth(i).evaluate((p, [from, to]) => {
      const texts: Text[] = []
      const walk = document.createTreeWalker(p, NodeFilter.SHOW_TEXT)
      while (walk.nextNode()) texts.push(walk.currentNode as Text)
      const first = texts[0], last = texts.at(-1)!
      const ends: [Text, number, Text, number] = [first, Math.abs(from), last, last.length - Math.abs(to)]
      if (from < 0) getSelection()!.setBaseAndExtent(ends[2], ends[3], ends[0], ends[1])
      else getSelection()!.setBaseAndExtent(...ends)
      return String(getSelection()!.getRangeAt(0)).replace(/\s+/g, ' ')
    }, [from, to])
    expect(text.length).toBeGreaterThan(13_000)
    expect(await copied(page)).toBe(text)
  }
})
