import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

const FROM = [['今天', 'bToday'], ['檔案庫', 'bLib'], ['關於你', 'bSelf'], ['設定', 'bSettings'], ['星圖', 'bMap'], ['重新載入', null]] as const

// A click during a level change of the star map does nothing, so it is pressed again.
const open = (page: Page, button: string, name: string) => expect(async () => {
  await page.locator(`#${button}`).click()
  await expect(page.locator('#ladder .current')).toHaveText(name, { timeout: 2_000 })
}).toPass({ timeout: 20_000 })

for (const width of [768, 1024, 1440, 1863]) {
  test(`${width} 寬：不論從哪裡進對話，清單都從主選單右緣開始`, async ({ page }) => {
    await skipFirstRun(page)
    await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/')
    await expect(page.locator('#ladder .current')).toHaveText('今天', { timeout: 30_000 })
    for (const [name, button] of FROM) {
      if (button) {
        await open(page, button, name)
        await open(page, 'bChats', '對話')
      } else await page.reload()
      const composer = page.locator('.sai-composer textarea')
      await expect(composer).toBeVisible({ timeout: 30_000 })
      await expect(page).toHaveURL(/#\/conversations/)
      // Bringing an element into view scrolls every box around it that has room, a box with hidden overflow too.
      await composer.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'center' }))
      if (width <= 1120) await page.getByRole('button', { name: '對話列表', exact: true }).click()
      const at = await page.evaluate(() => {
        const box = (s: string) => document.querySelector(s)!.getBoundingClientRect()
        const add = document.querySelector('.sn-chat-list-top > :first-child')!, r = add.getBoundingClientRect()
        return {
          menu: box('#side').right, panel: box('#v84r-panel').left, list: box('.sn-chat-list').left, top: box('#top').bottom - box('#v84r-panel').top,
          whole: [r.left + 2, r.right - 2].every((x) => add.contains(document.elementFromPoint(x, r.top + r.height / 2))),
        }
      })
      expect(at, `從${name}`).toEqual({ menu: at.menu, panel: at.menu, list: at.menu, top: 0, whole: true })
    }
  })
}
