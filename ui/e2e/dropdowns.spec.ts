import { expect, test, type Locator, type Page } from '@playwright/test'

// UI-DROPDOWN-001: every dropdown is a themed list, not the OS-drawn <select> popup, and its
// open list is inside the viewport and on top of everything over its whole area.
// Run against an ISOLATED sandbox runtime (it seeds domains, candidates and highlights):
//   SAI_ROOT=<scratch>/data/sandbox/e2e SAI_ALLOWED_ORIGINS=http://127.0.0.1:5193 python -m sai.runtime.server --sandbox --port 8802
//   VITE_SAI_API=http://127.0.0.1:8802 vite on 127.0.0.1:5193;  E2E_BASE_URL=http://127.0.0.1:5193
// E2E_API names the runtime (default :8802); E2E_SHOTS, when set, is a folder for a screenshot of each open list.

const API = process.env.E2E_API ?? 'http://127.0.0.1:8802'
const SHOTS = process.env.E2E_SHOTS

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem('e2e.firstRun')) localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // keep the 22:30 offer away
  })
})

/** The open list next to `trigger`: its aria-controls, else the one listbox or menu on the page. */
async function listOf(page: Page, trigger: Locator): Promise<Locator> {
  const id = await trigger.getAttribute('aria-controls')
  return id ? page.locator(`[id="${id}"]`) : page.locator('[role="listbox"], [role="menu"]').first()
}

/** Open the list and check it: themed, inside the viewport, topmost at its top, middle and bottom. */
async function openAndCheck(page: Page, trigger: Locator, shot?: string): Promise<Locator> {
  // The control holds no native <select> any more.
  expect(await trigger.evaluate((el) => el.tagName)).not.toBe('SELECT')
  expect(await trigger.evaluate((el) => (el.closest('.sai-picker, .sn-hl-pick, .sn-d-pick') ?? el.parentElement!).querySelectorAll('select').length)).toBe(0)
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  const list = await listOf(page, trigger)
  await expect(list).toBeVisible()
  await page.waitForTimeout(250) // the open animation
  const report = await list.evaluate((el) => {
    // Themed: the first opaque background around the list is dark.
    let bg = 'rgba(0, 0, 0, 0)'
    for (let n: Element | null = el; n && /rgba\(.*, 0\)|transparent/.test(bg); n = n.parentElement) bg = getComputedStyle(n).backgroundColor
    const [r, g, b] = (bg.match(/[\d.]+/g) ?? ['255', '255', '255']).map(Number)
    const pop = (el.closest('.sai-picker__pop, .p-panel, .sn-chat-menu, .sai-search') ?? el).getBoundingClientRect()
    const box = el.getBoundingClientRect()
    const top = Math.max(box.top, pop.top), bottom = Math.min(box.bottom, pop.bottom)
    const left = Math.max(box.left, 0) + 12, right = Math.min(box.right, innerWidth) - 12
    // The top, middle and bottom rows, plus every 16px between, each at the left, centre and right.
    const ys = [top + 6, (top + bottom) / 2, bottom - 6]
    for (let y = top + 22; y < bottom - 6; y += 16) ys.push(y)
    const points = ys.flatMap((y) => [left, (left + right) / 2, right].map((x) => ({ x, y })))
    return {
      role: el.getAttribute('role'),
      luminance: (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255,
      pop: { left: pop.left, top: pop.top, right: pop.right, bottom: pop.bottom },
      viewport: { w: innerWidth, h: innerHeight },
      hits: points.map(({ x, y }) => {
        const hit = document.elementFromPoint(x, y)
        return { x: Math.round(x), y: Math.round(y), inside: !!hit && el.contains(hit), at: hit ? `${hit.tagName}.${hit.className}` : 'none' }
      }),
    }
  })
  expect(['listbox', 'menu']).toContain(report.role)
  expect(report.luminance, 'the open list is dark, not the white OS popup').toBeLessThan(0.25)
  expect(report.pop.left).toBeGreaterThanOrEqual(0)
  expect(report.pop.top).toBeGreaterThanOrEqual(0)
  expect(report.pop.right).toBeLessThanOrEqual(report.viewport.w)
  expect(report.pop.bottom).toBeLessThanOrEqual(report.viewport.h)
  expect(report.hits.filter((h) => !h.inside), 'points of the open list that something else covers').toEqual([])
  if (SHOTS && shot) await page.screenshot({ path: `${SHOTS}/${shot}-${report.viewport.w}x${report.viewport.h}.png` })
  return list
}

const closed = async (trigger: Locator) => expect(trigger).toHaveAttribute('aria-expanded', 'false')

/** ArrowDown (ArrowUp on the last row) + Enter picks the next row. Returns that row's text. */
async function pickNext(page: Page, trigger: Locator, list: Locator): Promise<string> {
  const rows = list.getByRole('option')
  const texts = await rows.allInnerTexts()
  const at = Math.max(0, await rows.evaluateAll((els) => els.findIndex((e) => e.getAttribute('aria-selected') === 'true')))
  const down = at + 1 < texts.length
  const next = texts[down ? at + 1 : at - 1]
  await page.keyboard.press(down ? 'ArrowDown' : 'ArrowUp')
  await page.keyboard.press('Enter')
  await closed(trigger)
  return next.split('\n')[0].trim()
}

/** Escape closes without a change; so does a press outside. */
async function escapeAndOutside(page: Page, trigger: Locator, outside: { x: number; y: number }) {
  const before = await trigger.innerText()
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await page.keyboard.press('Escape')
  await closed(trigger)
  expect(await trigger.innerText()).toBe(before)
  await trigger.click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await page.mouse.click(outside.x, outside.y)
  await closed(trigger)
  expect(await trigger.innerText()).toBe(before)
}

/** The whole check for a themed Select. */
async function exercise(page: Page, trigger: Locator, shot: string, outside = { x: 6, y: 6 }, expectShown = true) {
  const list = await openAndCheck(page, trigger, shot)
  const picked = await pickNext(page, trigger, list)
  if (expectShown) await expect(trigger).toContainText(picked)
  await escapeAndOutside(page, trigger, outside)
  return picked
}

const nav = (page: Page, name: string) => page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name }).click()

