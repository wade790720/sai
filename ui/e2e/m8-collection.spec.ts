import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { skipFirstRun } from './firstRun'

// INTAKE-ONEFLOW-001 + INTAKE-GROWTH-CONSENT-001: drop, tick growth consent, confirm split.
// Knowledge shelves (and may grow). Personal waits. Synthetic only. Isolated --sandbox. Never :8787.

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

test('a dropped folder shelves Knowledge and waits on Personal', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // no 22:30 review offer mid-test
  })
  await page.goto('/')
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

  const progress = card.getByTestId('col-progress')
  // After inventory only: Knowledge is still staged until 「確認分流」 (growth consent rides with it).
  await expect(progress).toHaveAttribute('data-staged', '3', { timeout: 30_000 })
  await expect(progress).toHaveAttribute('data-waiting', '2')
  await expect(progress).toHaveAttribute('data-unreadable', '0')
  await expect(card.getByRole('button', { name: 'Activate this folder' })).toHaveCount(0)
  await expect(card.getByRole('button', { name: 'Activate all' })).toHaveCount(0)

  // INTAKE-GROWTH-CONSENT-001: tick the same growth consent beside confirm, then confirm the split.
  const consent = card.getByTestId('activate-consent')
  await expect(consent).toBeVisible({ timeout: 30_000 })
  await expect(consent.getByTestId('activate-consent-disclosure')).toBeVisible({ timeout: 30_000 })
  await consent.getByTestId('activate-consent-agree').check()

  await card.getByTestId('col-confirm').click()
  await expect(card.getByText('2 sent to Personal Context as candidates for you to confirm')).toBeVisible()
  await expect(card.getByTestId('col-all-active')).toHaveText('All Knowledge is active (3)', { timeout: 30_000 })
  await expect(card.getByTestId('col-progress')).toHaveAttribute('data-shelved', '3')
})
