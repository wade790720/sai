import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { REPO, getJson, loadRun } from './_run.mjs'

const load = (p) => import(pathToFileURL(path.join(REPO, 'ui/node_modules', p)).href)
const { chromium } = await load('playwright/index.mjs')
export const { expect } = await load('@playwright/test/index.mjs')

export const launchBrowser = () => chromium.launch({
  channel: process.platform === 'win32' ? 'msedge' : undefined,
  headless: !process.env.VERIFY_HEADED,
})

export async function importFile(page, file) {
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '匯入檔案', exact: true }).click()
  await (await chooser).setFiles(file)
}

const openRequests = new WeakMap()

// Before a measurement: every fetch has ended, no finite animation runs, and two looks half a
// second apart find each text under `view` in the same place. A fixed wait is too short on a busy machine.
export async function still(page, view = 'body') {
  let last = ''
  await expect.poll(async () => {
    const open = [...openRequests.get(page)].map((r) => r.url())
    if (open.length) return `waiting for ${open.join(' ')}`
    const { fading, places } = await page.evaluate((view) => ({
      fading: document.getAnimations().filter((a) => a.playState === 'running' && a.effect.getComputedTiming().endTime !== Infinity).map((a) => a.effect.target?.outerHTML.slice(0, 80)),
      places: [...document.querySelectorAll(`${view} *`)]
        .filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && e.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
        .map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top)] }).join(' '),
    }), view)
    const before = last
    last = fading.length ? '' : places
    return fading.length ? `fading: ${fading.join(' ')}` : !places ? 'no text' : places === before ? 'still' : 'moving'
  }, { intervals: [500], timeout: 30_000, message: `${view} stands still` }).toBe('still')
}

export async function openPage(browser, feature, { locale = 'zh-TW', firstRun = false } = {}) {
  const run = loadRun()
  const out = path.join(run.evidence, feature)
  fs.rmSync(out, { recursive: true, force: true })
  fs.mkdirSync(out, { recursive: true })
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-TW', timezoneId: 'Asia/Taipei' })
  const page = await context.newPage()
  const requests = new Set()
  openRequests.set(page, requests)
  page.on('request', (r) => { if (r.resourceType() === 'fetch') requests.add(r) })
  for (const end of ['requestfinished', 'requestfailed']) page.on(end, (r) => requests.delete(r))
  await page.route('**/v1/first-run', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: { ok: true, tenant_id: 'verify', done: !firstRun, empty: firstRun, needed: firstRun }, headers: { 'access-control-allow-origin': '*' } })
    : route.continue())
  await page.addInitScript((l) => localStorage.setItem('sai.ui.locale', l), locale)
  const crumbs = page.getByRole('navigation', { name: '目前位置與導覽路徑' })
  const side = page.getByRole('complementary').first().getByRole('navigation')
  const goto = async () => {
    await page.goto(`http://127.0.0.1:${run.ports.ui}/`)
    // A cold vite transforms hundreds of modules on the first load.
    if (!firstRun) await expect(crumbs.getByRole('button')).toHaveText(['今天'], { timeout: 120_000 })
  }

  const faults = []
  let step = 0
  const shot = async (base) => {
    fs.writeFileSync(`${base}.aria.txt`, await page.locator('body').ariaSnapshot(), 'utf8')
    await page.screenshot({ path: `${base}.png`, animations: 'disabled', caret: 'hide' })
  }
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
  return { run, page, context, side, crumbs, goto, proof, meta, api, faults }
}