const MODELS = Array.from({ length: 44 }, (_, i) => `e2e-model-${String(i).padStart(2, '0')}`)

/** A configured local engine with 44 models: 1 working, 14 out of quota (「無法使用」), the rest unchecked. */
async function stubProviders(page: Page, posts: unknown[]) {
  let model = MODELS[0]
  const view = async (fetched: Record<string, unknown>) => {
    const v = fetched as { next_route: unknown; providers: Record<string, unknown>[] }
    v.next_route = { provider: 'local_openai_compatible', model }
    // The sandbox runtime lists no engines; this is the shape the mock runtime gives its local one.
    v.providers = v.providers.filter((p) => p.id !== 'local_openai_compatible')
    v.providers.push({
      id: 'local_openai_compatible', label: 'Local model', kind: 'local', configured: true, enabled: true, credential: null,
      model, model_source: 'config', env_var: 'SAI_LOCAL_MODEL', env_model: null, config_model: model, env_overridden: false,
      endpoint: 'http://127.0.0.1:11434/v1', known_models: [], health: 'AVAILABLE',
      route: { provider: 'local_openai_compatible', model: MODELS[0], health: 'AVAILABLE' },
      other_routes: MODELS.slice(30).map((m) => ({ provider: 'local_openai_compatible', model: m, health: 'QUOTA_EXHAUSTED' })),
      usage_observed: [], usage_provider_reported: null, usage_tracked: null, usage_tracked_models: {},
      usage_capability: 'Local model - no provider quota.', model_chain: [], chain_next: null,
    })
    return v
  }
  await page.route(/\/v1\/providers(\?.*)?$/, async (route) => route.fulfill({ json: await view(await (await route.fetch()).json()) }))
  await page.route(/\/v1\/providers\/[^/]+\/models(\?.*)?$/, (route) => route.fulfill({ json: { ok: true, models: MODELS } }))
  await page.route(/\/v1\/providers\/[^/]+\/settings$/, async (route) => {
    const body = route.request().postDataJSON() as { model: string }
    posts.push(body)
    model = body.model
    const fetched = await (await page.request.get(`${API}/v1/providers`)).json()
    await route.fulfill({ json: await view(fetched) })
  })
}

