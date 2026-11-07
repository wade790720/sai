import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

test('home research mode shows a live banner and a research card', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'zh-TW')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
    localStorage.removeItem('sai.lastThreadId')
  })
  await page.goto('/')

  const research = page.getByRole('button', { name: '研究模式' })
  await expect(research).toBeVisible({ timeout: 20_000 })
  await research.click()
  await expect(research).toHaveAttribute('aria-pressed', 'true')

  const ask = page.getByRole('textbox', { name: '問 Sai…' })
  const question = `研究模式 e2e ${Date.now()}`
  await ask.fill(question)
  await ask.press('Enter')

  // Prefer the live banner while the run is open; a fast mock may finish before the next poll.
  await Promise.race([
    page.locator('.sai-research__live').waitFor({ state: 'visible', timeout: 8_000 }),
    page.locator('.sai-research__card').waitFor({ state: 'visible', timeout: 30_000 }),
  ])

  const panel = page.getByRole('complementary', { name: 'Sai 的回答' })
  await expect(panel.locator('.sai-msg--sai').filter({ hasText: question })).toBeVisible({ timeout: 30_000 })
  const card = panel.locator('.sai-research__card')
  await expect(card).toBeVisible({ timeout: 20_000 })
  await expect(card.getByText(/^研究 ·/)).toBeVisible()
})
