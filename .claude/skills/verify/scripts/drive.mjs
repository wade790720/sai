// Usage: node .claude/skills/verify/scripts/drive.mjs [journey ...]   (no names = all, in the order below)
//        env: VERIFY_RUN_ID, VERIFY_HEADED=1 to watch
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import { loadRun } from './_run.mjs'
import { expect, launchBrowser, openPage } from './_page.mjs'

const MOCK_REPLY = 'MOCK 回答：這是測試用的模擬模型。'
const MOCK_IMAGE_TEXT = 'MOCK 圖上文字：總額 NT$ 1,280'
const PNG_8PX = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAFUlEQVR4nGP8//8/AzbAhFV00EoAAFbUAw037MyjAAAAAElFTkSuQmCC', 'base64')

function scannedPdf(tag, pages) {
  const objs = ['<< /Type /Catalog /Pages 2 0 R >>', null]
  const kids = []
  for (let i = 0; i < pages; i++) {
    const n = objs.length + 1
    objs.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /XObject << /Im0 ${n + 1} 0 R >> >> /Contents ${n + 2} 0 R >>`)
    objs.push(`<< /Type /XObject /Subtype /Image /Width 8 /Height 8 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 64 >>\nstream\n${String.fromCharCode(200 - i * 30).repeat(64)}\nendstream`)
    const draw = 'q 200 0 0 200 0 0 cm /Im0 Do Q'
    objs.push(`<< /Length ${draw.length} >>\nstream\n${draw}\nendstream`)
    kids.push(`${n} 0 R`)
  }
  objs[1] = `<< /Type /Pages /Kids [${kids.join(' ')}] /Count ${pages} >>`
  let out = `%PDF-1.4\n% ${tag}\n`
  const at = objs.map((body, i) => { const o = Buffer.byteLength(out, 'latin1'); out += `${i + 1} 0 obj\n${body}\nendobj\n`; return o })
  const xref = Buffer.byteLength(out, 'latin1')
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${at.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`).join('')}`
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`
  return Buffer.from(out, 'latin1')
}
function storedZip(entries) {
  const local = []
  const central = []
  let at = 0
  for (const [name, text] of Object.entries(entries)) {
    const n = Buffer.from(name, 'utf8')
    const body = Buffer.from(text, 'utf8')
    const head = Buffer.alloc(30)
    head.writeUInt32LE(0x04034b50, 0); head.writeUInt16LE(20, 4); head.writeUInt16LE(0x0800, 6)
    head.writeUInt32LE(zlib.crc32(body), 14); head.writeUInt32LE(body.length, 18); head.writeUInt32LE(body.length, 22)
    head.writeUInt16LE(n.length, 26)
    const dir = Buffer.alloc(46)
    dir.writeUInt32LE(0x02014b50, 0); dir.writeUInt16LE(20, 4); dir.writeUInt16LE(20, 6); dir.writeUInt16LE(0x0800, 8)
    head.copy(dir, 16, 14, 26); dir.writeUInt16LE(n.length, 28); dir.writeUInt32LE(at, 42)
    local.push(head, n, body)
    central.push(dir, n)
    at += head.length + n.length + body.length
  }
  const cd = Buffer.concat(central)
  const end = Buffer.alloc(22)
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(central.length / 2, 8); end.writeUInt16LE(central.length / 2, 10)
  end.writeUInt32LE(cd.length, 12); end.writeUInt32LE(at, 16)
  return Buffer.concat([...local, cd, end])
}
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
    const orb = page.locator('.v84r')
    await expect(orb).toHaveAttribute('data-orb', /idle|new/, { timeout: 30_000 })
    const orbBefore = await orb.getAttribute('data-orb')
    await page.evaluate(() => {
      const el = document.querySelector('.v84r')
      window.orbSeen = []
      new MutationObserver(() => window.orbSeen.push(el.getAttribute('data-orb') ?? '')).observe(el, { attributes: true, attributeFilter: ['data-orb'] })
    })
    await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill(question)
    await proof('typed')
    await page.getByRole('button', { name: '↑' }).click()
    const thread = page.getByRole('region', { name: '對話內容' })
    await expect(thread.getByRole('heading', { name: question })).toBeVisible({ timeout: 30_000 })
    await expect(thread.getByText(MOCK_REPLY)).toBeVisible({ timeout: 60_000 })
    await expect(crumbs.getByRole('button', { name: '對話' })).toBeVisible()
    await expect(orb).toHaveAttribute('data-orb', orbBefore, { timeout: 10_000 })
    const orbSeen = await page.evaluate(() => window.orbSeen)
    await proof('answered', { themes: true })
    const after = (await api('/v1/conversations?limit=500')).body
    const mine = after.threads.find((t) => t.title?.includes(question.slice(0, 12)))
    const text = JSON.stringify(mine ? (await api(`/v1/conversations/${mine.id}/messages`)).body : {})
    meta({ question, threads_before: before, threads_after: after.count, thread_id: mine?.id ?? null, orb: orbSeen })
    const think = orbSeen.indexOf('think'), answer = orbSeen.indexOf('answer')
    if (think < 0 || answer < think || orbSeen.at(-1) !== orbBefore) throw new Error(`orb went ${orbBefore} -> ${orbSeen.join(' -> ')}, expected think, then answer, then ${orbBefore}`)
    if (!mine || !text.includes(question) || !text.includes(MOCK_REPLY)) throw new Error(`thread not stored (before ${before}, after ${after.count})`)
  },

  async 'chat-stream'({ page, side, goto, proof, api, meta }) {
    const logs = []
    page.on('response', (response) => {
      if (!response.url().includes('/v1/chat') || response.request().method() !== 'POST') return
      response.text().then((body) => logs.push(body)).catch((err) => logs.push(`unread:${err}`))
    })
    await goto()
    await side.getByRole('button', { name: /^對話/ }).click()
    await page.getByRole('button', { name: '新對話' }).first().click()
    const box = page.getByRole('textbox', { name: '問 Sai…' })
    const thread = page.getByRole('region', { name: '對話內容' })
    const send = () => page.getByRole('button', { name: '送出' }).click()
    await box.fill('資料庫裡有什麼')
    await proof('typed')
    await send()
    await expect(thread.getByRole('status').filter({ hasText: /檢索中|整理來源中/ })).toBeVisible({ timeout: 20_000 })
    await proof('stage')
    await expect(thread.getByText(MOCK_REPLY)).toBeVisible({ timeout: 30_000 })
    await expect(page.getByRole('button', { name: '送出' })).toBeVisible({ timeout: 20_000 })
    await proof('answered', { themes: true })
    const headGap = await thread.evaluate((el) => el.querySelector('.sai-msg--user').getBoundingClientRect().top - el.querySelector('.sn-chat-head').getBoundingClientRect().bottom)
    if (headGap < 16) throw new Error(`the first question sits ${headGap}px under the thread header, expected at least 16px`)

    await box.fill('再問一次，中途停下')
    await send()
    await expect(thread.getByText('再問一次，中途停下')).toBeVisible({ timeout: 15_000 })
    await page.waitForFunction(() => {
      const text = document.querySelector('[aria-label="對話內容"]')?.innerText || ''
      const full = (text.match(/MOCK 回答：這是測試用的模擬模型。/g) || []).length
      const marks = (text.match(/MOCK/g) || []).length
      return marks > full
    }, null, { timeout: 20_000 })
    await page.getByRole('button', { name: '停止' }).click()
    await expect(page.getByRole('button', { name: '送出' })).toBeVisible({ timeout: 20_000 })
    await expect(thread.getByText('這則回覆沒有完成')).toHaveCount(0)
    await expect(thread.getByTestId('stopped')).toHaveText('已停止')
    await expect(thread.getByText('模型自己的知識，沒有引用來源')).toHaveCount(1)
    await proof('stopped')

    await box.fill('停下之後還能問')
    await send()
    await expect(thread.getByText(MOCK_REPLY)).toHaveCount(2, { timeout: 30_000 })
    const rate = thread.getByRole('group', { name: '這個回答有用嗎？' }).last()
    await expect(rate.getByRole('button', { name: '有用', exact: true })).toBeVisible()
    await expect(page.getByRole('complementary', { name: '對話' }).locator('time').first()).toHaveText(/^\d{2}:\d{2}$/)
    await proof('asked-again', { themes: true })

    await box.fill('MOCK 步驟')
    await send()
    const steps = thread.locator('.sai-prose ol').last()
    await expect(steps.getByText('第三步')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByRole('button', { name: '送出' })).toBeVisible({ timeout: 20_000 })
    const markers = await steps.evaluate((ol) => [getComputedStyle(ol).listStyleType, getComputedStyle(ol.parentElement.querySelector('ul')).listStyleType])
    if (markers[0] !== 'decimal' || markers[1] !== 'disc') throw new Error(`list markers are ${markers.join(', ')}, expected decimal, disc`)
    await proof('numbered-list', { themes: true })

    await box.fill('MOCK 引用 行銷 設計 資料')
    await send()
    const sources = thread.locator('.sai-cite-summary ol').last()
    await expect(sources.locator('li')).toHaveCount(2, { timeout: 30_000 })
    await expect(page.getByRole('button', { name: '送出' })).toBeVisible({ timeout: 20_000 })
    const citeRows = await sources.locator('li').allInnerTexts()
    const citeMarker = await sources.evaluate((ol) => getComputedStyle(ol).listStyleType)
    if (citeMarker !== 'none') throw new Error(`the source list shows ${citeMarker} markers next to its [n] ids`)
    await proof('cited', { themes: true })

    const listed = (await api('/v1/conversations?limit=20')).body
    const mine = listed.threads.find((t) => t.title?.includes('資料庫裡有什麼') || t.title?.includes('再問一次'))
    const stored = mine ? (await api(`/v1/conversations/${mine.id}/messages`)).body : {}
    const assistants = (stored.messages || []).filter((m) => m.role === 'ASSISTANT')
    const cut = assistants.find((m) => m.metadata?.stopped)
    if (!cut) throw new Error('the stopped turn was not stored')
    if (cut.content === MOCK_REPLY) throw new Error('the stopped turn stored the whole answer')
    meta({ sse: logs, stopped: cut.content, stages: logs.some((s) => s.includes('"retrieving"')), head_gap_px: headGap, list_markers: markers, cite_rows: citeRows, cite_marker: citeMarker })
  },

  async 'grow-note'({ page, side, goto, proof, api, meta, run }) {
    // The star map note shows after the first grown concept only (SAI-567).
    const NOTE = '新長出的概念到星圖上了'
    const status = page.locator('#pstat')
    await goto()
    await page.evaluate((url) => {
      window.grown = new Set()
      new EventSource(url).addEventListener('job', (e) => {
        const job = JSON.parse(e.data)
        if (job.safe_metadata?.job === 'grow' && job.safe_metadata?.result === 'done') window.grown.add(job.event_id)
      })
    }, `http://127.0.0.1:${run.ports.api}/v1/events?stream=jobs`)
    const ask = async (name, endings) => {
      await side.getByRole('button', { name: /^今天/ }).click()
      await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill(`MOCK 長出 ${name}`)
      await page.getByRole('button', { name: '↑' }).click()
      await expect(page.getByRole('region', { name: '對話內容' }).getByText(MOCK_REPLY)).toBeVisible({ timeout: 60_000 })
      await page.waitForFunction((n) => window.grown.size >= n, endings, { timeout: 90_000 })
    }
    const stamp = Date.now()
    await ask(`驗證概念甲${stamp}`, 1)
    await expect(status).toHaveText(NOTE, { timeout: 30_000 })
    await proof('first-turn-note', { themes: true })
    await side.getByRole('button', { name: /^星圖/ }).click()
    await expect(status).not.toHaveText(NOTE, { timeout: 30_000 })
    await proof('map-seen')
    await ask(`驗證概念乙${stamp}`, 2)
    await page.waitForTimeout(2000)
    await expect(status).not.toHaveText(NOTE)
    await proof('second-turn-no-note', { themes: true })
    const names = ((await api('/v1/universe')).body?.candidates ?? []).map((c) => c.title ?? c.payload?.canonical_name)
    meta({ grow_endings: await page.evaluate(() => [...window.grown]), concepts: names.filter((n) => String(n).includes(String(stamp))) })
  },

  async 'chat-image'({ page, side, goto, proof, api, meta, run }) {
    const LOCAL = '同意送到 local_openai_compatible · qwen2.5:7b（127.0.0.1）'
    const GROQ = '同意送到 groq · qwen/qwen3.8-27b（127.0.0.1）'
    const notice = page.getByRole('group', { name: '附件會送到哪裡' })
    const attach = async () => {
      await side.getByRole('button', { name: /^對話/ }).click()
      await page.getByRole('button', { name: '新對話' }).first().click()
      const remove = page.getByRole('button', { name: /^移除 verify-image-/ })
      for (let n = await remove.count(); n > 0; n--) {
        await remove.first().click()
        await expect(remove).toHaveCount(n - 1, { timeout: 10_000 })
      }
      const chooser = page.waitForEvent('filechooser')
      await page.getByTestId('composer-plus').click()
      await page.getByRole('menuitem', { name: '新增檔案或相片' }).click()
      await (await chooser).setFiles({ name: `verify-image-${Date.now()}.png`, mimeType: 'image/png', buffer: PNG_8PX })
      await expect(notice.getByRole('checkbox')).toHaveCount(2, { timeout: 30_000 })
      return notice.getByRole('checkbox').evaluateAll((boxes) => boxes.map((b) => b.getAttribute('aria-label') ?? b.closest('label')?.textContent?.trim()))
    }
    await goto()
    const post = (p, body) => page.evaluate(async ([url, b]) => (await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })).status, [`http://127.0.0.1:${run.ports.api}${p}`, body])
    if (await post('/v1/providers/keys', { GROQ_API_KEY: 'verify-fake-groq-key' }) !== 200) throw new Error('saving the fake Groq key failed')
    const builtIn = () => post('/v1/providers/chain', { order: ['groq', 'anthropic', 'openai', 'local_openai_compatible'], fallback: {} })
    if (await builtIn() !== 200) throw new Error('resetting the order failed')
    const before = await attach()
    if (before[0] !== GROQ || before[1] !== LOCAL) throw new Error(`built-in order: expected Groq then local, got ${before.join(' | ')}`)
    await proof('default-order')

    await side.getByRole('button', { name: '設定' }).click()
    await page.getByRole('button', { name: '編輯 本機模型' }).click()
    const drawer = page.getByRole('dialog', { name: '本機模型' })
    const up = drawer.getByRole('button', { name: '上移' })
    const place = async () => Number((await drawer.getByText(/^模型鏈順序 \d+\//).textContent()).match(/(\d+)\//)[1])
    for (let at = await place(); at > 1; at--) {
      const [savedOrder] = await Promise.all([page.waitForResponse((r) => r.url().endsWith('/v1/providers/chain') && r.request().method() === 'POST'), up.click()])
      if (savedOrder.status() !== 200) throw new Error('上移 did not save the order')
      await expect(drawer.getByText(`模型鏈順序 ${at - 1}/`, { exact: false })).toBeVisible()
    }
    await drawer.getByRole('button', { name: '關閉' }).click()
    await expect(page.locator('.sai-chain__row').first()).toHaveAttribute('data-id', 'local_openai_compatible')
    await proof('settings-local-first')

    const after = await attach()
    if (after[0] !== LOCAL || after[1] !== GROQ) throw new Error(`after moving 本機模型 up: expected local then Groq, got ${after.join(' | ')}`)
    const primary = notice.getByRole('checkbox', { name: LOCAL })
    const backup = notice.getByRole('checkbox', { name: GROQ })
    await backup.check()
    await expect(notice.getByText('會送到 groq · qwen/qwen3.8-27b（127.0.0.1） 做', { exact: false })).toBeVisible()
    await expect(notice.getByText(/會送到 local_openai_compatible · qwen2\.5:7b（/)).toHaveCount(0)
    await proof('fallback-only')
    await primary.check()
    await backup.uncheck()
    await expect(notice.getByText(/會送到 local_openai_compatible · qwen2\.5:7b（127\.0\.0\.1） 做/)).toBeVisible()
    await page.getByRole('textbox', { name: '問 Sai…' }).fill('圖上寫什麼')
    await proof('approved')
    await page.getByRole('button', { name: '送出' }).click()
    const thread = page.getByRole('region', { name: '對話內容' })
    await expect(thread.getByText(MOCK_IMAGE_TEXT).first()).toBeVisible({ timeout: 60_000 })
    await expect(thread.getByText(/由 local_openai_compatible · qwen2\.5:7b 辨識/)).toBeVisible()
    await expect(thread.getByRole('button', { name: /^來源 1：.* · 模型文字辨識$/ })).toBeVisible()
    await proof('answered', { themes: true })
    const threads = (await api('/v1/conversations?limit=500')).body.threads
    const mine = threads.find((t) => t.title?.startsWith('圖上寫什麼'))
    const text = JSON.stringify(mine ? (await api(`/v1/conversations/${mine.id}/messages`)).body : {})
    meta({ routes_before: before, routes_after: after, thread_id: mine?.id ?? null })
    if (await post('/v1/providers/keys', { remove: ['groq'] }) !== 200 || await builtIn() !== 200) throw new Error('could not remove the fake Groq key')
    if (!text.includes(MOCK_IMAGE_TEXT)) throw new Error('the stored answer does not quote the image text')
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

  async 'library-reimport'({ page, side, goto, proof, api, meta }) {
    await goto()
    await side.getByRole('button', { name: '檔案庫' }).click()
    const tag = `verify-reimport-${Date.now()}`
    const before = await libraryCount(api)
    const pickZip = async (changed) => {
      const chooser = page.waitForEvent('filechooser')
      await page.getByRole('button', { name: '匯入檔案', exact: true }).click()
      await (await chooser).setFiles({ name: `${tag}.zip`, mimeType: 'application/zip', buffer: storedZip({
        [`${tag}/a.txt`]: `${tag} a：${changed ? '改過的內容。' : '第一版內容。'}\n第二行。`,
        [`${tag}/b.txt`]: `${tag} b：沒有改的內容。\n第二行。`,
      }) })
    }
    const report = page.getByTestId('v85-lib-import-report')
    const summary = report.getByTestId('v85-lib-import-summary')
    await pickZip(false)
    await expect(summary).toHaveText('匯入完成：新增 2 份原件，0 份已在檔案庫，0 份沒有匯入。', { timeout: 30_000 })
    await proof('first-import')
    await pickZip(true)
    await expect(summary).toHaveText('匯入完成：新增 0 份原件，更新 1 份原件，1 份已在檔案庫，0 份沒有匯入。', { timeout: 30_000 })
    await expect(report.locator('li[data-outcome="revised"]')).toHaveText(`${tag}/a.txt 內容改過，存成這份原件的新版本。舊版本還在。 打開`)
    await expect(report.locator('li[data-outcome="duplicate"]')).toHaveText(`${tag}/b.txt 已經在檔案庫。沒有再存一份。`)
    await expect(report.locator('li[data-outcome="added"]')).toHaveCount(0)
    await proof('reimported', { themes: true })
    const after = await libraryCount(api)
    meta({ zip: `${tag}.zip`, sources_before: before, sources_after: after })
    if (after !== before + 2) throw new Error(`library count ${before} -> ${after}, expected +2: a new version is not another original`)
  },

  async 'library-image'({ page, side, goto, proof, api, meta }) {
    const LOCAL = '同意送到 local_openai_compatible · qwen2.5:7b（127.0.0.1）'
    await goto()
    await side.getByRole('button', { name: '檔案庫' }).click()
    const name = `verify-image-${Date.now()}`
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: '匯入檔案', exact: true }).click()
    await (await chooser).setFiles({ name: `${name}.png`, mimeType: 'image/png', buffer: Buffer.concat([PNG_8PX, Buffer.from(name)]) })
    const report = page.getByTestId('v85-lib-import-report')
    const ask = report.getByRole('group', { name: '讀取圖片文字' })
    await expect(report.getByText('圖片還沒讀。在下面勾選服務，讀出圖片裡的文字，就會放進檔案庫。')).toBeVisible({ timeout: 30_000 })
    const read = ask.getByRole('button', { name: '讀取圖片文字' })
    await expect(read).toBeDisabled()
    await proof('consent')
    await ask.getByRole('checkbox', { name: LOCAL }).check()
    await read.click()
    await expect(report.getByTestId('v85-lib-import-summary')).toHaveText('匯入完成：新增 1 份原件，0 份已在檔案庫，0 份沒有匯入。', { timeout: 60_000 })
    await proof('read', { themes: true })
    await report.getByRole('button', { name: '打開', exact: true }).click()
    const ocr = page.getByTestId('v85-source-ocr')
    await expect(ocr.getByText(MOCK_IMAGE_TEXT)).toBeVisible({ timeout: 30_000 })
    await expect(ocr.getByText(/由 local_openai_compatible · qwen2\.5:7b 從圖片辨識出來/)).toBeVisible()
    await expect(ocr.getByText(/MOCK 圖片描述/)).toBeVisible()
    await proof('source', { themes: true })
    await page.getByTestId('v85-activate-open').click()
    await expect(page.getByTestId('v85-activate-open')).toHaveCount(0, { timeout: 30_000 })
    await page.getByTestId('v85-ask').click()
    const box = page.getByRole('textbox', { name: /問 Sai…|跟 Sai 說說…/ })
    await box.fill('這張圖的總額是多少？')
    await page.getByRole('button', { name: /^(送出|↑)$/ }).click()
    const thread = page.getByRole('region', { name: '對話內容' })
    await expect(thread.getByText(`圖上寫「${MOCK_IMAGE_TEXT}」`, { exact: false })).toBeVisible({ timeout: 60_000 })
    await expect(thread.getByRole('button', { name: /^來源 \d+：verify-image-\d+$/ }).first()).toBeVisible()
    await proof('cited', { themes: true })
    const threads = (await api('/v1/conversations?limit=500')).body.threads
    const mine = threads.find((t) => t.title?.startsWith('這張圖的總額'))
    const text = JSON.stringify(mine ? (await api(`/v1/conversations/${mine.id}/messages`)).body : {})
    meta({ file: `${name}.png`, thread_id: mine?.id ?? null })
    if (!text.includes(MOCK_IMAGE_TEXT)) throw new Error('the stored answer does not quote the image text')
  },

  async 'library-scan'({ page, side, goto, proof, meta }) {
    const LOCAL = '同意送到 local_openai_compatible · qwen2.5:7b（127.0.0.1）'
    await goto()
    await side.getByRole('button', { name: '檔案庫' }).click()
    const name = `verify-scan-${Date.now()}`
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: '匯入檔案', exact: true }).click()
    await (await chooser).setFiles({ name: `${name}.pdf`, mimeType: 'application/pdf', buffer: scannedPdf(name, 3) })
    const report = page.getByTestId('v85-lib-import-report')
    const ask = report.getByRole('group', { name: '讀取圖片文字' })
    await expect(report.getByText('掃描檔還沒讀。在下面勾選服務，逐頁讀出文字，就會放進檔案庫。')).toBeVisible({ timeout: 30_000 })
    await proof('consent')
    await ask.getByRole('checkbox', { name: LOCAL }).check()
    await ask.getByRole('button', { name: '讀取圖片文字' }).click()
    await expect(report.getByTestId('v85-lib-import-summary')).toHaveText('匯入完成：新增 1 份原件，0 份已在檔案庫，0 份沒有匯入。', { timeout: 120_000 })
    await proof('read', { themes: true })
    await report.getByRole('button', { name: '打開', exact: true }).click()
    const pages = page.getByTestId('v85-source-ocr-page')
    await expect(pages).toHaveCount(3, { timeout: 30_000 })
    for (const n of [1, 2, 3]) {
      await expect(pages.nth(n - 1).getByRole('heading', { name: `第 ${n} 頁` })).toBeVisible()
      await expect(pages.nth(n - 1).getByText(MOCK_IMAGE_TEXT)).toBeVisible()
    }
    await proof('source', { themes: true })
    meta({ file: `${name}.pdf`, pages: 3 })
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

  async 'library-layout'({ page, side, goto, proof, meta }) {
    await goto()
    await side.getByRole('button', { name: '檔案庫' }).click()
    const home = page.getByTestId('v85-lib-home')
    await expect(home).toBeVisible()
    await expect(home.getByTestId('v85-lib-search').or(home.getByTestId('v85-lib-empty'))).toBeVisible({ timeout: 20_000 })
    await proof('home', { themes: true })
    const facts = { scenario: (await home.getByTestId('v85-lib-empty').count()) ? 'empty' : 'with-sources' }
    const need = home.getByTestId('v85-lib-need').locator('.pin')
    facts.needItems = await need.count()
    for (let i = 0; i < facts.needItems; i++) await expect(need.nth(i).locator('[data-go]'), '每一項需要你都有能點的連結').toHaveCount(1)
    if (facts.scenario === 'empty') { meta(facts); return }
    const firstRow = home.getByTestId('v85-source-row').first()
    facts.firstSourceRowTop = Math.round((await firstRow.boundingBox()).y)
    expect(facts.firstSourceRowTop, 'a source row sits in the first 1440x900 screen').toBeLessThan(880)
    const claims = home.getByTestId('v85-library-claims')
    await expect(claims.getByTestId('v85-claim').first()).toBeVisible({ timeout: 20_000 })
    facts.claimsShown = await claims.getByTestId('v85-claim').count()
    expect(facts.claimsShown).toBeLessThanOrEqual(3)
    const more = claims.getByTestId('v85-library-claims-more')
    facts.claimsMore = (await more.count()) ? await more.textContent() : null
    await claims.scrollIntoViewIfNeeded()
    await proof('home-claims')
    await home.getByTestId('v85-region-name').first().click()
    const region = page.getByTestId('v85-lib-region-page')
    await expect(region).toBeVisible()
    await expect(region.getByTestId('v85-essence')).toBeVisible({ timeout: 20_000 })
    await proof('region', { themes: true })
    const top = async (loc) => Math.round((await loc.boundingBox()).y)
    facts.regionSourcesTop = await top(region.locator('[data-n="lsrcs"]'))
    facts.regionEssenceTop = await top(region.getByTestId('v85-essence'))
    expect(facts.regionSourcesTop, 'sources come before the essence').toBeLessThan(facts.regionEssenceTop)
    facts.essenceOneLine = (await region.getByTestId('v85-essence').locator('h3').count()) === 0
    facts.versionsBlocks = await region.getByTestId('v85-versions').count()
    facts.contradictionBlocks = await region.getByTestId('v85-contradictions').count()
    facts.emptyNotes = await region.getByText(/^還沒有/).count()
    const essence = region.getByTestId('v85-essence')
    const inView = async (loc) => { const y = (await loc.boundingBox()).y; return y >= -1 && y < page.viewportSize().height }
    facts.essenceInViewFromName = await inView(essence)
    expect(facts.essenceInViewFromName, 'a region page opened by its name starts at the top').toBe(false)
    await essence.getByTestId('v85-essence-ask').click()
    await region.getByTestId('v85-essence-agree').check()
    await region.getByTestId('v85-essence-go').click()
    await expect(region.getByTestId('v85-essence-sentence').first()).toBeVisible({ timeout: 60_000 })
    await region.getByTestId('v85-row-actions').first().click()
    await page.locator('[role="menuitem"][data-action="move"]').click()
    const dialog = page.getByRole('dialog')
    await dialog.getByTestId('v85-move-region').click()
    await page.getByRole('option').first().click()
    await dialog.getByTestId('v85-move-go').click()
    await expect(dialog).toBeHidden()
    await side.getByRole('button', { name: '檔案庫' }).click()
    const again = home.getByTestId('v85-lib-need').getByRole('button', { name: '去重新萃取' })
    await expect(again, 'moving a source out makes the saved essence stale').toBeVisible({ timeout: 20_000 })
    await proof('need-stale')
    await again.click()
    await expect(region.getByTestId('v85-essence-stale')).toBeVisible({ timeout: 20_000 })
    facts.essenceInViewFromNeed = await inView(essence)
    expect(facts.essenceInViewFromNeed, '去重新萃取 opens the region page at the essence').toBe(true)
    await proof('region-from-need', { themes: true })
    meta(facts)
  },

  async 'settings-keys'({ page, side, goto, proof, api, meta }) {
    await goto()
    await side.getByRole('button', { name: '設定' }).click()
    const providers = ((await api('/v1/providers')).body?.providers ?? []).filter((p) => p.id !== 'mock' && ['cloud', 'local', 'subscription'].includes(p.kind))
    const rows = page.locator('.sai-chain__row')
    await expect(rows).toHaveCount(providers.length, { timeout: 20_000 })
    const pills = rows.locator('[data-testid="provider-status"]')
    await expect(pills.filter({ hasText: /^可用$/ })).toHaveCount(1)
    await expect(pills.filter({ hasText: /未設定金鑰|停用|尚未檢查/ })).toHaveCount(providers.length - 1)
    await scrollTo(rows.first())
    await proof('engines')
    const add = page.getByRole('dialog', { name: '新增供應商' })
    const theme = page.getByRole('button', { name: '切換深色/淺色（T）' })
    for (const step of ['add-provider', 'add-provider-other-theme']) {
      await page.getByRole('button', { name: '+ 新增供應商' }).click()
      await expect(add.getByRole('combobox', { name: '服務商' })).toHaveText(/^Groq/)
      await proof(step)
      await add.getByRole('combobox', { name: '服務商' }).click()
      const options = page.getByRole('option')
      await expect(options.last()).toHaveText(/自訂/)
      await expect(options.nth((await options.count()) - 2)).toHaveText(/^Qwen/)
      await proof(`${step}-list`)
      await page.keyboard.press('Escape')
      await add.getByRole('button', { name: '關閉' }).click()
      await expect(add).toBeHidden()
      await theme.click()
    }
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

  async 'subscription-order'({ page, side, goto, proof, api, meta, run }) {
    const SUB_REPLY = 'MOCK 訂閱回答：這是測試用的模擬訂閱。'
    if (!run.codex) throw new Error('launch this run with VERIFY_CODEX=1: the journey needs the fake Codex CLI')
    const ask = async (question, reply) => {
      await goto()
      await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill(question)
      await page.getByRole('button', { name: '↑' }).click()
      const thread = page.getByRole('region', { name: '對話內容' })
      await expect(thread.getByRole('heading', { name: question })).toBeVisible({ timeout: 30_000 })
      await expect(thread.getByText(reply)).toBeVisible({ timeout: 60_000 })
    }
    const rows = () => page.locator('.sai-chain__row').evaluateAll((els) => els.map((el) => el.getAttribute('data-id')))
    await goto()
    const post = (p, body) => page.evaluate(async ([url, b]) => (await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })).status, [`http://127.0.0.1:${run.ports.api}${p}`, body])
    if (await post('/v1/providers/chain', { order: ['codex_subscription', 'local_openai_compatible'], fallback: {} }) !== 200) throw new Error('resetting the order failed')

    await side.getByRole('button', { name: '設定' }).click()
    await expect(page.locator('.sai-chain__row').first()).toHaveAttribute('data-id', 'codex_subscription')
    await expect(page.getByText('固定排第一', { exact: false })).toHaveCount(0)
    const sub = page.locator('.sai-chain__row[data-id="codex_subscription"]')
    await expect(sub).toHaveAttribute('draggable', 'true')
    await proof('subscription-first', { themes: true })
    await ask(`verify 訂閱在前 ${Date.now()}`, SUB_REPLY)
    await proof('answered-by-subscription', { themes: true })
    const routeBefore = (await api('/v1/providers')).body?.next_route?.provider

    await side.getByRole('button', { name: '設定' }).click()
    const [saved] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith('/v1/providers/chain') && r.request().method() === 'POST'),
      sub.dragTo(page.locator('.sai-chain__row[data-id="local_openai_compatible"]')),
    ])
    if (saved.status() !== 200) throw new Error('dragging the subscription did not save the order')
    const order = JSON.parse(saved.request().postData() ?? '{}').order ?? []
    if (order[0] !== 'local_openai_compatible' || order[1] !== 'codex_subscription') throw new Error(`saved order ${order.join(', ')}`)
    await expect(page.locator('.sai-chain__row').nth(1)).toHaveAttribute('data-id', 'codex_subscription')
    await proof('subscription-second', { themes: true })
    const routeAfter = (await api('/v1/providers')).body?.next_route?.provider
    await ask(`verify 訂閱在後 ${Date.now()}`, MOCK_REPLY)
    await proof('answered-by-local', { themes: true })

    await page.reload()
    await side.getByRole('button', { name: '設定' }).click()
    await expect(page.locator('.sai-chain__row').nth(1)).toHaveAttribute('data-id', 'codex_subscription')
    meta({ saved_order: order, rows_after_reload: await rows(), next_route_before: routeBefore, next_route_after: routeAfter })
    if (routeBefore !== 'codex_subscription' || routeAfter !== 'local_openai_compatible') throw new Error(`next_route ${routeBefore} -> ${routeAfter}`)
  },

  async 'route-fallback'({ page, goto, proof, api, meta, run }) {
    if (!run.codexFails) throw new Error('launch this run with VERIFY_CODEX=1 VERIFY_CODEX_FAIL=1: the journey needs a Codex CLI that fails')
    await goto()
    const post = (p, body) => page.evaluate(async ([url, b]) => (await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })).status, [`http://127.0.0.1:${run.ports.api}${p}`, body])
    if (await post('/v1/providers/chain', { order: ['codex_subscription', 'local_openai_compatible'], fallback: {} }) !== 200) throw new Error('setting the order failed')
    const thread = page.getByRole('region', { name: '對話內容' })
    const ask = async (question) => {
      await goto()
      await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill(question)
      await page.getByRole('button', { name: '↑' }).click()
      await expect(thread.getByRole('heading', { name: question })).toBeVisible({ timeout: 30_000 })
      await expect(thread.getByText(MOCK_REPLY).last()).toBeVisible({ timeout: 60_000 })
    }
    const notes = thread.getByRole('note').filter({ hasText: '改用' })
    await ask(`行銷 retention 是什麼 ${Date.now()}`)
    await expect(notes.first()).toContainText('ChatGPT 訂閱 額度用完，改用')
    await proof('fallback-while-the-subscription-fails')
    const second = `再說一次 retention ${Date.now()}`
    await ask(second)
    await expect(notes.first()).toContainText('ChatGPT 訂閱 額度用完，改用')
    await expect(notes.first()).toContainText('這次讀的檔案庫內容比平常少')
    await proof('fallback-while-the-subscription-cools-down', { themes: true })
    const mine = (await api('/v1/conversations?limit=500')).body.threads.find((t) => t.title?.includes(second.slice(0, 12)))
    const messages = mine ? (await api(`/v1/conversations/${mine.id}/messages`)).body : null
    const stored = JSON.stringify(messages ?? {})
    meta({ notes: await notes.allTextContents(), thread_id: mine?.id ?? null, stored_switches: (messages?.messages ?? []).map((m) => m.metadata?.model_switches).filter(Boolean) })
    if (!stored.includes('"fewer_sources":true') || !stored.includes('codex_subscription')) throw new Error('the switch is not on the stored answer')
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

  async 'starmap-concept'({ page, goto, proof, api, meta, run }) {
    await goto()
    const graph = (await api('/v1/world/graph')).body.graph
    const universe = (await api('/v1/universe')).body
    const live = graph.placements.filter((p) => p.lifecycle !== 'REJECTED')
    const domains = graph.domains.filter((d) => d.lifecycle !== 'REJECTED')
    const size = (id) => live.filter((p) => p.domain_ref === id).length
    const placed = universe.candidates
      .filter((c) => c.kind === 'CONCEPT' && c.status !== 'REJECTED')
      .map((c) => ({ c, in: [...new Set(live.filter((p) => p.knowledge_ref === c.id).map((p) => p.domain_ref))] }))
      .filter((x) => x.in.length === 1 && domains.some((d) => d.id === x.in[0]))
      .sort((a, b) => size(a.in[0]) - size(b.in[0]))
    const first = placed[0]
    const other = first && domains.find((d) => !first.in.includes(d.id))
    if (!first || !other) throw new Error('the scenario needs a concept in exactly one 區域 and a second 區域 (use 1m or 3m)')
    const pick = { id: first.c.id, title: first.c.display_title || first.c.title, to: other.display_name?.trim() || other.label, toId: other.id }
    const open = async () => {
      await page.goto(`http://127.0.0.1:${run.ports.ui}/?go=${encodeURIComponent(`concept:${pick.id}`)}`)
      await expect(page.locator('#tdoc h1')).toHaveText(pick.title, { timeout: 30_000 })
    }
    await open()
    const regions = page.getByTestId('v84-concept-regions')
    await expect(regions).not.toContainText(pick.to)
    await proof('concept')
    await page.getByRole('combobox', { name: '加入其他區域' }).click()
    await page.getByRole('option', { name: pick.to, exact: true }).click()
    await expect(page.getByTestId('v84-concept-done')).toHaveText(`已加入「${pick.to}」。`, { timeout: 30_000 })
    await expect(regions).toContainText(pick.to)
    await proof('added', { themes: true })
    const stored = (await api('/v1/world/graph')).body.graph.placements
      .some((p) => p.knowledge_ref === pick.id && p.domain_ref === pick.toId && p.lifecycle !== 'REJECTED')
    meta({ concept: pick.id, title: pick.title, added_to: pick.toId, stored })
    if (!stored) throw new Error(`/v1/world/graph has no placement of ${pick.id} in ${pick.toId}`)
    await page.reload()
    await open()
    await expect(page.getByTestId('v84-concept-regions')).toContainText(pick.to)
    await proof('after-reload')
  },

  async 'quick-search'({ page, crumbs, goto, proof, api, meta }) {
    await goto()
    const thread = ((await api('/v1/conversations?limit=500')).body?.threads ?? []).find((t) => t.title)
    if (!thread) throw new Error('the scenario has no stored thread to search for (use 1m or 3m)')
    const search = page.getByRole('combobox', { name: '快速搜尋' })
    await expect(async () => {
      await page.keyboard.press('Control+k')
      await expect(search).toBeVisible({ timeout: 2_000 })
    }).toPass({ timeout: 30_000 })
    await search.fill(thread.title)
    const results = page.locator('#sai-search-results')
    const hit = results.getByRole('option').filter({ hasText: thread.title }).first()
    await expect(hit).toBeVisible({ timeout: 10_000 })
    await proof('results')
    await hit.click()
    await expect(results).toBeHidden()
    await expect(crumbs.getByRole('button', { name: '對話' })).toBeVisible({ timeout: 20_000 })
    await expect(page.getByRole('region', { name: '對話內容' })).toContainText(thread.title, { timeout: 20_000 })
    await proof('opened')
    meta({ query: thread.title, thread_id: thread.id })
  },

  async screens({ page, side, crumbs, goto, proof, run, meta }) {
    await goto()
    const empty = run.scenario === 'empty'
    const seen = []
    for (const name of ['今天', '對話', '檔案庫', '週回顧', '關於你', '星圖', '設定']) {
      if (empty && name === '週回顧') continue
      await expect(async () => {
        await side.getByRole('button', { name: new RegExp(`^${name}`) }).click()
        await expect(crumbs.getByRole('button')).toHaveText(['Sai', name], { timeout: 2_000 })
      }).toPass({ timeout: 20_000 })
      if (name === '關於你') await expect(page.locator('.sn-about').getByRole('button', { name: '變更紀錄' })).toBeVisible({ timeout: 20_000 })
      await proof(name, { themes: true })
      seen.push(name)
    }
    const index = page.locator('#v84index')
    const viaIndex = async (route) => {
      await page.locator('#v84indexOpen').click()
      await index.locator(`[data-v84nav^="${route}"]`).click()
      await expect(index).not.toHaveClass(/\bon\b/)
    }
    await page.locator('#v84indexOpen').click()
    await expect(index).toHaveClass(/\bon\b/)
    await proof('所有畫面')
    await page.keyboard.press('Escape')
    await viaIndex('doc:intake')
    await expect(crumbs.getByRole('button')).toHaveText(['Sai', '檔案庫', '新進來源'])
    await proof('新進來源', { themes: true })
    await viaIndex('doc:reorg')
    await expect(page.getByRole('heading', { name: 'Sai 的整理提議', level: 1 })).toBeVisible()
    await expect(page.getByText(/^正在確認要送出什麼/)).toHaveCount(0, { timeout: 20_000 })
    await proof('整理提議', { themes: true })
    seen.push('所有畫面', '新進來源', '整理提議')
    if (!empty) {
      await viaIndex('district:')
      await expect(crumbs.getByRole('button')).toHaveCount(3)
      await proof('區域', { themes: true })
      const concept = page.locator('#topicView h1')
      await expect(async () => {
        if (!(await concept.isVisible())) await page.locator('#mapside [data-t^="rc_cand_"]').first().click({ timeout: 2_000 })
        await expect(concept).toBeVisible({ timeout: 2_000 })
      }).toPass({ timeout: 20_000 })
      await proof('概念', { themes: true })
      seen.push('區域', '概念')
    }
    meta({ scenario: run.scenario, screens: seen })
  },

  async 'no-clutter'({ page, side, crumbs, goto, proof, meta }) {
    const found = {}
    const look = async (where) => {
      found[where] = await page.evaluate(() => {
        const shown = (el) => !!el && !el.closest('[inert]') && el.checkVisibility({ opacityProperty: true, visibilityProperty: true })
        const all = (sel) => [...document.querySelectorAll(sel)].filter(shown)
        const side = shown(document.querySelector('#mapside')) ? document.querySelector('#mapside').textContent : ''
        const main = all('#doc, #tdoc')[0]
        return {
          helpNotes: all('#margin .note:not([data-for^="w"]), #tmargin .note').length,
          hintCard: all('#hint.on').length,
          keyHints: all('#composer .hint').length,
          autoLevels: all('#auto, #mapside .nudge').length + (side.includes('Sai 在這裡可以') ? 1 : 0),
          howGrew: side.includes('它怎麼長大的') ? 1 : 0,
          miniMap: all('#mini').length,
          activeBadges: all('[data-testid="v85-source-row"]').filter((r) => r.textContent.includes('已啟用')).length,
          mapDrawnBox: all('.v84r-status').length,
          mainWidth: main ? Math.round(main.getBoundingClientRect().width) : null,
        }
      })
    }
    const viaIndex = async (route) => {
      await page.locator('#v84indexOpen').click()
      await page.locator('#v84index').locator(`[data-v84nav^="${route}"]`).click()
      await expect(page.locator('#v84index')).not.toHaveClass(/\bon\b/)
    }
    const walk = async (w) => {
      await page.setViewportSize({ width: w, height: 900 })
      await goto()
      await side.getByRole('button', { name: /^檔案庫/ }).click()
      await expect(page.getByTestId('v85-lib-home')).toBeVisible({ timeout: 30_000 })
      await page.waitForTimeout(1_500)
      await look(`${w}-檔案庫`); await proof(`${w}-檔案庫`)
      await page.getByTestId('v85-region-name').first().click()
      await expect(page.getByTestId('v85-lib-region-page')).toBeVisible({ timeout: 30_000 })
      await look(`${w}-區域頁`); await proof(`${w}-區域頁`)
      await page.getByTestId('v85-source-row').first().click()
      await expect(page).toHaveURL(/#\/library\/source\//, { timeout: 30_000 })
      await page.waitForTimeout(1_000)
      await look(`${w}-來源`); await proof(`${w}-來源`)
      await viaIndex('doc:intake')
      await look(`${w}-新進來源`); await proof(`${w}-新進來源`)
      await side.getByRole('button', { name: /^星圖/ }).click()
      await expect(crumbs.getByRole('button')).toHaveText(['Sai', '星圖'], { timeout: 20_000 })
      await page.waitForTimeout(1_000)
      await look(`${w}-星圖`); await proof(`${w}-星圖`)
      await viaIndex('district:')
      await expect(crumbs.getByRole('button')).toHaveCount(3)
      await page.waitForTimeout(1_000)
      await look(`${w}-星圖區域`); await proof(`${w}-星圖區域`)
      const concept = page.locator('#topicView h1')
      await expect(async () => {
        if (!(await concept.isVisible())) await page.locator('#mapside [data-t^="rc_cand_"]').first().click({ timeout: 2_000 })
        await expect(concept).toBeVisible({ timeout: 2_000 })
      }).toPass({ timeout: 20_000 })
      await page.waitForTimeout(1_000)
      await look(`${w}-概念`); await proof(`${w}-概念`)
    }
    await walk(1440)
    await walk(1024)
    meta({ found })
    const left = Object.entries(found).flatMap(([where, f]) => Object.entries(f).filter(([k, n]) => k !== 'mainWidth' && n).map(([k, n]) => `${where} ${k}=${n}`))
    const narrow = Object.entries(found).filter(([where, f]) => where.startsWith('1024') && f.mainWidth !== null && f.mainWidth < 560).map(([where, f]) => `${where} mainWidth=${f.mainWidth}`)
    if (left.length || narrow.length) throw new Error(`still on screen: ${[...left, ...narrow].join('; ')}`)
  },

  async 'starmap-labels'({ page, side, crumbs, goto, proof, meta, api, run }) {
    const measure = () => page.evaluate(() => {
      const terrain = document.querySelector('#terrain.on svg')
      const svg = terrain || document.querySelector('#map')
      const frame = svg.getBoundingClientRect()
      const name = (t) => t.matches(terrain ? '.tpk' : '.dist:not(.you) > .dl')
      const box = (r) => ({ l: r.left, t: r.top, r: r.right, b: r.bottom })
      const labels = [...svg.querySelectorAll('text')]
        .filter((t) => t.textContent.trim() && t.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
        .map((t) => ({ t, text: `${t.textContent.trim()} (${t.getAttribute('class')})`, name: name(t), ...box(t.getBoundingClientRect()) }))
        .filter((x) => x.r > x.l && x.b > x.t && x.r > frame.left && x.l < frame.right && x.b > frame.top && x.t < frame.bottom)
      const pairs = labels.flatMap((a, i) => labels.slice(i + 1).filter((c) => a.l < c.r - 1 && c.l < a.r - 1 && a.t < c.b - 1 && c.t < a.b - 1).map((c) => `${a.text} × ${c.text}`))
      const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true })
      const m = document.querySelector('#world').getScreenCTM()
      const glows = [...svg.querySelectorAll(terrain ? '.tfogglow, .tsai' : '.nglow')].filter(seen).map((c) => { const r = c.getBoundingClientRect(); return { x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2, r: r.width / 2, sai: c.matches('.tsai') } })
        .concat(terrain ? [] : [{ x: m.e, y: m.f, r: 80 * m.a, sai: true }])
      const covered = labels.filter((a) => a.name).flatMap((a) => glows.filter((g) => Math.hypot(g.x - Math.max(a.l, Math.min(g.x, a.r)), g.y - Math.max(a.t, Math.min(g.y, a.b))) < g.r)
        .map((g) => `${a.text} under ${g.sai ? 'Sai' : '?'}`))
      const unknowns = [...svg.querySelectorAll(terrain ? '.tfogg' : '.neb:not(.hidden)')]
      const inside = (x) => x.l >= frame.left && x.r <= frame.right && x.t >= frame.top && x.b <= frame.bottom
      const unknownsVisible = unknowns.map((g) => g.querySelector(terrain ? '.tfog' : '.nring')).filter((c) => seen(c) && inside(box(c.getBoundingClientRect()))).length
      const panel = document.querySelector('#mapside')
      const edge = panel.getBoundingClientRect().right - parseFloat(getComputedStyle(panel).paddingRight)
      const wide = [...panel.querySelectorAll('*')].filter((e) => e.getClientRects().length && e.getBoundingClientRect().right > edge + 1)
        .map((e) => `${e.tagName}.${e.className}`)
      return {
        hiddenNames: terrain ? [] : [...svg.querySelectorAll('.dist.lhide:not(.you) > .dl')].map((t) => t.textContent),
        clippedNames: labels.filter((x) => x.name && !inside(x)).map((x) => x.text),
        mode: terrain ? 'terrain' : 'graph', labels: labels.length, names: labels.filter((x) => x.name).map((x) => x.text),
        overlaps: pairs, namesUnderGlow: covered, unknowns: unknowns.length, unknownsVisible,
        panel: { scrollWidth: panel.scrollWidth, clientWidth: panel.clientWidth, scrollLeft: panel.scrollLeft, wide: [...new Set(wide)] },
      }
    })
    const found = {}
    const graph = (await api('/v1/world/graph')).body.graph
    const linked = (await api('/v1/world/links')).body
    const long = '名字很長的區域SomeVeryLongRegionNameNoSpace'
    const target = graph.domains.find((d) => d.lifecycle !== 'REJECTED' && JSON.stringify(linked).includes(d.id)) || graph.domains[0]
    const rename = async (name) => {
      const res = await page.request.patch(`http://127.0.0.1:${run.ports.api}/v1/world/domains/${target.id}`, {
        data: { display_name: name }, headers: { Origin: `http://127.0.0.1:${run.ports.ui}`, 'Content-Type': 'application/json' },
      })
      expect(res.ok(), await res.text()).toBeTruthy()
    }
    for (const [w, label] of [[1440, ''], [1024, ''], [1024, '-long']]) {
      if (label) await rename(long)
      await page.setViewportSize({ width: w, height: 900 })
      await goto()
      await side.getByRole('button', { name: /^星圖/ }).click()
      await expect(crumbs.getByRole('button')).toHaveText(['Sai', '星圖'], { timeout: 20_000 })
      await page.waitForTimeout(1_500)
      found[`${w}${label}-graph`] = await measure()
      await proof(`${w}${label}-graph`)
      await page.locator('#mapside').evaluate((p) => { p.scrollLeft = 200 })
      await page.locator('#mapside [data-vm="terrain"]').click()
      await page.waitForTimeout(1_500)
      found[`${w}${label}-terrain`] = await measure()
      await proof(`${w}${label}-terrain`)
      await page.locator('#mapside [data-vm="star"]').click()
      await page.waitForTimeout(1_000)
      found[`${w}${label}-graph-again`] = await measure()
      if (label) await rename(null)
    }
    meta({ found, renamed: target.id })
    console.log(JSON.stringify(found, null, 1))
    const bad = Object.entries(found).flatMap(([where, f]) => [
      ...f.overlaps.map((x) => `${where} overlap ${x}`),
      ...f.namesUnderGlow.map((x) => `${where} ${x}`),
      ...(f.unknownsVisible < f.unknowns ? [`${where} ${f.unknowns - f.unknownsVisible} of ${f.unknowns} unknowns hidden or outside the map`] : []),
      ...(f.panel.scrollWidth > f.panel.clientWidth ? [`${where} panel scrollWidth ${f.panel.scrollWidth} > ${f.panel.clientWidth}`] : []),
      ...(f.panel.scrollLeft ? [`${where} panel scrollLeft ${f.panel.scrollLeft}`] : []),
      ...f.hiddenNames.map((x) => `${where} region name hidden ${x}`),
      ...f.clippedNames.map((x) => `${where} region name cut by the map edge ${x}`),
      ...(f.names.length ? [] : [`${where} no region name shown`]),
    ])
    if (bad.length) throw new Error(bad.join('\n'))
  },

  async 'style-image'({ page, side, goto, proof, run, meta }) {
    // A real import through the collection API, then the card. The stored sentence stays the import sentence.
    const png = Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAUAAAADwCAIAAAD+Tyo8AAAC1UlEQVR4nO3TQQ3AIADAQJgaNKEdMfPAhzS5U9BP59lrAE3f6wDgnoEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMo+sHXegDPkgpqw4AAAAASUVORK5CYII=',
      'base64',
    )
    const origin = `http://127.0.0.1:${run.ports.ui}`
    const api = `http://127.0.0.1:${run.ports.api}`
    const headers = { Origin: origin }
    const read = async (res) => {
      const text = await res.text()
      expect(res.ok(), text).toBeTruthy()
      return text ? JSON.parse(text) : {}
    }
    const created = await read(await page.request.post(`${api}/v1/collections`, {
      data: { name: '初始養分' },
      headers: { ...headers, 'Content-Type': 'application/json' },
    }))
    const cid = created.collection.id
    await read(await page.request.post(`${api}/v1/attachments`, {
      data: png,
      headers: {
        ...headers,
        'Content-Type': 'application/octet-stream',
        'X-Sai-Collection': cid,
        'X-Sai-Path': encodeURIComponent('drop/喜歡的貼文風格/s1.png'),
      },
    }))
    await read(await page.request.post(`${api}/v1/collections/${cid}/inventory`, {
      data: {},
      headers: { ...headers, 'Content-Type': 'application/json' },
    }))
    const confirmed = await read(await page.request.post(`${api}/v1/collections/${cid}/confirm`, {
      data: { routes: {} },
      headers: { ...headers, 'Content-Type': 'application/json' },
    }))
    const imported = confirmed.collection.items.find((item) => String(item.path).endsWith('s1.png'))
    expect(imported?.personal_context_id, JSON.stringify(confirmed.collection.items)).toBeTruthy()
    const missing = await read(await page.request.post(`${api}/v1/context`, {
      data: {
        category: 'PREFERENCE', title: 'gone.png', origin: 'INFERRED', provenance: 'imported',
        content: '風格參考圖（style reference image）：不存在的資料夾/gone.png',
        metadata: { source: 'collection_intake', collection_id: cid, collection_path: '不存在的資料夾/gone.png' },
      },
      headers: { ...headers, 'Content-Type': 'application/json' },
    }))
    await goto()
    await side.getByRole('button', { name: '關於你' }).click()
    const card = page.getByRole('button', { name: '看大圖：風格參考圖 · 喜歡的貼文風格' }).first()
    await card.scrollIntoViewIfNeeded()
    await expect(card).toBeVisible({ timeout: 30_000 })
    await expect(page.getByText('匯入自「喜歡的貼文風格」資料夾').first()).toBeVisible()
    await expect(page.getByText('這張圖找不到').first()).toBeVisible()
    await expect(page.getByText('沒有記錄來自哪段對話')).toHaveCount(0)
    await proof('cards', { themes: true })
    await card.click()
    await expect(page.getByRole('dialog', { name: '風格參考圖 · 喜歡的貼文風格' })).toBeVisible()
    // The dialog covers the theme control, so this shot stays on the theme already open.
    await proof('lightbox')
    const image = await page.request.get(`${api}/v1/context/${imported.personal_context_id}/image`, { headers })
    expect(image.status()).toBe(200)
    expect(Buffer.from(await image.body()).equals(png)).toBeTruthy()
    const gone = await page.request.get(`${api}/v1/context/${missing.item.id}/image`, { headers })
    expect(gone.status()).toBe(404)
    meta({ entry: '關於你', folder: '喜歡的貼文風格', image_status: image.status(), missing_status: gone.status() })
  },
}

const NEEDS_CODEX = ['subscription-order', 'route-fallback']
const NEEDS_GROW = ['grow-note']
const NEEDS_DATA = ['library-refine', 'library-proposals', 'library-claims', 'starmap-concept', 'starmap-labels', 'quick-search']

const { scenario, codex, codexFails, grow } = loadRun()
const known = Object.keys(JOURNEYS).filter((n) => (codex || !NEEDS_CODEX.includes(n)) && (grow || !NEEDS_GROW.includes(n)) && (codexFails ? n !== 'subscription-order' : n !== 'route-fallback'))
const all = scenario === 'empty' ? ['screens', ...known.filter((n) => n !== 'screens' && !NEEDS_DATA.includes(n))] : known
const names = process.argv.slice(2).length ? process.argv.slice(2) : all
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
