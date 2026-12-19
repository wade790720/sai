// The about-you journey: the person's note survives a reload, then a typed first-person
// preference is taken as said and shows 「已採用」 with 「不對」, not 「確認」.
import { expect } from './_page.mjs'

const MOCK_REPLY = 'MOCK 回答：這是測試用的模擬模型。'

export const ABOUT_YOU = {
  async 'about-you'({ page, side, goto, proof, api }) {
    const note = `verify 筆記 ${Date.now()}：我喜歡在早上讀書。`
    await goto()
    await side.getByRole('button', { name: '關於你' }).click()
    await page.getByRole('tab', { name: '你認識的你' }).click()
    await page.getByRole('textbox', { name: '你認識的你' }).click()
    const saved = page.waitForResponse((r) => r.url().endsWith('/v1/about-you/note') && r.request().method() === 'PUT' && r.ok())
    await page.keyboard.type(note)
    await saved
    await expect(page.getByRole('tabpanel', { name: '你認識的你' }).getByRole('status')).toHaveText('已儲存')
    await proof('saved', { themes: true })
    await page.reload()
    await page.getByRole('tab', { name: '你認識的你' }).click()
    await expect(page.getByRole('textbox', { name: '你認識的你' })).toContainText(note)
    await proof('after-reload')
    const said = '我比較喜歡用表格整理資料。'
    await side.getByRole('button', { name: /^對話/ }).click()
    await page.getByRole('button', { name: '新對話' }).first().click()
    await page.getByRole('textbox', { name: /問 Sai…|跟 Sai 說說…/ }).fill(said)
    await page.getByRole('button', { name: /^(送出|↑)$/ }).click()
    await expect(page.getByRole('region', { name: '對話內容' }).getByText(MOCK_REPLY)).toBeVisible({ timeout: 60_000 })
    await expect.poll(async () => {
      const body = (await api('/v1/claims?scope=personal_context')).body
      return (body?.claims ?? []).some((c) => String(c.text ?? '').includes('表格整理資料'))
    }, { timeout: 90_000 }).toBe(true)
    await side.getByRole('button', { name: '關於你' }).click()
    await page.getByRole('tab', { name: 'Sai 認識的你' }).click()
    const row = page.locator('.sn-self-item').filter({ hasText: said })
    await expect(row.getByText('已採用')).toBeVisible({ timeout: 30_000 })
    await expect(row.getByRole('button', { name: '不對' })).toBeVisible()
    await expect(row.getByRole('button', { name: '確認' })).toHaveCount(0)
    await row.scrollIntoViewIfNeeded()
    await proof('admitted', { themes: true })
  },
}
