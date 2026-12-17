/**
 * @vitest-environment happy-dom
 *
 * The open star map reads knowledge again when it grows in the background. fetch and EventSource are MOCK; no model
 * is called.
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import '../../i18n'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const SAI = { id: 'dom_sai', name: 'Sai' }
const source = (id: string, title: string) => ({ id, title, source_kind: 'FILE', imported_at: '2026-11-01T00:00:00Z', active: true, citation_count: 0, primary_region: SAI, also_in: [], source_folder: '' })
const concept = (id: string, title: string) => ({ id, kind: 'CONCEPT', title, display_title: title, status: 'CANDIDATE', payload: { id: `concept.${id}`, canonical_name: title }, source_refs: ['a'], provenance: {}, created_at: '2026-12-09T00:00:00Z' })

class FakeSource {
  static last: FakeSource | null = null
  listeners = new Map<string, (e: MessageEvent) => void>()
  constructor() { FakeSource.last = this }
  addEventListener(type: string, fn: (e: MessageEvent) => void) { this.listeners.set(type, fn) }
  close() { /* nothing to free */ }
  push(id: string, job: string, timestamp: string, open: Record<string, string> = { view: 'city' }) {
    const event = { event_id: id, event_type: 'job.finished', timestamp, safe_metadata: { job, result: 'done', open, workspace_id: 'w' } }
    this.listeners.get('job')?.({ data: JSON.stringify(event) } as MessageEvent)
  }
}

/** MOCK runtime: one source and one concept; `grow` adds a second source and a concept, as an import does. */
function growingRoot() {
  const sources = [source('a', '筆記甲')]
  let candidates = [concept('c1', '舊概念')]
  const reads = { universe: 0 }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/v1/library/sources')) return json({ sources })
    if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
    if (url.endsWith('/v1/library/retrieval')) return { ok: false, status: 404, json: async () => ({ ok: false, error: 'not_available' }) }
    if (url.includes('/v1/claims?')) return json({ claims: [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    if (url.includes('/v1/essence')) return json({ ok: true, essence: null })
    if (url.endsWith('/v1/library') || url.includes('/v1/library?')) return json({ groups: [{ region_id: SAI.id, name: SAI.name, count: sources.length, sources: sources.map(({ id, title }) => ({ id, title })) }] })
    if (url.includes('/v1/universe')) { reads.universe++; return json({ ok: true, candidates, totals: {}, growth_enabled: true, universe: {} }) }
    if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [], placements: [], links: [] } })
    if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
    if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
    return json({})
  }))
  const grow = () => { sources.push(source('b', '筆記乙')); candidates = [...candidates, concept('c2', '新長出的概念')] }
  return { reads, grow }
}

const wait = (ms: number) => act(async () => { await new Promise((r) => setTimeout(r, ms)) })
async function until(pred: () => boolean) {
  for (let i = 0; i < 100; i++) { if (pred()) return; await wait(50) }
  throw new Error('timed out')
}

async function mountMap() {
  vi.stubEnv('DEV', false)
  vi.stubGlobal('EventSource', FakeSource)
  location.hash = '#/atlas'
  const { SaiWorkspace } = await import('./SaiWorkspace')
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter initialEntries={['/']}><SaiWorkspace /></MemoryRouter>) })
  const current = () => host.querySelector<HTMLElement>('.v84-workspace')?.dataset.map === 'current'
  await until(() => current() && FakeSource.last !== null)
  const mapText = () => host.querySelector('#map')?.textContent ?? ''
  return { current, mapText, unmount: async () => { await act(async () => { root.unmount() }); host.remove() } }
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
  location.hash = ''
  FakeSource.last = null
})

it('a growth ending after the page opened re-reads knowledge and the new concept is on the map', async () => {
  const { reads, grow } = growingRoot()
  const { current, mapText, unmount } = await mountMap()
  expect(mapText()).toContain('舊概念')
  expect(mapText()).not.toContain('新長出的概念')
  const before = reads.universe
  await act(async () => { FakeSource.last!.push('old', 'grow', '2000-01-01T00:00:00+00:00') })
  await wait(200)
  expect(reads.universe, 'an ending replayed from before the page opened reads nothing').toBe(before)

  grow()
  await act(async () => { FakeSource.last!.push('g1', 'grow', new Date(Date.now() + 1000).toISOString()) })
  await until(() => reads.universe > before && current())
  await until(() => mapText().includes('新長出的概念'))
  await act(async () => { FakeSource.last!.push('g1', 'grow', new Date(Date.now() + 1000).toISOString()) })
  await wait(200)
  expect(reads.universe, 'the same ending heard again reads nothing').toBe(before + 1)
  await unmount()
}, 30_000)

it('a Library change re-reads knowledge', async () => {
  const { reads, grow } = growingRoot()
  const { unmount } = await mountMap()
  const before = reads.universe
  grow()
  await act(async () => { window.dispatchEvent(new Event('sai:library')) })
  await until(() => reads.universe > before)
  await unmount()
}, 30_000)

async function mountHome() {
  vi.stubEnv('DEV', false)
  vi.stubGlobal('EventSource', FakeSource)
  FakeSource.last = null
  const { SaiWorkspace } = await import('./SaiWorkspace')
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter initialEntries={['/']}><SaiWorkspace /></MemoryRouter>) })
  await until(() => FakeSource.last !== null && host.querySelector('#pstat') !== null)
  const pstat = () => host.querySelector('#pstat')?.textContent ?? ''
  const click = (id: string) => act(async () => { host.querySelector<HTMLElement>(id)!.click() })
  return { pstat, click, unmount: async () => { await act(async () => { root.unmount() }); host.remove() } }
}

const now = () => new Date(Date.now() + 1000).toISOString()

it('two growing turns name the star map once per page load; other endings still name themselves (SAI-567)', async () => {
  growingRoot()
  const { pstat, click, unmount } = await mountHome()
  await click('#bChats')
  await act(async () => { FakeSource.last!.push('g1', 'grow', now()) })
  expect(pstat()).toBe('新長出的概念到星圖上了')
  await click('#bMap')
  await until(() => !pstat().includes('星圖'))
  await click('#bChats')
  await act(async () => { FakeSource.last!.push('g2', 'grow', now()) })
  expect(pstat(), 'the second growing turn adds no note').not.toContain('星圖')
  await act(async () => { FakeSource.last!.push('e1', 'import', now(), { view: 'lib' }) })
  expect(pstat()).toBe('匯入的檔案處理好了')
  await unmount()
}, 30_000)

it('after a reload the replayed growth endings of the last page load bring no note back (SAI-567)', async () => {
  growingRoot()
  const first = await mountHome()
  await first.click('#bChats')
  const t1 = now()
  await act(async () => { FakeSource.last!.push('g1', 'grow', t1) })
  await first.click('#bMap')
  await until(() => !first.pstat().includes('星圖'))
  await first.click('#bChats')
  const t2 = now()
  await act(async () => { FakeSource.last!.push('g2', 'grow', t2) })
  await first.unmount()
  vi.resetModules()

  const second = await mountHome()
  await second.click('#bChats')
  await act(async () => { FakeSource.last!.push('g1', 'grow', t1); FakeSource.last!.push('g2', 'grow', t2) })
  await wait(200)
  expect(second.pstat(), 'g1 was looked at on the map, g2 arrived quiet').not.toContain('星圖')
  await act(async () => { FakeSource.last!.push('g3', 'grow', now()) })
  expect(second.pstat(), 'a new growth after the reload still names the star map').toBe('新長出的概念到星圖上了')
  await second.unmount()
}, 30_000)
