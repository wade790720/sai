import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { skipFirstRun } from './firstRun'

// LIB-IDEAL-002 (written by the independent tester, made self-contained by the executor):
// a PDF re-imported at the same path with new bytes is one catalog entry, its source page
// lists both versions, and an essence quote shows page and paragraph.
// Isolated sandbox runtime only (playwright.config.ts). Never :8787.

const TAG = Date.now().toString(36)
const TOPIC = `RevDocs${TAG}`

/** A one-font, text-layer PDF with correct xref offsets; one string per page. */
function pdf(pages: string[]): Buffer {
  const objs: string[] = ['<< /Type /Catalog /Pages 2 0 R >>', '', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
  const kids: string[] = []
  for (const text of pages) {
    const stream = `BT /F1 12 Tf 72 720 Td (${text.replace(/[\\()]/g, (c) => `\\${c}`)}) Tj ET`
    objs.push(`<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`)
    const content = objs.length
    objs.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${content} 0 R >>`)
    kids.push(`${objs.length} 0 R`)
  }
  objs[1] = `<< /Type /Pages /Kids [${kids.join(' ')}] /Count ${kids.length} >>`
  let out = '%PDF-1.4\n'
  const offsets: number[] = []
  objs.forEach((body, i) => {
    offsets.push(out.length)
    out += `${i + 1} 0 obj\n${body}\nendobj\n`
  })
  const xref = out.length
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${offsets.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`).join('')}`
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`
  return Buffer.from(out, 'latin1')
}

function drop(text: string, name = 'report.pdf'): string {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-e2e-lib002-'))
  const file = path.join(root, TOPIC, name)
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.writeFileSync(file, pdf([text, 'Second page about staffing and hiring plans.']))
  return path.join(root, TOPIC)
}

test('one entry per document, a version list, and a page and paragraph locator', async ({ page }) => {
  page.on('request', (req) => {
    if (/:8787\/|\[::1\]:5173/.test(req.url())) throw new Error(`isolated runtime only, refused ${req.url()}`)
  })
  await skipFirstRun(page)
  await page.addInitScript(() => {
    if (!localStorage.getItem('sai.ui.locale')) localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
  })
  const second = 'Quarterly report, second version with changes.'
  // The third drop is the second version's bytes under another name: a same-content copy.
  for (const dir of [drop('Quarterly report, first version of the text.'), drop(second), drop(second, 'report-copy.pdf')]) {
    await page.goto('/')
    await expect(page.getByRole('button', { name: 'Folder', exact: true })).toBeVisible({ timeout: 20_000 })
    await page.getByTestId('composer-folder').setInputFiles(dir)
    await expect(page.getByTestId('col-summary')).toHaveAttribute('data-readable', '1', { timeout: 30_000 })
  }
  await page.goto('/?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  await page.locator(`[data-testid="lib-topic"][data-topic="${TOPIC}"]`).first().click()
  const rows = page.locator(`[data-testid="lib-source"][data-topic="${TOPIC}"]`)
  await expect(rows).toHaveCount(1) // two versions and a copy are one document
  await rows.first().click()
  const revs = page.getByTestId('lib-revisions')
  await expect(revs).toBeVisible()
  await expect(revs.getByTestId('lib-revision-current')).toHaveText('version 2') // the latest opens by default
  await expect(page.getByTestId('lib-same-content')).toContainText('report-copy.pdf')
  await revs.locator('button').click()
  await expect(revs.getByTestId('lib-revision-current')).toHaveText('version 1')
  await expect(page.getByTestId('lib-page-summary')).toContainText('first version')

  await page.getByTestId('lib-essence-source').click()
  await page.locator('.sn-lib-ev-why summary').first().click()
  await expect(page.getByTestId('lib-quote-locator').first()).toHaveText('page 1 · paragraph 1')

  await page.evaluate(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/?view=knowledge')
  await page.getByTestId('k-pane-library').click()
  await page.locator(`[data-testid="lib-topic"][data-topic="${TOPIC}"]`).first().click()
  await rows.first().click()
  await expect(page.getByTestId('lib-revisions').getByTestId('lib-revision-current')).toHaveText('第 2 版')
  await page.getByTestId('lib-essence-source').click()
  await page.locator('.sn-lib-ev-why summary').first().click()
  await expect(page.getByTestId('lib-quote-locator').first()).toHaveText('第 1 頁 · 第 1 段')
})
