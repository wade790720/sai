import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// M7 (ADR-069): start the sandbox from Settings → banner and demo data → tour steps 1-4 → exit.
// Runs LATER against an isolated setup only (see playwright.config.ts): the person's runtime on
// :8795 with an isolated SAI_ROOT, which starts the sandbox runtime on its own port. Never :8787.

const API = process.env.E2E_API ?? 'http://127.0.0.1:8795'

test.beforeEach(async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // keep the 22:30 offer away
    // A clean start on the first load only; later loads must keep sandbox mode and the tour step.
    if (!sessionStorage.getItem('e2e.m7')) {
      sessionStorage.setItem('e2e.m7', '1')
      localStorage.removeItem('sai.sandbox')
      localStorage.removeItem('sai.sandbox.tour')
      localStorage.removeItem('sai.lastThreadId')
    }
  })
})

test.afterEach(async ({ request }) => {
  // Leave no sandbox process behind, whatever the test did.
  await request.post(`${API}/v1/sandbox/stop`, { data: {} }).catch(() => undefined)
})

test('sandbox: start, banner, tour steps 1-4 on demo data, exit', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Settings' }).click()
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sandbox', exact: true }) })
  await section.getByRole('button', { name: 'Try the sandbox' }).click()
  await expect(section.getByRole('status')).toHaveText('Starting the sandbox…')

  // The page reloads into Home on the sandbox runtime, which is not the person's.
  const banner = page.getByRole('region', { name: 'Sandbox · demo data, separate from yours' })
  await expect(banner).toBeVisible({ timeout: 30_000 })
  const port = await page.evaluate(() => localStorage.getItem('sai.sandbox'))
  expect(port).toMatch(/^\d+$/)
  expect(port).not.toBe('8795')

  // Step 1: Home orbit and Sai Core, a centered spotlight and a step card.
  const card = page.getByRole('dialog', { name: 'Home' })
  await expect(card).toBeVisible()
  await expect(card).toContainText('Step 1 of 12')
  await expect(page.locator('.sn-tour-spot')).toBeVisible()
  await card.getByRole('button', { name: 'Next' }).click()

  // Step 2: the tour asks the demo question. The reply lands in the home answer panel,
  // which is what moves the step on; the highlight step then opens the full thread.
  const ask = page.getByRole('dialog', { name: 'Ask a question' })
  const panelSawReply = page.waitForFunction(() => {
    const panel = document.querySelector('aside.sn-answer')
    return !!panel && (panel.textContent ?? '').includes('Demo reply')
  })
  await ask.getByRole('button', { name: /Ask it for me/ }).click()
  await panelSawReply
  const reply = page.locator('.sn-chat-turn[data-message-id]').last()
  await expect(reply).toBeVisible({ timeout: 30_000 })
  await expect(reply).toContainText('Demo reply')

  // Step 3: select words in the reply → Highlight → save; the step moves on when the pin appears.
  const hl = page.getByRole('dialog', { name: 'Keep a highlight' })
  await expect(hl).toBeVisible({ timeout: 10_000 })
  await reply.locator('.sai-prose').evaluate((el) => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const text = n.textContent ?? ''
      const m = /\S+\s+\S+\s+\S+/.exec(text)
      if (!m) continue
      const r = document.createRange()
      r.setStart(n, m.index)
      r.setEnd(n, m.index + m[0].length)
      window.getSelection()!.removeAllRanges()
      window.getSelection()!.addRange(r)
      return
    }
    throw new Error('no words to select in the reply')
  })
  await reply.locator('.sai-prose').dispatchEvent('mouseup')
  await page.getByRole('button', { name: 'Highlight', exact: true }).click()
  await page.getByRole('dialog', { name: 'New highlight' }).getByRole('button', { name: 'Save to Knowledge' }).click()

  // Step 4: the seeded highlights were recalled into the reply ("Used n of your highlights").
  const used = page.getByRole('dialog', { name: 'What Sai used' })
  await expect(used).toBeVisible({ timeout: 15_000 })
  await expect(reply.getByRole('region', { name: 'Related to you' })).toContainText(/Related to you \(\d+\)/)
  await expect(reply.getByRole('button', { name: /Used \d+ of your highlights/ })).toBeVisible()

  // The step is kept: a reload resumes the tour at step 4.
  await page.reload()
  await expect(page.getByRole('dialog', { name: 'What Sai used' })).toBeVisible({ timeout: 15_000 })

  // Esc skips the tour; Exit goes back to the person's runtime.
  await page.getByRole('dialog', { name: 'What Sai used' }).focus()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'What Sai used' })).toBeHidden()
  await banner.getByRole('button', { name: 'Exit' }).click()
  await expect(banner).toBeHidden({ timeout: 15_000 })
  expect(await page.evaluate(() => localStorage.getItem('sai.sandbox'))).toBeNull()
})
