// Every journey in features/, ported from ui/e2e/smoke.spec.ts, with proof per step.
// Usage: node .claude/skills/verify/scripts/drive.mjs [journey ...]   (no names = all, in the order below)
//        env: VERIFY_RUN_ID, VERIFY_HEADED=1 to watch
// Journeys share one runtime and run in this order: later ones may see earlier ones' writes.
import fs from 'node:fs'
import path from 'node:path'
import { loadRun } from './_run.mjs'
import { expect, launchBrowser, openPage } from './_page.mjs'

const MOCK_REPLY = 'MOCK 回答：這是測試用的模擬模型。' // ui/e2e/fakeModel.mjs
// Only for framing the screenshot: a row that re-renders mid-scroll is not a failure.
const scrollTo = (locator) => locator.scrollIntoViewIfNeeded({ timeout: 5_000 }).catch(() => {})
const libraryCount = async (api) => ((await api('/v1/library')).body?.groups ?? []).reduce((n, g) => n + (g.count ?? 0), 0)

const JOURNEYS = {
  async 'first-run'({ page, goto, proof }) {
    await goto()
    const dialog = page.locator('.sn-set-modal')
    await expect(dialog.getByRole('heading', { name: 'Sai 是什麼' })).toBeVisible({ timeout: 120_000 })
    await expect(dialog.getByRole('img', { name: '第 1 步，共 4 步' })).toBeVisible()
    await proof('step-1')
    await dialog.getByRole('button', { name: '下一步', exact: true }).click()
    for (const step of [2, 3, 4]) {
      await expect(dialog.getByRole('img', { name: `第 ${step} 步，共 4 步` })).toBeVisible()
      await proof(`step-${step}`)
      await dialog.getByRole('button', { name: '略過', exact: true }).click()
    }
    await expect(dialog).toBeHidden()
    await proof('done', { themes: true })
  },

  async chat({ page, crumbs, goto, proof, api, meta }) {
    await goto()
    const question = `verify 問題 ${Date.now()}`
    const before = (await api('/v1/conversations?limit=500')).body?.count
    await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill(question)
    await proof('typed')
    await page.getByRole('button', { name: '↑' }).click()
    const thread = page.getByRole('region', { name: '對話內容' })
    await expect(thread.getByRole('heading', { name: question })).toBeVisible({ timeout: 30_000 })
    await expect(thread.getByText(MOCK_REPLY)).toBeVisible({ timeout: 60_000 })
    await expect(crumbs.getByRole('button', { name: '對話' })).toBeVisible()
    await proof('answered', { themes: true })
    const after = (await api('/v1/conversations?limit=500')).body
    const mine = after.threads.find((t) => t.title?.includes(question.slice(0, 12)))
    const text = JSON.stringify(mine ? (await api(`/v1/conversations/${mine.id}/messages`)).body : {})
    meta({ question, threads_before: before, threads_after: after.count, thread_id: mine?.id ?? null })
    if (!mine || !text.includes(question) || !text.includes(MOCK_REPLY)) throw new Error(`thread not stored (before ${before}, after ${after.count})`)
  },

  async 'library-import'({ page, side, goto, proof, api, meta }) {
    await goto()
    await side.getByRole('button', { name: '檔案庫' }).click()
    const name = `verify 匯入 ${Date.now()}`
    const before = await libraryCount(api)
    const pickFile = async () => {
      const chooser = page.waitForEvent('filechooser')
      await page.getByRole('button', { name: '匯入檔案', exact: true }).click()
      await (await chooser).setFiles({ name: `${name}.txt`, mimeType: 'text/plain', buffer: Buffer.from(`${name}：verify 匯入的一份原件。\n第二行。`) })
    }
    const summary = page.getByTestId('v85-lib-import-report').getByTestId('v85-lib-import-summary')
    const unplaced = page.getByTestId('v85-lib-unplaced')
    await pickFile()
    await expect(summary).toHaveText('匯入完成：新增 1 份原件，0 份已在檔案庫，0 份沒有匯入。', { timeout: 30_000 })
    await expect(unplaced.getByRole('button', { name: new RegExp(`^${name}`) })).toHaveCount(1)
    await proof('imported', { themes: true })
    await pickFile()
    await expect(summary).toHaveText('匯入完成：新增 0 份原件，1 份已在檔案庫，0 份沒有匯入。', { timeout: 30_000 })
    await expect(unplaced.getByRole('button', { name: new RegExp(`^${name}`) })).toHaveCount(1)
    await proof('imported-again')
    const after = await libraryCount(api)
    meta({ file: `${name}.txt`, sources_before: before, sources_after: after })
    if (after !== before + 1) throw new Error(`library count ${before} -> ${after}, expected +1`)
  },

  async 'library-refine'({ page, side, goto, proof }) {
    await goto()
    await side.getByRole('button', { name: '檔案庫' }).click()
    await page.getByRole('button', { name: /^行銷retention 0007 文章/ }).click()
    await expect(page.getByRole('heading', { name: /^行銷retention 0007/, level: 1 })).toBeVisible()
    await proof('source')
    await page.getByRole('button', { name: '提煉', exact: true }).click()
    await page.getByRole('checkbox', { name: '我同意把上面寫的內容送給模型' }).check()
    await proof('consent')
    await page.getByRole('button', { name: '送出並提煉' }).click()
    await page.getByRole('button', { name: '打開提煉稿' }).click({ timeout: 30_000 })
    const body = page.getByTestId('v85-refined-body')
    await expect(body.getByRole('heading', { name: '這是第 7 份來源的第 3 段', level: 5 })).toBeVisible({ timeout: 30_000 })
    await expect(body.getByText(/^這是第 7 份來源的第 0 段，/)).toBeVisible()
    await proof('refined', { themes: true })
  },

  async 'library-proposals'({ page, side, goto, proof, meta }) {
    await goto()
    const openProposals = async () => {
      await side.getByRole('button', { name: /^所有畫面/ }).click()
      await page.locator('#v84index').getByRole('button', { name: /^整理提議/ }).click()
      await expect(page.getByRole('heading', { name: 'Sai 的整理提議', level: 1 })).toBeVisible()
    }
    await openProposals()
    await page.getByRole('checkbox', { name: '我同意把上面寫的內容送給模型' }).check()
    await page.getByRole('button', { name: '送出並取得提議' }).click()
    const first = page.getByTestId('v85-proposal').first()
    await expect(first).toContainText('MOCK 提議', { timeout: 60_000 })
    await proof('proposed')
    const id = await first.getAttribute('data-proposal-id')
    const proposal = page.locator(`[data-proposal-id="${id}"]`)
    const accepted = page.waitForResponse((r) => r.url().endsWith(`/v1/library/proposals/${id}/accept`) && r.request().method() === 'POST')
    await proposal.getByRole('button', { name: '接受', exact: true }).click()
    if (!(await accepted).ok()) throw new Error(`accept ${id} failed`)
    await expect(proposal).toContainText('已接受')
    await proof('accepted', { themes: true })
    await page.reload()
    await openProposals()
    await expect(page.getByRole('heading', { name: /^提議 · \d+ 筆待決定$/, level: 3 })).toBeVisible({ timeout: 30_000 })
    await expect(proposal).toHaveCount(0)
    await proof('after-reload')
    meta({ proposal_id: id })
  },

  async 'library-claims'({ page, side, goto, proof }) {
    await goto()
    await side.getByRole('button', { name: '檔案庫' }).click()
    await expect(page.getByRole('heading', { name: '檔案庫的主張', level: 3 })).toBeVisible()
    const claim = page.getByText('這是第 0 份來源的第 0 段（甲）', { exact: true })
    const row = page.locator('div, li, article').filter({ has: claim }).filter({ has: page.getByRole('button', { name: '看證據（1）' }) }).last()
    await expect(row).toContainText('Sai 提出，你還沒表態')
    await scrollTo(claim)
    await proof('proposed')
    await row.getByRole('button', { name: '確認', exact: true }).click()
    await expect(row).toContainText('你已確認')
    await proof('confirmed', { themes: true })
    await page.reload()
    await side.getByRole('button', { name: '檔案庫' }).click()
    await expect(row).toContainText('你已確認', { timeout: 30_000 })
    await scrollTo(claim)
    await proof('after-reload')
  },

  async 'settings-keys'({ page, side, goto, proof, api, meta }) {
    await goto()
    await side.getByRole('button', { name: '設定' }).click()
    const outbound = page.getByRole('region', { name: '哪些東西會離開你的電腦' })
    await outbound.getByRole('textbox', { name: '貼上你的 Tavily API 金鑰' }).fill('tvly-verify-not-a-real-key-0000')
    await outbound.getByRole('button', { name: '儲存', exact: true }).click()
    const remove = outbound.getByRole('button', { name: '移除 Tavily 金鑰' })
    await expect(remove).toBeVisible({ timeout: 20_000 })
    await scrollTo(outbound)
    await proof('saved', { themes: true })
    const saved = JSON.stringify((await api('/v1/providers/keys')).body)
    await remove.click()
    await expect(remove).toBeHidden({ timeout: 20_000 })
    await expect(outbound.getByRole('textbox', { name: '貼上你的 Tavily API 金鑰' })).toBeVisible()
    await proof('removed')
    meta({ key_leaked_in_api: saved.includes('tvly-verify-not-a-real-key') })
    if (saved.includes('tvly-verify-not-a-real-key')) throw new Error('/v1/providers/keys returned the key value')
  },

  async theme({ page, crumbs, goto, proof }) {
    await goto()
    const root = page.locator('[data-theme]').first()
    const toggle = page.getByRole('button', { name: '切換深色/淺色（T）' })
    const first = await root.getAttribute('data-theme')
    const other = first === 'dark' ? 'light' : 'dark'
    const background = () => root.evaluate((el) => getComputedStyle(el).backgroundColor)
    const before = await background()
    await proof(first)
    await toggle.click()
    await expect(root).toHaveAttribute('data-theme', other)
    await expect.poll(background).not.toBe(before)
    await proof(other)
    await page.reload()
    await expect(crumbs.getByRole('button')).toHaveText(['Sai', '今天'], { timeout: 30_000 })
    await expect(root).toHaveAttribute('data-theme', other)
    await proof(`${other}-after-reload`)
    await toggle.click()
    await expect(root).toHaveAttribute('data-theme', first)
  },

  async navigation({ page, side, crumbs, goto, proof }) {
    await goto()
    for (const name of ['對話', '檔案庫', '週回顧', '關於你', '星圖', '設定', '今天']) {
      await expect(async () => {
        await side.getByRole('button', { name: new RegExp(`^${name}`) }).click()
        await expect(crumbs.getByRole('button')).toHaveText(['Sai', name], { timeout: 2_000 })
      }).toPass({ timeout: 20_000 })
      await proof(name, { themes: true })
    }
    await side.getByRole('button', { name: /^所有畫面/ }).click()
    await expect(page.getByRole('button', { name: '關閉畫面索引' })).toBeVisible()
    await proof('index')
    await page.keyboard.press('Escape')
    await expect(page.getByRole('button', { name: '關閉畫面索引' })).toBeHidden()
    await expect(crumbs.getByRole('button')).toHaveText(['Sai', '今天'])
  },

  async 'about-you'({ page, side, goto, proof }) {
    const note = `verify 筆記 ${Date.now()}：我喜歡在早上讀書。`
    await goto()
    await side.getByRole('button', { name: '關於你' }).click()
    await page.getByRole('tab', { name: '你認識的你' }).click()
    await page.getByRole('textbox', { name: '你認識的你' }).click()
    const saved = page.waitForResponse((r) => r.url().endsWith('/v1/about-you/note') && r.request().method() === 'PUT' && r.ok())
    await page.keyboard.type(note)
    await saved
    await expect(page.getByRole('tabpanel', { name: '你認識的你' }).getByRole('status')).toHaveText('已儲存')
    await proof('saved', { themes: true })
    await page.reload()
    await page.getByRole('tab', { name: '你認識的你' }).click()
    await expect(page.getByRole('textbox', { name: '你認識的你' })).toContainText(note)
    await proof('after-reload')
  },
}

