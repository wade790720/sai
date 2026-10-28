import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

// KNOWLEDGE-LIBRARY-002: drop a synthetic folder, open the library tab, see domain → topic,
// move one source onto the other topic, reload, and find it still there.
// Isolated runtime only (playwright.config.ts). Never :8787, never the person's data.

// Unique per run: the isolated runtime keeps what earlier specs (m8) dropped.
const TAG = Date.now().toString(36)
const COURSE = `Course${TAG}`
const BOOKS = `Books${TAG}`
const filler = '這一段是測試用的正文，讓頁面有足夠的字可以讀。'.repeat(8)

function fixture(): string {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-e2e-library-'))
  const put = (rel: string, data: string) => {
    const file = path.join(root, 'drop', rel)
    fs.mkdirSync(path.dirname(file), { recursive: true })
    fs.writeFileSync(file, data)
  }
  put(`${COURSE}/01 lesson.md`, `# Lesson one\n\nPrompts for video. ${filler}`)
  put(`${BOOKS}/pricing.md`, `# Pricing notes\n\nA shelf of prices. ${filler}`)
  return path.join(root, 'drop')
}

test('a dropped folder shows two catalog levels, and a move survives reload', async ({ page }) => {
  page.on('request', (req) => {
    if (/:8787\//.test(req.url())) throw new Error(`isolated runtime only, refused ${req.url()}`)
  })
  await page.addInitScript(() => {
    localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
  })
  await page.goto('/next')
  await expect(page.getByRole('button', { name: 'Folder', exact: true })).toBeVisible({ timeout: 20_000 })
  await page.getByTestId('composer-folder').setInputFiles(fixture())
  await expect(page.getByTestId('col-summary')).toHaveAttribute('data-readable', '2', { timeout: 30_000 })

  await page.goto('/next?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  await expect(page.getByTestId('lib-tree')).toHaveAttribute('data-levels', '2')
  await expect(page.locator('[data-testid="lib-domain"][data-domain="未分類"]')).toBeVisible()
  await expect(page.locator(`[data-testid="lib-topic"][data-topic="${COURSE}"]`)).toBeVisible()
  await expect(page.locator(`[data-testid="lib-topic"][data-topic="${BOOKS}"]`)).toBeVisible()

  await page.locator(`[data-testid="lib-topic"][data-topic="${COURSE}"]`).click()
  const row = page.locator(`[data-testid="lib-source"][data-topic="${COURSE}"]`)
  await expect(row).toHaveCount(1)
  const title = await row.getAttribute('data-title')
  expect(title).toBeTruthy()
  await row.click()
  await page.getByTestId('lib-move-topic').click()
  await page.getByRole('option', { name: BOOKS, exact: true }).click()
  await page.getByTestId('lib-move').click()
  const moved = page.locator(`[data-testid="lib-source"][data-title=${JSON.stringify(title)}]`)
  await expect(moved).toHaveAttribute('data-topic', BOOKS)

  await page.goto('/next?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  await page.locator(`[data-testid="lib-topic"][data-topic="${BOOKS}"]`).click()
  await expect(page.locator(`[data-testid="lib-source"][data-title=${JSON.stringify(title)}]`)).toHaveAttribute('data-topic', BOOKS)

  // Owner 2026-10-28: a source can also sit directly under the domain, without a topic.
  await page.locator(`[data-testid="lib-source"][data-title=${JSON.stringify(title)}]`).click()
  await page.getByTestId('lib-move-topic').click()
  await page.getByRole('option', { name: '(directly in this domain)', exact: true }).click()
  await page.getByTestId('lib-move').click()
  await page.goto('/next?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  // It shows in the catalog under the domain, and a click opens its page.
  const direct = page.locator('[data-testid="lib-direct-source"][data-domain="未分類"]').filter({ hasText: title! })
  await expect(direct).toHaveCount(1)
  await direct.click()
  await expect(page.getByTestId('lib-page').locator('h3')).toHaveText(title!)
  await page.locator('[data-testid="lib-domain"][data-domain="未分類"]').click()
  await expect(page.locator(`[data-testid="lib-source"][data-title=${JSON.stringify(title)}]`)).toHaveAttribute('data-topic', '')
})

// LIBRARY-REORG-001: organize -> accept all -> reload: shelf, name and code stay, and the code finds it.
// Needs the scripted sandbox runtime (python -m sai.runtime.server --sandbox); the plain --mock
// provider does not answer with proposals, so this test skips there instead of passing.
test('organize the library: accept all, reload, find by code', async ({ page }) => {
  page.on('request', (req) => {
    if (/:8787\//.test(req.url())) throw new Error(`isolated runtime only, refused ${req.url()}`)
  })
  await page.addInitScript(() => {
    localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
  })
  await page.goto('/next')
  await expect(page.getByRole('button', { name: 'Folder', exact: true })).toBeVisible({ timeout: 20_000 })
  await page.getByTestId('composer-folder').setInputFiles(fixture())
  await expect(page.getByTestId('col-summary')).toHaveAttribute('data-readable', '2', { timeout: 30_000 })

  await page.goto('/next?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  await page.getByTestId('lib-reorg').click()
  await expect(page.getByTestId('lib-reorg-run')).toBeDisabled()  // no consent, nothing is sent
  // ADR-081: the consent names the provider and the number of sources before anything is sent.
  await expect(page.getByTestId('lib-reorg-disclosure')).toHaveAttribute('data-provider', /.+/)
  await expect(page.getByTestId('lib-reorg-disclosure')).toHaveAttribute('data-count', /^[1-9][0-9]*$/)
  await page.getByTestId('lib-reorg-consent').check()
  // LIBRARY-JOBS-001: the run is a job under a one-call, 24-hour grant; the panel follows it.
  const grantMade = page.waitForResponse((res) => res.url().endsWith('/v1/library/grants') && res.status() === 201)
  await page.getByTestId('lib-reorg-run').click()
  const grant = (await (await grantMade).json()).grant
  expect(grant.max_calls).toBe(1)
  const job = page.getByTestId('lib-job')
  await expect(job).toHaveAttribute('data-state', /SUCCEEDED|FAILED/, { timeout: 30_000 })
  test.skip((await job.getAttribute('data-reason')) === 'not_json', 'the --mock provider gives no proposals; run against --sandbox')
  await expect(job).toHaveAttribute('data-state', 'SUCCEEDED')
  await expect(page.getByTestId('lib-proposal').first()).toBeVisible()
  await page.getByTestId('lib-reorg-accept-all').click()
  await expect(page.getByTestId('lib-proposal')).toHaveCount(0)

  await page.reload()
  await page.getByTestId('k-pane-library').click()
  const coded = page.locator('[data-testid="lib-source"]:not([data-code=""])')
  await expect(coded.first()).toBeVisible()
  const code = await coded.first().getAttribute('data-code')
  const title = await coded.first().getAttribute('data-title')
  expect(code).toMatch(/^\d{2}\.\d{2}$/)
  await page.getByTestId('lib-search').fill(code ?? '')
  await expect(page.locator(`[data-testid="lib-source"][data-code="${code}"]`)).toHaveAttribute('data-title', title ?? '')
})

// LIBRARY-EVIDENCE-001: an essence shows one label per sentence and checked conflicts.
// The sandbox's MOCK reply produces every outcome; a plain --mock runtime gives no essence, so it skips there.
test('essence sentences carry evidence labels', async ({ page }) => {
  page.on('request', (req) => {
    if (/:8787\//.test(req.url())) throw new Error(`isolated runtime only, refused ${req.url()}`)
  })
  await page.addInitScript(() => {
    localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
  })
  await page.goto('/next')
  await expect(page.getByRole('button', { name: 'Folder', exact: true })).toBeVisible({ timeout: 20_000 })
  await page.getByTestId('composer-folder').setInputFiles(fixture())
  await expect(page.getByTestId('col-summary')).toHaveAttribute('data-readable', '2', { timeout: 30_000 })

  await page.goto('/next?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  await page.locator(`[data-testid="lib-topic"][data-topic="${COURSE}"]`).first().click()
  // Owner 2026-10-28: the topic-level trigger is gone; a source's essence runs from its page.
  await page.locator('[data-testid="lib-source"]').first().click()
  const answer = page.waitForResponse((res) => res.url().endsWith('/v1/essence') && res.request().method() === 'POST')
  await page.getByTestId('lib-essence-source').click()
  const body = await (await answer).json()
  test.skip(!body.ok, 'no scripted essence on this runtime; run against --sandbox')
  const labels = page.getByTestId('lib-evidence')
  await expect(labels).toHaveCount(3)
  expect(await labels.evaluateAll((els) => els.map((el) => el.getAttribute('data-label')))).toEqual(
    ['SUPPORTED', 'INFERRED', 'INSUFFICIENT'])
  // SUPPORTED never claims "verified": its hint says it is a quote check only.
  await expect(labels.first()).toHaveAttribute('title', /quote check only/)
})

// Owner 2026-10-28: switching shelves leaves nothing from the previous view on screen.
test('switching shelves clears the previous view', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
  })
  await page.goto('/next?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  const topics = page.getByTestId('lib-topic')
  await topics.first().waitFor({ timeout: 10_000 }).catch(() => undefined)
  test.skip((await topics.count()) < 2, 'needs two shelves (run after the tests above)')
  await topics.nth(0).click()
  await page.locator('[data-testid="lib-source"]').first().click()
  await page.getByTestId('lib-essence-source').click()
  await page.getByTestId('lib-search').fill('x')
  await page.getByTestId('lib-reorg').click()
  await expect(page.getByTestId('lib-page')).toBeVisible()
  await topics.nth(1).click()
  await expect(page.getByTestId('lib-page')).toHaveCount(0)
  await expect(page.getByTestId('lib-reorg-panel')).toHaveCount(0)
  await expect(page.getByTestId('lib-search')).toHaveValue('')
  // Owner 2026-10-28: the topic essence is a clear button that says how many sources it reads.
  await expect(page.getByTestId('lib-essence-topic')).toHaveText(/^Extract this topic \(\d+ sources\)$/)
  // No essence from the previous source: either none, or this shelf's own saved one.
  await page.waitForTimeout(1500)
  const cited = await page.locator('[data-testid="lib-essence"] .sn-lib-cite').allTextContents()
  const listed = await page.locator('[data-testid="lib-source"]').evaluateAll((els) => els.map((el) => el.getAttribute('data-title')))
  for (const title of cited) expect(listed).toContain(title)
})

// Owner 2026-10-28: the Owner changes a source's display name; the original title stays.
test('rename a source by hand', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
  })
  await page.goto('/next?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  const first = page.locator('[data-testid="lib-source"]').first()
  await first.waitFor({ timeout: 10_000 }).catch(() => undefined)
  test.skip((await first.count()) === 0, 'needs a source (run after the tests above)')
  await first.click()
  const name = `Renamed ${TAG}`
  await page.getByTestId('lib-rename').click()
  await page.getByTestId('lib-rename-input').fill(name)
  await page.getByTestId('lib-rename-save').click()
  await expect(page.getByTestId('lib-page').locator('h3')).toHaveText(name)
  await expect(page.getByTestId('lib-page-code')).toContainText('Original')
  await expect(page.locator(`[data-testid="lib-source"][data-title=${JSON.stringify(name)}]`)).toHaveCount(1)
})
