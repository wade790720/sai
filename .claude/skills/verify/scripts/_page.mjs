// Opens the run's UI in Playwright (installed Edge on Windows) the way ui/e2e/smoke.spec.ts does.
// proof() writes an ARIA snapshot + screenshot into the run's evidence folder.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { REPO, getJson, loadRun } from './_run.mjs'

const load = (p) => import(pathToFileURL(path.join(REPO, 'ui/node_modules', p)).href)
const { chromium } = await load('playwright/index.mjs')
export const { expect } = await load('@playwright/test/index.mjs')

// Below normal, so a verify run leaves the machine usable; Edge and its renderers inherit it.
os.setPriority(os.constants.priority.PRIORITY_BELOW_NORMAL)

export const launchBrowser = () => chromium.launch({
  channel: process.platform === 'win32' ? 'msedge' : undefined,
  headless: !process.env.VERIFY_HEADED,
})

// A fresh context per journey: its own localStorage, same runtime.
export async function openPage(browser, feature, { locale = 'zh-TW', firstRun = false } = {}) {
  const run = loadRun()
  const out = path.join(run.evidence, feature)
  // A rerun of a journey in the same run replaces its proof, so no stale FAILED shot sits beside a pass.
  fs.rmSync(out, { recursive: true, force: true })
  fs.mkdirSync(out, { recursive: true })
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-TW', timezoneId: 'Asia/Taipei' })
  const page = await context.newPage()
  // Same as ui/e2e/firstRun.ts: the first-run tour would cover every screen.
  await page.route('**/v1/first-run', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: { ok: true, tenant_id: 'verify', done: !firstRun, empty: firstRun, needed: firstRun }, headers: { 'access-control-allow-origin': '*' } })
    : route.continue())
  await page.addInitScript((l) => localStorage.setItem('sai.ui.locale', l), locale)
  const crumbs = page.getByRole('navigation', { name: '目前位置與導覽路徑' })
  const side = page.getByRole('complementary').first().getByRole('navigation')
  const goto = async () => {
    await page.goto(`http://127.0.0.1:${run.ports.ui}/`)
    // A cold vite transforms hundreds of modules on the first load.
    if (!firstRun) await expect(crumbs.getByRole('button')).toHaveText(['Sai', '今天'], { timeout: 120_000 })
  }

  let step = 0
  const shot = async (base) => {
    fs.writeFileSync(`${base}.aria.txt`, await page.locator('body').ariaSnapshot(), 'utf8')
    await page.screenshot({ path: `${base}.png`, animations: 'disabled', caret: 'hide' })
  }
  // themes: also capture the other theme through the real toggle, then switch back.
  const proof = async (name, { themes = false } = {}) => {
    const base = path.join(out, `${String(++step).padStart(2, '0')}-${name}`)
    await shot(base)
    if (themes) {
      const toggle = page.getByRole('button', { name: '切換深色/淺色（T）' })
      const root = page.locator('[data-theme]').first()
      const was = await root.getAttribute('data-theme')
      await toggle.click()
      await expect(root).not.toHaveAttribute('data-theme', was)
      await shot(`${base}-${await root.getAttribute('data-theme')}`)
      await toggle.click()
      await expect(root).toHaveAttribute('data-theme', was)
    }
    return base
  }
  const meta = (extra) => fs.writeFileSync(path.join(out, 'meta.json'), JSON.stringify({
    feature, run: run.id, scenario: run.scenario, ui_port: run.ports.ui, api_port: run.ports.api, sai_root: run.root, at: new Date().toISOString(), ...extra,
  }, null, 2))
  const api = (p) => getJson(`http://127.0.0.1:${run.ports.api}${p}`, { Origin: `http://127.0.0.1:${run.ports.ui}` })
  return { run, page, context, side, crumbs, goto, proof, meta, api, out }
}
