import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

// INTAKE-COLLECTION-001: drop a folder on the home composer → inventory → confirm the split →
// activate one folder → activate the rest. Synthetic files only, written to a temp folder here.
// Runs against an isolated runtime only (see playwright.config.ts). Never :8787.

const JPEG = Buffer.from([0xff, 0xd8, 0xff, 0xe0, ...new Array(64).fill(0)])
const filler = '這一段是測試用的正文，讓頁面有足夠的字可以讀。'.repeat(10)

function fixture(): string {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-e2e-collection-'))
  const put = (rel: string, data: string | Buffer) => {
    const file = path.join(root, 'drop', rel)
    fs.mkdirSync(path.dirname(file), { recursive: true })
    fs.writeFileSync(file, data)
  }
  put('Course/01 lesson.md', `# Lesson one\n\nPrompts for video. ${filler}`)
  put('Course/02 lesson.md', `# Lesson two\n\nCloning a voice. ${filler}`)
  put('Books/pricing.html', `<html><head><title>Pricing notes</title></head><body><nav>NAV</nav><h1>Pricing notes</h1><p>${filler}</p><img src="img/c0.jpg" alt="chart"></body></html>`)
  put('Books/img/c0.jpg', JPEG)
  put('my-plan.md', `# My plan\n\nSix stages. ${filler}`)
  put('style/s1.jpg', JPEG)
  return path.join(root, 'drop')
}

test('a dropped folder: inventory, split, activate one folder, then the rest', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // no 22:30 review offer mid-test
  })
  await page.goto('/next')
  await expect(page.getByRole('button', { name: 'Folder', exact: true })).toBeVisible({ timeout: 20_000 })

  await page.getByTestId('composer-folder').setInputFiles(fixture())
  const card = page.getByTestId('collection-card')
  await expect(card).toBeVisible()

  // Inventory: 4 readable (2 lessons, the page, the plan), 1 figure; the plan and the style image are Personal Context proposals.
  const summary = card.getByTestId('col-summary')
  await expect(summary).toHaveAttribute('data-readable', '4', { timeout: 30_000 })
  await expect(summary).toHaveAttribute('data-figures', '1')
  await expect(card.getByTestId('col-folder-Course')).toContainText('Course')
  await expect(card.locator('.col-row.is-personal')).toHaveCount(2)

  // Nothing activates before the split is confirmed.
  await expect(card.getByRole('button', { name: 'Activate this folder' })).toHaveCount(0)
  await card.getByTestId('col-confirm').click()
  await expect(card.getByText('2 sent to Personal Context as candidates for you to confirm')).toBeVisible()

  await card.getByTestId('col-folder-Course').getByRole('button', { name: 'Activate this folder' }).click()
  await expect(card.getByTestId('col-folder-Course').getByText('Active', { exact: true })).toBeVisible({ timeout: 30_000 })
  await expect(card.getByTestId('col-folder-Books').getByRole('button', { name: 'Activate this folder' })).toBeVisible()

  await card.getByTestId('col-activate-all').click()
  await expect(card.getByTestId('col-all-active')).toHaveText('All Knowledge is active (3)', { timeout: 30_000 })
})
