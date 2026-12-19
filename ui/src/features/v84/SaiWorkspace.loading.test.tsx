/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import '../../i18n'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const SAI = { id: 'dom_sai', name: 'Sai' }
const concept = { id: 'c1', kind: 'CONCEPT', title: '定價模型', status: 'CANDIDATE', payload: { id: 'concept.pricing' }, created_at: '2026-12-09T00:00:00Z' }

/** The runtime, with every read held until `release()`, the Library list until `releaseLibrary()`, and /v1/universe failing while `universeDown` is set. */
function slowRoot() {
  let release = () => {}
  let releaseLibrary = () => {}
  const held = new Promise<void>((r) => { release = r })
  const heldLibrary = new Promise<void>((r) => { releaseLibrary = r })
  const state = { universeDown: false }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    await held
    if (url.endsWith('/v1/library')) await heldLibrary
    if (url.includes('/v1/universe')) {
      return state.universeDown
        ? { ok: false, status: 500, json: async () => ({ ok: false, error: 'boom' }) }
        : json({ ok: true, candidates: [concept], totals: {}, growth_enabled: false, universe: {} })
    }
    if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [{ id: SAI.id, label: SAI.name, lifecycle: 'CANDIDATE' }], placements: [{ id: 'p1', knowledge_ref: 'c1', domain_ref: SAI.id, lifecycle: 'CANDIDATE' }], links: [] } })
    if (url.includes('/v1/library/sources')) return json({ sources: [] })
    if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
    if (url.includes('/v1/claims?')) return json({ claims: [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    if (url.endsWith('/v1/library') || url.includes('/v1/library?')) return json({ groups: [] })
    if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
    if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
    return json({})
  }))
  return { release, releaseLibrary, state }
}

const wait = (ms: number) => act(async () => { await new Promise((r) => setTimeout(r, ms)) })
async function until(pred: () => boolean, what: string) {
  for (let i = 0; i < 100; i++) { if (pred()) return; await wait(50) }
  throw new Error(`timed out waiting for ${what}`)
}

async function mountMap() {
  vi.stubEnv('DEV', false)
  vi.stubGlobal('EventSource', class { addEventListener() {} close() {} })
  location.hash = '#/atlas'
  const host = document.createElement('div')
  document.body.append(host)
  // Every DOM change is checked as it lands: the workspace may never sit empty with neither the loading line nor the map.
  const blanks: string[] = []
  const watch = new MutationObserver(() => {
    const ws = host.querySelector('.v84-workspace')
    if (ws && !ws.classList.contains('v84r-loading') && !ws.querySelector('#map')) blanks.push(ws.outerHTML.slice(0, 120))
  })
  watch.observe(host, { childList: true, subtree: true })
  const { SaiWorkspace } = await import('./SaiWorkspace')
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter initialEntries={['/']}><SaiWorkspace /></MemoryRouter>) })
  const status = () => host.querySelector('[role="status"]')?.textContent ?? ''
  const alert = () => host.querySelector('[role="alert"]')?.textContent ?? ''
  const drawn = () => host.querySelectorAll('#gdist .dist').length > 0
  return { host, blanks, status, alert, drawn, unmount: async () => { watch.disconnect(); await act(async () => { root.unmount() }); host.remove() } }
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
  location.hash = ''
})

it('shows the loading line until the map is drawn, and never an empty workspace', async () => {
  const runtime = slowRoot()
  const view = await mountMap()
  await wait(300)
  expect(view.status(), 'the reads are still out').toBe('正在讀取你的資料…')
  expect(view.drawn()).toBe(false)

  await act(async () => { runtime.release() })
  await wait(300)
  expect(view.status(), 'the Library list is still out').toBe('正在讀取你的資料…')
  expect(view.drawn()).toBe(false)

  await act(async () => { runtime.releaseLibrary() })
  await until(view.drawn, 'the map')
  expect(view.host.querySelector('.v84r-loading'), 'the map replaced the loading line').toBeNull()
  const map = view.host.querySelector('#map')
  await wait(300)
  expect(view.host.querySelector('#map'), 'drawn once, not again when the Library arrived').toBe(map)
  expect(view.blanks, 'the workspace was empty between the data and the map').toEqual([])
  await view.unmount()
}, 30_000)

it('shows an error with a retry when the knowledge read fails, then the map after the retry', async () => {
  const runtime = slowRoot()
  runtime.state.universeDown = true
  const view = await mountMap()
  await act(async () => { runtime.release(); runtime.releaseLibrary() })
  await until(() => view.alert() !== '', 'the error line')
  expect(view.alert()).toBe('讀取失敗。請確認 Sai 已啟動。')
  expect(view.drawn(), 'no map drawn from a failed read').toBe(false)
  expect(view.status(), 'not still loading').toBe('')

  runtime.state.universeDown = false
  const retry = [...view.host.querySelectorAll('button')].find((b) => b.textContent === '再試一次')
  expect(retry).toBeDefined()
  await act(async () => { retry!.click() })
  await until(view.drawn, 'the map after the retry')
  expect(view.alert()).toBe('')
  await view.unmount()
}, 30_000)
