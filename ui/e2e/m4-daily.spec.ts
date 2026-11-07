import { expect, test, type APIRequestContext } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// M4 main flow (production plan §5 M4): Home → island → draft → confirm → tick →
// evening review with a learned sentence → Profile shows today's square and the sentence.

const API = process.env.E2E_API ?? 'http://127.0.0.1:8795'
const ORIGIN = { Origin: 'http://localhost:5173' } // the runtime's write guard accepts the UI origin only
const pad = (n: number) => String(n).padStart(2, '0')
const d = new Date()
const today = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`

/** A draft needs an APPLY highlight. This test creates its own, so it does not wait for m2. */
async function seedApplyHighlight(request: APIRequestContext) {
  const quote = `e2eapply${Date.now().toString(36)}`
  const sent = await request.post(`${API}/v1/chat`, {
    headers: ORIGIN,
    data: { input: `remember ${quote} for today`, client_turn_id: `e2e${Date.now()}` },
  })
  const chat = await sent.json()
  expect(sent.ok(), JSON.stringify(chat)).toBeTruthy()
  const threadId = chat.turn?.thread_id
  const messageId = chat.turn?.assistant_message_id
  expect(threadId, 'the chat did not name a thread').toBeTruthy()
  expect(messageId, 'the chat did not name the reply').toBeTruthy()
  const created = await request.post(`${API}/v1/highlights`, {
    headers: ORIGIN,
    data: {
      quote,
      note: 'e2e daily source',
      intent: 'APPLY',
      anchor: { kind: 'chat', thread_id: threadId, message_id: messageId, start: 0, end: 1, quote_hash: 'ignored' },
    },
  })
  const saved = await created.json()
  expect(created.ok(), JSON.stringify(saved)).toBeTruthy()
}

/** Seed this test's own highlight, then clear today's plan from an earlier run. */
async function prepare(request: APIRequestContext) {
  await seedApplyHighlight(request)
  const { plan } = await (await request.get(`${API}/v1/daily/${today}`)).json()
  if (plan) {
    // A DRAFT with no items is "no plan yet" on the island, so the draft button shows again.
    const res = await request.put(`${API}/v1/daily/${today}`, { headers: ORIGIN, data: { items: [], status: 'DRAFT', expected_revision: plan.revision } })
    expect(res.ok()).toBeTruthy()
  }
}

test('plan, tick and review today; Profile shows the day and the sentence', async ({ page, request }) => {
  await prepare(request)
  await skipFirstRun(page)
  await page.addInitScript((date) => {
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', date) // keep the 22:30 offer out of this flow
  }, today)
  await page.goto('/')

  const island = page.locator('.sn-d-island')
  await island.getByRole('button', { name: 'Daily Sync' }).click()
  await island.getByRole('button', { name: "Draft today's plan" }).click()

  // Every drafted item shows its source; the APPLY highlight is one of them.
  await expect(island.getByText("Sai's draft for today")).toBeVisible()
  // ADR-070: an item's basis is a button that opens the highlight.
  await expect(island.getByRole('button', { name: 'Basis: one of your highlights' }).first()).toBeVisible()
  await island.getByRole('button', { name: 'Confirm plan' }).click()
  await expect(island.getByText('Confirmed', { exact: true })).toBeVisible()

  // Three quick ticks run one after another on fresh revisions: no conflict, the last one wins.
  const first = island.getByRole('checkbox').first()
  await first.click()
  await first.click()
  await first.click()
  await expect(first).toBeChecked()
  await expect(island.locator('.sn-d-today')).toHaveText(/^Today 1\/\d$/)
  await expect.poll(async () => (await (await request.get(`${API}/v1/daily/${today}`)).json()).plan.items[0].done).toBe(true)
  await expect(page.getByRole('status').filter({ hasText: 'changed somewhere else' })).toHaveCount(0)

  // Esc closes the island and gives focus back to its button.
  const pill = island.getByRole('button', { name: 'Daily Sync' })
  await first.focus()
  await page.keyboard.press('Escape')
  await expect(pill).toHaveAttribute('aria-expanded', 'false')
  await expect(pill).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(pill).toHaveAttribute('aria-expanded', 'true')

  await island.getByRole('button', { name: /tonight's review/ }).click()
  const journal = page.getByRole('dialog', { name: 'Evening review' })
  const sentence = `e2e learned ${Date.now().toString(36)}: short plans finish.`
  await journal.getByRole('textbox', { name: 'One thing you learned' }).fill(sentence)
  // The energy scale is one radio group: arrow keys move the choice and the focus.
  await journal.getByRole('radio', { name: 'Energy 3 of 5' }).click()
  await page.keyboard.press('ArrowRight')
  const four = journal.getByRole('radio', { name: 'Energy 4 of 5' })
  await expect(four).toBeFocused()
  await expect(four).toHaveAttribute('aria-checked', 'true')
  await expect(journal.locator('[role="radio"][tabindex="0"]')).toHaveCount(1)
  // Focus stays in the dialog: Tab from the last control wraps to the first.
  await journal.getByRole('button', { name: 'Save review' }).focus()
  await page.keyboard.press('Tab')
  await expect(journal.getByRole('button', { name: 'Close' })).toBeFocused()
  await journal.getByRole('button', { name: 'Save review' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Review saved' })).toBeVisible()
  await expect(journal).toBeHidden()
  // Plan and review today: the island's last dot is full.
  await expect(island.locator('.sn-d-week i.today')).toHaveClass(/full/)

  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Profile' }).click()
  await expect(page.getByRole('heading', { name: 'Your year with Sai' })).toBeVisible()
  await expect(page.locator(`.sn-d-p-col i[data-date="${today}"]`)).toHaveClass(/\bl[1-4]\b/)
  await expect(page.getByText(sentence)).toBeVisible()

  // An inference Sai shows can be deleted (only after four reviews, so not on every Workspace).
  const learned = page.locator('.sn-d-p-learn')
  const n = await learned.count()
  if (n > 0) {
    await learned.first().getByRole('button', { name: 'Delete' }).click()
    await expect(page.getByRole('status').filter({ hasText: 'Deleted' })).toBeVisible()
    await expect(learned).toHaveCount(n - 1)
  }
})
