import { expect, test } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// M6a (production plan §5 M6): Growth opens from the orbit's Experience part and from Profile,
// shows only real data, and says plainly that nothing changes Sai.

const API = process.env.E2E_API ?? 'http://127.0.0.1:8795'

test.beforeEach(async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // keep the 22:30 offer away
  })
})

test('Growth from the orbit shows the honest state of the isolated Workspace', async ({ page, request }) => {
  const outcomes = (await (await request.get(`${API}/v1/outcomes?limit=100`)).json()).outcomes as { origin: string; result: string; created_at: string }[]
  const proposals = (await (await request.get(`${API}/v1/proposals`)).json()).proposals as unknown[]

  await page.goto('/')
  await page.locator('.sn-orbit [data-id="experience"]').click()
  await expect(page.getByRole('heading', { name: 'Growth', level: 1 })).toBeVisible()
  await expect(page.getByRole('note')).toContainText("Nothing on this page changes Sai's code")

  // M6b: the Skills card leads to the Skills page instead of inventing skills here.
  await expect(page.getByRole('region', { name: 'Skills' }).getByRole('button', { name: /^Open Skills/ })).toBeVisible()
  const props = page.getByRole('region', { name: 'Adjustment proposals' })
  if (proposals.length === 0) await expect(props).toContainText('No proposals.')
  await expect(props).toContainText('Approving records your decision only')

  // An M4 evening review leaves a REFLECTION outcome: it shows labelled as a review reflection.
  const reflection = outcomes.filter((o) => o.origin === 'DAILY_REVIEW').sort((a, b) => b.created_at.localeCompare(a.created_at))[0]
  const list = page.getByRole('region', { name: 'Outcomes' })
  if (reflection) {
    const row = list.locator('.sn-g-row').filter({ hasText: reflection.result })
    await expect(row).toHaveCount(1)
    await expect(row.locator('.sn-g-chip')).toHaveText('Review reflection')
  } else {
    await expect(list).toContainText('No outcomes yet.')
  }
})

test('Growth opens from Profile', async ({ page }) => {
  await page.goto('/')
  await page.locator('[data-dock="profile"]').click()
  await page.getByRole('button', { name: /^Growth/ }).click()
  await expect(page.getByRole('heading', { name: 'Growth', level: 1 })).toBeVisible()
  await expect(page.locator('.sn-crumbs')).toContainText('Growth')
})

// The isolated Workspace has no proposal (a self review needs repeated failures), so this one is stubbed:
// it checks the wiring of the one human action, PATCH status, without writing test data.
test('approving a proposal sends only the decision and says nothing changed', async ({ page }) => {
  const proposal = {
    id: 'prop_e2e', created_at: new Date().toISOString(), source_review_id: 'rev_e2e', source_run_ids: ['run_a', 'run_b'],
    observation: 'Two runs failed the same way.', proposed_change: 'Ask before a long answer.', target_scope: 'WORKFLOW',
    expected_benefit: '', risk: 'Slower first reply.', confidence: 0.6, status: 'PROPOSED',
  }
  let sent: unknown = null
  await page.route('**/v1/proposals/prop_e2e', async (route) => {
    sent = route.request().postDataJSON()
    proposal.status = 'APPROVED'
    await route.fulfill({ json: { ok: true, item: proposal } })
  })
  await page.route('**/v1/proposals?*', (route) => route.fulfill({ json: { ok: true, count: 1, proposals: [proposal] } }))

  await page.goto('/')
  await page.locator('.sn-orbit [data-id="experience"]').click()
  const props = page.getByRole('region', { name: 'Adjustment proposals' })
  await expect(props).toContainText('Ask before a long answer.')
  await expect(props).toContainText('Waiting for you')
  await props.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Your approval is recorded. Nothing was changed.' })).toBeVisible()
  expect(sent).toEqual({ status: 'APPROVED' })
  await expect(props).toContainText('Approved')
  await expect(props.getByRole('button', { name: 'Approve' })).toHaveCount(0)
})
