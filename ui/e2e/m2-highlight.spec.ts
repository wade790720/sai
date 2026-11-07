import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// M2 main flow (production plan §5 M2): ask → reply → select text in the reply → Highlight → save → mark after reload.

async function askAndHighlight(page: Page) {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // no 22:30 review offer mid-test
    // A clean start on the first load only: the reload below must reopen this thread.
    if (!sessionStorage.getItem('e2e.m2')) {
      sessionStorage.setItem('e2e.m2', '1')
      localStorage.removeItem('sai.lastThreadId')
    }
  })
  await page.goto('/')

  // Words unique to this run: recall matches on shared words, so a quote reused
  // across runs would pull earlier highlights into the (truncated) mock echo.
  const tag = Date.now().toString(36)
  const quote = `zeta${tag} quill${tag}`
  const ask = page.getByRole('textbox', { name: 'Ask Sai…' })
  await ask.fill(`e2e ${quote}`)
  await ask.press('Enter')
  // HOME-ANSWER-RIGHT: the reply lands in the panel beside the orb.
  const panel = page.getByRole('complementary', { name: "Sai's answer" })
  await expect(panel.locator('.sai-msg--sai').filter({ hasText: quote })).toBeVisible({ timeout: 30_000 })
  // A highlight needs the message id, which only the full thread renders.
  await panel.getByRole('button', { name: /See the full chat/ }).click()

  // The mock provider echoes the question. The reply gets its stored id after one
  // re-read of the thread; only then is it highlightable (data-message-id).
  const reply = page.locator('.sn-chat-turn[data-message-id]').filter({ hasText: quote })
  await expect(reply).toBeVisible({ timeout: 30_000 })

  // Select the quote inside the rendered reply, as a person dragging would.
  await reply.locator('.sai-prose').evaluate((el, q) => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const at = (n.textContent ?? '').indexOf(q)
      if (at < 0) continue
      const r = document.createRange()
      r.setStart(n, at)
      r.setEnd(n, at + q.length)
      window.getSelection()!.removeAllRanges()
      window.getSelection()!.addRange(r)
      return
    }
    throw new Error('quote not in the reply')
  }, quote)
  await reply.locator('.sai-prose').dispatchEvent('mouseup')

  await page.getByRole('button', { name: 'Highlight', exact: true }).click()
  const sticky = page.getByRole('dialog', { name: 'New highlight' })
  await sticky.getByRole('textbox', { name: 'Your note' }).fill(`e2e note on ${quote}`)
  await sticky.getByRole('button', { name: 'Save to Knowledge' }).click()
  await expect(page.getByRole('status').filter({ hasText: '+1 highlight' })).toBeVisible({ timeout: 10_000 })
  return quote
}

test('a highlight saved from a reply is drawn again after reload', async ({ page }) => {
  const quote = await askAndHighlight(page)

  // Reload reopens the last thread (sai.lastThreadId); the mark and its pin come from the runtime.
  await page.reload()
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Chat' }).click()
  const pin = page.getByRole('button', { name: `Your highlight: ${quote}` })
  await expect(pin).toBeVisible({ timeout: 15_000 })
  expect(await page.evaluate(() => CSS.highlights.get('sai-hl')?.size ?? 0)).toBeGreaterThan(0)

  // The pin opens the highlight as a sticky note at the pin, with the person's note; Esc closes it.
  await pin.click()
  const note = page.getByRole('dialog', { name: 'Your highlight' })
  await expect(note.getByRole('textbox')).toHaveValue(`e2e note on ${quote}`)
  await expect(note.getByRole('button', { name: 'Close' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(note).toBeHidden()
  await expect(pin).toBeFocused()
})

// Counts metadata.excerpts_used (what recall put into the prompt), so it holds
// even though the mock provider never writes an [S#] marker.
test('the next related question shows "Used 1 of your highlights"', async ({ page }) => {
  const quote = await askAndHighlight(page)
  const ask = page.getByRole('textbox', { name: 'What would you like to think through?' })
  await ask.fill(`what did I note about ${quote}?`)
  await ask.press('Enter')
  const used = page.getByRole('button', { name: 'Used 1 of your highlights' })
  await expect(used).toBeVisible({ timeout: 30_000 })
  await used.click()
  await expect(page.getByRole('button', { name: `“${quote}”` })).toBeVisible()
})
