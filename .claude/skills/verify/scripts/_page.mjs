// Opens the run's UI in Playwright (installed Edge on Windows) the way ui/e2e/smoke.spec.ts does,
// and gives a proof() that writes an ARIA snapshot + screenshot into the run's evidence folder.
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { REPO, getJson, loadRun } from './_run.mjs'

const { chromium } = await import(pathToFileURL(path.join(REPO, 'ui/node_modules/playwright/index.mjs')).href)

export async function openSai(feature, { locale = 'zh-TW' } = {}) {
  const run = loadRun()
  const out = path.join(run.evidence, feature)
  fs.mkdirSync(out, { recursive: true })
  const api = `http://127.0.0.1:${run.ports.api}`
  const browser = await chromium.launch({ channel: process.platform === 'win32' ? 'msedge' : undefined, headless: !process.env.VERIFY_HEADED })
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'zh-TW', timezoneId: 'Asia/Taipei' })
  // Same as ui/e2e/firstRun.ts: the first-run tour would cover every screen.
  await page.route('**/v1/first-run', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: { ok: true, tenant_id: 'verify', done: true, empty: false, needed: false }, headers: { 'access-control-allow-origin': '*' } })
    : route.continue())
  await page.addInitScript((l) => localStorage.setItem('sai.ui.locale', l), locale)
  await page.goto(`http://127.0.0.1:${run.ports.ui}/`)
  const crumbs = page.getByRole('navigation', { name: '目前位置與導覽路徑' })
  // A cold vite transforms hundreds of modules on the first load.
  await crumbs.getByRole('button', { name: '今天' }).waitFor({ timeout: 120_000 })
  const side = page.getByRole('complementary').first().getByRole('navigation')

  let step = 0
  const proof = async (name) => {
    const base = path.join(out, `${String(++step).padStart(2, '0')}-${name}`)
    fs.writeFileSync(`${base}.aria.txt`, await page.locator('body').ariaSnapshot(), 'utf8')
    await page.screenshot({ path: `${base}.png` })
    return base
  }
  const meta = (extra) => fs.writeFileSync(path.join(out, 'meta.json'), JSON.stringify({
    feature, run: run.id, scenario: run.scenario, ui_port: run.ports.ui, api_port: run.ports.api, sai_root: run.root, at: new Date().toISOString(), ...extra,
  }, null, 2))
  return { run, page, browser, side, crumbs, proof, meta, out, api: (p) => getJson(api + p) }
}
