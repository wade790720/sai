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
})