const names = process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(JOURNEYS)
const unknown = names.filter((n) => !JOURNEYS[n])
if (unknown.length) throw new Error(`Unknown journey: ${unknown.join(', ')}. Known: ${Object.keys(JOURNEYS).join(', ')}`)

const run = loadRun()
const browser = await launchBrowser()
const results = []
for (const name of names) {
  const started = Date.now()
  const ctx = await openPage(browser, name, { firstRun: name === 'first-run' })
  let error = null
  try {
    await JOURNEYS[name](ctx)
  } catch (err) {
    error = String(err.message ?? err).split('\n').slice(0, 6).join('\n')
    await ctx.proof('FAILED').catch(() => {})
  }
  await ctx.context.close()
  const seconds = Math.round((Date.now() - started) / 100) / 10
  results.push({ journey: name, ok: !error, seconds, error })
  console.log(`${error ? 'FAIL' : 'PASS'} ${name} (${seconds}s)${error ? `\n     ${error.replace(/\n/g, '\n     ')}` : ''}`)
}
await browser.close()

fs.writeFileSync(path.join(run.evidence, 'summary.json'), JSON.stringify({ run: run.id, results }, null, 2))
const failed = results.filter((r) => !r.ok).length
console.log(`${results.length - failed}/${results.length} passed. Evidence: ${run.evidence}`)
process.exit(failed ? 1 : 0)
