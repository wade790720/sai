import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// M1 main flow (production plan §5): ask on the home → new conversation → reply → rename → delete.
test('home question opens a new conversation that can be renamed and deleted', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // no 22:30 review offer mid-test
    localStorage.removeItem('sai.lastThreadId')
  })
  await page.goto('/')

  const question = `e2e pricing question ${Date.now()}`
  const ask = page.getByRole('textbox', { name: 'Ask Sai…' })
  await ask.fill(question)
  await ask.press('Enter')

  // HOME-ANSWER-RIGHT: the reply is in the panel beside the orb, not in the chat list.
  const panel = page.getByRole('complementary', { name: "Sai's answer" })
  await expect(panel.locator('.sai-msg--sai').filter({ hasText: question })).toBeVisible({ timeout: 30_000 })

  // The full thread is one click away; rename and delete live there.
  await panel.getByRole('button', { name: /See the full chat/ }).click()
  const list = page.getByRole('complementary', { name: 'Conversations' })
  const title = `Renamed ${Date.now()}`
  await list.getByRole('button', { name: /More actions for/ }).first().click()
  await page.getByRole('menuitem', { name: 'Rename' }).click()
  const rename = list.getByRole('textbox', { name: 'Rename' })
  await rename.fill(title)
  await rename.press('Enter')
  await expect(list.getByText(title)).toBeVisible()

  await list.getByRole('button', { name: `More actions for ${title}` }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  await list.getByRole('group', { name: 'Delete this chat?' }).getByRole('button', { name: 'Delete' }).click()
  await expect(list.getByText(title)).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: 'Chat deleted' })).toBeVisible()
})
