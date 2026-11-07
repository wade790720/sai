import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// M6b (ADR-068): import a skill zip → full preview → install → turn off → export → delete;
// "Useful" on an answer is recorded and shown again after a reload; Growth shows the north-star tiles.
// When the isolated runtime does not have the M6b routes yet, the Skills, memory and north-star
// routes are stubbed with page.route (the test says so in its annotations). The Useful test is always live.

const API = process.env.E2E_API ?? 'http://127.0.0.1:8795'

test.beforeEach(async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // keep the 22:30 offer away
  })
})

/** A stored (uncompressed) zip, enough for a skill package. */
function zip(files: Record<string, string>): Buffer {
  const crc32 = (b: Buffer) => {
    let c = ~0
    for (const x of b) { c ^= x; for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xedb88320 & -(c & 1)) }
    return ~c >>> 0
  }
  const local: Buffer[] = []
  const central: Buffer[] = []
  let offset = 0
  for (const [name, text] of Object.entries(files)) {
    const n = Buffer.from(name), d = Buffer.from(text), crc = crc32(d)
    const h = Buffer.alloc(30)
    h.writeUInt32LE(0x04034b50, 0); h.writeUInt16LE(20, 4); h.writeUInt16LE(0x21, 12)
    h.writeUInt32LE(crc, 14); h.writeUInt32LE(d.length, 18); h.writeUInt32LE(d.length, 22); h.writeUInt16LE(n.length, 26)
    const c = Buffer.alloc(46)
    c.writeUInt32LE(0x02014b50, 0); c.writeUInt16LE(20, 4); c.writeUInt16LE(20, 6); c.writeUInt16LE(0x21, 14)
    c.writeUInt32LE(crc, 16); c.writeUInt32LE(d.length, 20); c.writeUInt32LE(d.length, 24); c.writeUInt16LE(n.length, 28)
    c.writeUInt32LE(offset, 42)
    local.push(h, n, d)
    central.push(c, n)
    offset += 30 + n.length + d.length
  }
  const cd = Buffer.concat(central)
  const end = Buffer.alloc(22)
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(central.length / 2, 8); end.writeUInt16LE(central.length / 2, 10)
  end.writeUInt32LE(cd.length, 12); end.writeUInt32LE(offset, 16)
  return Buffer.concat([...local, cd, end])
}

const live = async (request: APIRequestContext, path: string) => (await request.get(`${API}${path}`)).ok()

/** An in-memory stand-in for the M6b Skill routes, used only when the runtime lacks them. */
async function stubSkills(page: Page, skillMd: string, name: string, pkg: Buffer) {
  const skills = new Map<string, Record<string, unknown>>()
  await page.route(/\/v1\/skills(\/[^?]*)?(\?.*)?$/, async (route) => {
    const req = route.request()
    const [, id, action] = new URL(req.url()).pathname.split('/').slice(2)
    if (!id) return route.fulfill({ json: { ok: true, count: skills.size, skills: [...skills.values()] } })
    if (id === 'import') {
      const now = new Date().toISOString()
      const s = {
        id: 'skl_e2e', name, description: 'Use when testing imports.', status: 'PENDING_REVIEW', source: { kind: 'INSTALLED' },
        has_scripts: true, file_count: 2, revision: 1, created_at: now, updated_at: now, skill_md: skillMd, frontmatter: {},
        files: [{ path: 'SKILL.md', size: skillMd.length, script: false }, { path: 'scripts/run.sh', size: 20, script: true }],
        scripts_note: 'contains scripts - Sai does not run them',
      }
      skills.set(s.id, s)
      return route.fulfill({ status: 201, json: { ok: true, skill: s } })
    }
    const s = skills.get(id)
    if (!s) return route.fulfill({ status: 404, json: { ok: false, error: 'skill_not_found' } })
    if (action === 'export') return route.fulfill({ status: 200, contentType: 'application/zip', headers: { 'Content-Disposition': `attachment; filename="${name}.zip"` }, body: pkg })
    if (action === 'install') s.status = 'ENABLED'
    if (req.method() === 'PATCH') s.status = req.postDataJSON().enabled ? 'ENABLED' : 'DISABLED'
    if (req.method() === 'DELETE') { skills.delete(id); return route.fulfill({ json: { ok: true, skill: s } }) }
    if (action === 'install' || req.method() === 'PATCH') s.revision = Number(s.revision) + 1
    return route.fulfill({ json: { ok: true, skill: s } })
  })
}

