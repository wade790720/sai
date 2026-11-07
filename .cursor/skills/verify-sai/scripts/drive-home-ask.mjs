#!/usr/bin/env node
/**
 * Callers: verify-sai/SKILL.md Drive; features/ask-on-home.md.
 * Drives ask-on-home against VERIFY_UI_PORT; writes artifacts/<run_id>/ask-on-home/
 * (meta.json, *.aria.txt, *.png). Reads run.env. User: "1. 要 2.要"
 */
import { chromium } from '../../../../ui/node_modules/playwright/index.mjs'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(__dirname, '../../../..')

function loadEnvFile(p) {
  const out = {}
  for (const line of fs.readFileSync(p, 'utf8').split(/\r?\n/)) {
    const m = line.match(/^([A-Za-z_][A-Za-z0-9_]*)=(.*)$/)
    if (m) out[m[1]] = m[2]
  }
  return out
}

function resolveRunEnv() {
  if (process.env.VERIFY_RUN_ENV && fs.existsSync(process.env.VERIFY_RUN_ENV)) {
    return process.env.VERIFY_RUN_ENV
  }
  const id = process.env.VERIFY_RUN_ID
  if (!id) throw new Error('VERIFY_RUN_ID or VERIFY_RUN_ENV required')
  const tmp = process.env.TEMP || process.env.TMPDIR || '/tmp'
  const candidate = path.join(tmp, `sai-verify-${id}`, '.verify', 'run.env')
  if (!fs.existsSync(candidate)) throw new Error(`run.env not found: ${candidate}`)
  return candidate
}

const env = loadEnvFile(resolveRunEnv())
const uiPort = env.VERIFY_UI_PORT || '5199'
const runtimePort = env.VERIFY_RUNTIME_PORT || '8799'
const runId = env.VERIFY_RUN_ID
const saiRoot = env.SAI_ROOT
const baseURL = `http://127.0.0.1:${uiPort}`

if (runtimePort === '8787') {
  console.error('REFUSE: runtime port is 8787')
  process.exit(2)
}

const outDir = path.join(repoRoot, '.cursor/skills/verify-sai/artifacts', runId, 'ask-on-home')
fs.mkdirSync(outDir, { recursive: true })

const question = `verify-sai ask ${Date.now()}`
const title = `Verify ${Date.now()}`

const browser = await chromium.launch({ channel: 'msedge', headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
// The first-run flow belongs to an empty Workspace; stub the check so it never blocks the ask box.
await page.route('**/v1/first-run', (route) => route.request().method() === 'GET'
  ? route.fulfill({ json: { ok: true, tenant_id: 'verify', done: true, empty: false, needed: false }, headers: { 'access-control-allow-origin': '*' } })
  : route.continue())
await page.addInitScript(() => {
  localStorage.setItem('sai.ui.locale', 'en')
  localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
  localStorage.removeItem('sai.lastThreadId')
})

await page.goto(baseURL + '/', { waitUntil: 'domcontentloaded', timeout: 60_000 })
const ask = page.getByRole('textbox', { name: 'Ask Sai…' })
await ask.waitFor({ timeout: 30_000 })
await ask.fill(question)
await ask.press('Enter')

const panel = page.getByRole('complementary', { name: "Sai's answer" })
await panel.waitFor({ timeout: 30_000 })
await page.waitForTimeout(1500)

const aria = await page.locator('body').ariaSnapshot()
fs.writeFileSync(path.join(outDir, 'after-ask.aria.txt'), aria, 'utf8')
await page.screenshot({ path: path.join(outDir, 'after-ask.png'), fullPage: true })

const fullChat = panel.getByRole('button', { name: /See the full chat/ })
if (await fullChat.count()) {
  await fullChat.click()
  const list = page.getByRole('complementary', { name: 'Conversations' })
  await list.waitFor({ timeout: 15_000 })
  const more = list.getByRole('button', { name: /More actions for/ }).first()
  if (await more.count()) {
    await more.click()
    await page.getByRole('menuitem', { name: 'Rename' }).click()
    const rename = list.getByRole('textbox', { name: 'Rename' })
    await rename.fill(title)
    await rename.press('Enter')
    await list.getByText(title).waitFor({ timeout: 10_000 })
    await list.getByRole('button', { name: `More actions for ${title}` }).click()
    await page.getByRole('menuitem', { name: 'Delete' }).click()
    await list.getByRole('group', { name: 'Delete this chat?' }).getByRole('button', { name: 'Delete' }).click()
  }
  fs.writeFileSync(path.join(outDir, 'after-chat.aria.txt'), await page.locator('body').ariaSnapshot(), 'utf8')
  await page.screenshot({ path: path.join(outDir, 'after-chat.png'), fullPage: true })
}

const meta = {
  feature_id: 'ask-on-home',
  entry_point: 'home Ask Sai… textbox',
  runtime_port: Number(runtimePort),
  ui_port: Number(uiPort),
  sai_root: saiRoot,
  question,
  title,
  at: new Date().toISOString(),
}
fs.writeFileSync(path.join(outDir, 'meta.json'), JSON.stringify(meta, null, 2), 'utf8')

await browser.close()
console.log(`ask-on-home proof written to ${outDir}`)