for (const viewport of [{ width: 1440, height: 900 }, { width: 1300, height: 850 }]) {
  test.describe(`${viewport.width}x${viewport.height}`, () => {
    test.use({ viewport })
    const corner = { x: viewport.width - 6, y: viewport.height - 6 }

    test('Home View strip: model list over the composer, saved with check:false', async ({ page }) => {
      const posts: unknown[] = []
      await stubProviders(page, posts)
      await page.goto('/next')
      await page.getByRole('button', { name: 'Sai Core' }).click()
      const trigger = page.locator('.sn-panel.open .sai-picker__trigger')
      await expect(trigger).toBeVisible()
      const list = await openAndCheck(page, trigger, 'home-view-strip-model')

      // The bottom group 「無法使用」 is readable: scrolled to the end, its last rows are on top.
      await list.evaluate((el) => { el.scrollTop = el.scrollHeight })
      const last = await list.evaluate((el) => {
        const row = [...el.querySelectorAll('[role="option"]')].at(-1)!.getBoundingClientRect()
        const hit = document.elementFromPoint(row.left + row.width / 2, row.top + row.height / 2)
        return { inside: !!hit && el.contains(hit), bottom: row.bottom, h: innerHeight }
      })
      expect(last.inside).toBe(true)
      expect(last.bottom).toBeLessThanOrEqual(last.h)
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/home-view-strip-model-bottom-${viewport.width}x${viewport.height}.png` })
      await list.evaluate((el) => { el.scrollTop = 0 })

      const picked = await pickNext(page, trigger, list)
      expect(picked).toBe(MODELS[1])
      await expect.poll(() => posts.length).toBe(1)
      expect(posts[0]).toMatchObject({ model: MODELS[1], check: false })
      await expect(trigger).toContainText(MODELS[1])

      // Escape closes the list only; the strip stays open. A press outside closes the list too.
      await escapeAndOutside(page, trigger, { x: 6, y: viewport.height / 2 })
      await expect(page.locator('.sn-panel.open')).toBeVisible()
      expect(posts).toHaveLength(1)
    })

    test('Settings › Development › Editor', async ({ page }) => {
      await page.goto('/next')
      await nav(page, 'Settings')
      const trigger = page.getByRole('combobox', { name: 'Editor' })
      await trigger.scrollIntoViewIfNeeded()
      const before = await trigger.innerText()
      const picked = await exercise(page, trigger, 'settings-editor', corner)
      expect(picked).not.toBe(before)
      expect(await page.evaluate(() => Object.entries(localStorage).find(([k]) => /editor/i.test(k))?.[1])).toBe(picked)
    })

    test('First run: the provider', async ({ page }) => {
      await page.addInitScript(() => { sessionStorage.setItem('e2e.firstRun', '1'); localStorage.removeItem('sai.firstRun.done') })
      await page.goto('/next')
      const trigger = page.getByRole('combobox', { name: 'Provider' })
      await expect(trigger).toBeVisible({ timeout: 15_000 })
      await exercise(page, trigger, 'first-run-provider', corner)
    })

    test('Knowledge: Move to… on a concept', async ({ page }) => {
      await page.goto('/next')
      await nav(page, 'Knowledge')
      await page.getByRole('button', { name: /^Domain: 寫作/ }).click()
      await page.getByRole('button', { name: /^Concept: / }).first().click()
      const trigger = page.getByRole('combobox', { name: 'Move to domain…' })
      await expect(trigger).toBeVisible()
      // An action list: picking asks to confirm the move, and the trigger keeps saying "Move to domain…".
      // Outside the list, inside the inspector: a press on the map would close the inspector too.
      const insp = (await page.locator('.k2-inspector').boundingBox())!
      await escapeAndOutside(page, trigger, { x: insp.x + 10, y: insp.y + 10 })
      const list = await openAndCheck(page, trigger, 'knowledge-move-to')
      const target = (await list.getByRole('option').nth(1).innerText()).trim()
      await page.keyboard.press('ArrowDown')
      await page.keyboard.press('Enter')
      const confirm = page.getByRole('dialog', { name: 'Move a concept' })
      await expect(confirm).toContainText(target)
      await confirm.getByRole('button', { name: 'Cancel' }).click()
      await expect(confirm).toBeHidden()
    })

    test('Settings page: Add engine provider and model', async ({ page }) => {
      await page.goto('/settings?section=engines')
      await page.getByRole('button', { name: '+ Add engine' }).click()
      const drawer = page.getByRole('dialog', { name: 'Add engine' })
      // Outside the list but inside the drawer: a press on the backdrop closes the drawer itself.
      const head = (await drawer.getByRole('heading', { name: 'Add engine' }).boundingBox())!
      const outside = { x: head.x + 4, y: head.y + head.height / 2 }
      await exercise(page, drawer.getByRole('combobox', { name: 'Provider' }), 'settings-add-engine-provider', outside)
      await expect(drawer).toBeVisible()
      // The sandbox has no engines, so the preset's model list is its one current model: open, check, close.
      const model = drawer.getByRole('combobox', { name: 'Model' })
      if (await model.count()) {
        await openAndCheck(page, model, 'settings-add-engine-model')
        await page.keyboard.press('Escape')
        await closed(model)
        await expect(drawer).toBeVisible()
      }
    })

    test('Settings page: an engine drawer model list', async ({ page }) => {
      await stubProviders(page, [])
      await page.goto('/settings?section=engines')
      await page.locator('.sai-engine-card__main').first().click()
      const drawer = page.locator('.sai-drawer[role="dialog"]')
      const trigger = drawer.locator('.sai-picker__trigger').first()
      await expect(trigger).toBeVisible()
      const list = await openAndCheck(page, trigger, 'settings-engine-model')
      await page.keyboard.press('Escape')
      await closed(trigger)
      await expect(drawer).toBeVisible()
      await trigger.click()
      await expect(list).toBeVisible()
      const head = (await drawer.locator('.sai-drawer__head').boundingBox())!
      await page.mouse.click(head.x + 8, head.y + 8) // inside the drawer, outside the list
      await closed(trigger)
    })

    test('Shell: preferred route', async ({ page }) => {
      await page.goto('/shell')
      await exercise(page, page.getByRole('combobox', { name: 'Preferred model provider' }), 'shell-route', { x: viewport.width / 2, y: 6 })
    })

    test('Knowledge universe: attach a candidate to a domain', async ({ page }) => {
      const { graph } = await (await page.request.get(`${API}/v1/world/graph`)).json()
      const cand = graph.knowledge_nodes.find((n: { domain_placements?: unknown[] }) => n.domain_placements?.length)
      await page.goto(`/knowledge?candidate=${cand.id}`)
      const trigger = page.getByTestId('candidate-review-inspector').getByRole('combobox')
      await expect(trigger).toBeVisible({ timeout: 15_000 })
      await exercise(page, trigger, 'universe-attach', corner)
    })

    // Not reachable: /knowledge runs on EMPTY_KNOWLEDGE_PAYLOAD, so no concept opens ConceptWorkspace and
    // its RelationshipExplorer (dataset, domain, source, focus). Those four use the same Select as above.

    test('Highlight note: File under (ConceptPicker)', async ({ page }) => {
      await page.goto('/next')
      await nav(page, 'Knowledge')
      await page.getByRole('button', { name: /^Your highlight: / }).first().click()
      const trigger = page.locator('.sn-hl-pick .p-trigger').first()
      await expect(trigger).toBeVisible()
      const list = await openAndCheck(page, trigger, 'highlight-file-under')
      await page.keyboard.press('Escape')
      await closed(trigger)
      await trigger.click()
      await expect(list).toBeVisible()
      await page.mouse.click(corner.x, corner.y)
      await closed(trigger)
    })

    test('Daily Sync: an item source (PlanEdit)', async ({ page }) => {
      await page.goto('/next')
      await page.getByRole('button', { name: 'Daily Sync' }).click()
      await page.getByRole('button', { name: /^Add (item|your own item)$/ }).first().click()
      const trigger = page.locator('.sn-d-pick .p-trigger')
      const list = await openAndCheck(page, trigger, 'daily-source')
      await pickNext(page, trigger, list)
      await expect(trigger).not.toContainText('Pick a project or highlight')
      await trigger.click()
      await page.keyboard.press('Escape')
      await closed(trigger)
    })

    test('Chat: thread menu and quick search', async ({ page }) => {
      await page.goto('/next')
      const ask = page.getByRole('textbox', { name: 'Ask Sai…' })
      await ask.fill(`e2e dropdowns ${Date.now()}`)
      await ask.press('Enter')
      await page.getByRole('button', { name: '↗ See the full chat' }).click({ timeout: 30_000 })
      const menuButton = page.getByRole('button', { name: /More actions for/ }).first()
      await expect(menuButton).toBeVisible({ timeout: 30_000 })
      await menuButton.click()
      const menu = page.getByRole('menu')
      await expect(menu).toBeVisible()
      const box = (await menu.boundingBox())!
      expect(box.y + box.height).toBeLessThanOrEqual(viewport.height)
      expect(await menu.evaluate((el) => { const r = el.getBoundingClientRect(); return el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)) })).toBe(true)
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/chat-thread-menu-${viewport.width}x${viewport.height}.png` })
      await page.keyboard.press('Escape')
      await expect(menu).toBeHidden()

      await page.keyboard.press('Control+k')
      const search = page.getByRole('combobox', { name: /search/i }).last()
      await search.fill('e2e')
      const results = page.locator('#sai-search-results')
      await expect(results).toBeVisible()
      expect(await results.evaluate((el) => { const r = el.getBoundingClientRect(); return r.bottom <= innerHeight && el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + 10)) })).toBe(true)
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/quick-search-${viewport.width}x${viewport.height}.png` })
      await page.keyboard.press('Escape')
      await expect(results).toBeHidden()
    })
  })
}