test('import a skill zip, read it in full, install, turn off, export and delete it', async ({ page, request }) => {
  const name = `e2e-skill-${Date.now().toString(36)}`
  const skillMd = `---\nname: ${name}\ndescription: Use when testing imports.\n---\n\n# Import check\n\nSay **hello** first.\n`
  const pkg = zip({ [`${name}/SKILL.md`]: skillMd, [`${name}/scripts/run.sh`]: '#!/bin/sh\necho hi\n' })
  if (!(await live(request, '/v1/skills'))) {
    test.info().annotations.push({ type: 'stubbed', description: 'Skill routes stubbed: the isolated runtime has no M6b backend yet' })
    await stubSkills(page, skillMd, name, pkg)
  }

  await page.goto('/')
  await page.locator('.sn-orbit [data-id="skills"]').click()
  await expect(page.getByRole('heading', { name: 'Skills', level: 1 })).toBeVisible()
  await expect(page.getByRole('note').first()).toContainText("Sai never runs a skill's scripts")

  // The page sends the file's exact bytes as base64.
  const sent = page.waitForRequest((r) => r.url().endsWith('/v1/skills/import') && r.method() === 'POST')
  await page.getByTestId('skill-zip').setInputFiles({ name: `${name}.zip`, mimeType: 'application/zip', buffer: pkg })
  expect((await sent).postDataJSON()).toEqual({ zip_base64: pkg.toString('base64') })

  // Preview: the full text, the scripts notice, nothing installed yet.
  const detail = page.getByRole('region', { name })
  await expect(detail.locator('.sn-s-chip').first()).toHaveText('Waiting for review')
  await expect(detail).toContainText('Contains scripts. Sai does not run them.')
  await expect(detail.locator('.sn-s-md strong')).toHaveText('hello')
  await detail.getByRole('radio', { name: 'SKILL.md text' }).click()
  await expect(detail.locator('.sn-s-raw')).toContainText(`name: ${name}`)
  await expect(detail.locator('.sn-s-files')).toContainText('scripts/run.sh')
  await expect(detail.locator('.sn-s-files')).toContainText('script, not run')

  await detail.getByRole('button', { name: 'Install', exact: true }).click()
  await expect(detail.getByRole('group', { name: 'Install' })).toContainText('You are adding guidance')
  await detail.getByRole('button', { name: 'Install this skill' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Installed.' })).toBeVisible()
  await expect(detail.locator('.sn-s-chip').first()).toHaveText('On')

  await detail.getByRole('button', { name: 'Turn off' }).click()
  await expect(detail.locator('.sn-s-chip').first()).toHaveText('Off')

  const download = page.waitForEvent('download')
  await detail.getByRole('button', { name: 'Export .zip' }).click()
  expect((await download).suggestedFilename()).toBe(`${name}.zip`)

  await detail.getByRole('button', { name: 'Delete', exact: true }).click()
  await detail.getByRole('button', { name: 'Delete skill' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Skill deleted.' })).toBeVisible()
  await expect(page.locator('.sn-s-row').filter({ hasText: name })).toHaveCount(0)
})

test('"Useful" on an answer is recorded and shown again after a reload', async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem('e2e.m6b')) { sessionStorage.setItem('e2e.m6b', '1'); localStorage.removeItem('sai.lastThreadId') }
  })
  await page.goto('/')
  const question = `e2e useful ${Date.now()}`
  const ask = page.getByRole('textbox', { name: 'Ask Sai…' })
  await ask.fill(question)
  await ask.press('Enter')
  const turn = page.locator('.sn-chat-turn').filter({ hasText: question })
  await expect(turn).toBeVisible({ timeout: 30_000 })

  const feedback = turn.getByRole('group', { name: 'Was this answer useful?' })
  const recorded = page.waitForResponse((r) => r.url().endsWith('/outcome') && r.request().method() === 'POST')
  await feedback.getByRole('button', { name: 'Useful', exact: true }).click()
  const res = await recorded
  expect(res.ok()).toBeTruthy()
  expect(res.request().postDataJSON()).toEqual({ outcome_type: 'ACCEPTED', user_confirmed: true })
  await expect(feedback.getByRole('button', { name: 'Useful', exact: true })).toHaveAttribute('aria-pressed', 'true')

  // The latest outcome of the run is read back: the choice survives a reload, and it can change.
  await page.reload()
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Chat' }).click()
  const again = page.locator('.sn-chat-turn').filter({ hasText: question }).getByRole('group', { name: 'Was this answer useful?' })
  await expect(again.getByRole('button', { name: 'Useful', exact: true })).toHaveAttribute('aria-pressed', 'true', { timeout: 30_000 })
  await again.getByRole('button', { name: 'Not useful' }).click()
  await expect(again.getByRole('button', { name: 'Not useful' })).toHaveAttribute('aria-pressed', 'true')
  await expect(again.getByRole('button', { name: 'Useful', exact: true })).toHaveAttribute('aria-pressed', 'false')
})

test('Growth shows the north-star tiles', async ({ page, request }) => {
  let expected = { recalled: 3, used_in_decision: 1, not_recalled_60d: 2 }
  if (await live(request, '/v1/metrics/north-star')) {
    expected = await (await request.get(`${API}/v1/metrics/north-star`)).json()
  } else {
    test.info().annotations.push({ type: 'stubbed', description: 'north-star and memory routes stubbed: no M6b backend yet' })
    await page.route('**/v1/metrics/north-star', (route) => route.fulfill({ json: { ok: true, ...expected } }))
    await page.route('**/v1/memory?*', (route) => route.fulfill({ json: { ok: true, count: 0, items: [] } }))
  }
  await page.goto('/')
  await page.locator('.sn-orbit [data-id="experience"]').click()
  const tiles = page.getByRole('region', { name: 'Are your highlights working for you?' })
  await expect(tiles).toContainText(`${expected.recalled}Highlights recalled`)
  await expect(tiles).toContainText(`${expected.used_in_decision}Used in a decision`)
  await expect(tiles).toContainText(`${expected.not_recalled_60d}Saved 60+ days, never recalled`)
  await expect(tiles).toContainText('A signal, not a failure')
})
