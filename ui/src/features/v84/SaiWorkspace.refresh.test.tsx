/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../i18n'
import { localDate } from '../sai-home/self/model'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const SAI = { id: 'dom_sai', name: 'Sai' }
const SOURCE = { id: 'a', title: '筆記甲', source_kind: 'FILE', imported_at: '2026-11-01T00:00:00Z', active: true, citation_count: 0, primary_region: SAI, also_in: [], source_folder: '' }
const concept = { id: 'c1', kind: 'CONCEPT', title: '定價模型', display_title: '定價模型', status: 'CANDIDATE', payload: { id: 'concept.c1', canonical_name: '定價模型' }, source_refs: ['a'], provenance: {}, created_at: '2026-12-09T00:00:00Z' }
const DISTRICT = { sources: 1, since: '', last_seen: '', goals: [], opens: [], opens_more: 0, rejectable: true }
const WEEK = {
  week: { start: '2026-12-14', end: '2026-12-20' }, latest_ended_week: '2026-12-14', numbers: { changes: 1, changes_by_kind: {}, empty: false }, evidence: [], summary: null,
  learned: [{ id: 'dom_new', kind: 'region', title: '新區域', revision: 0, rejectable: true }],
  placed: [{ source_id: 'a', title: '筆記甲', region_id: SAI.id, region_name: SAI.name, placement_id: 'pl1' }],
  new_regions: [{ name: '烘焙', sources: [{ id: 'b', title: '筆記乙' }] }],
}

function serve() {
  const state = { down: false, universe: 0, library: 0, writes: [] as string[], letters: 0, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } as object }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const { pathname } = new URL(String(input), 'http://sai.test')
    const at = (path: string) => pathname.endsWith(path)
    if (at('/v1/universe')) state.universe++
    if (at('/v1/library')) state.library++
    if (state.down) throw new TypeError('Failed to fetch')
    if (/\/v1\/world\/(domains|placements)\/|\/groups\/accept$/.test(pathname)) { state.writes.push(`${init?.method} ${pathname.slice(pathname.indexOf('/v1/'))}`); return json({ ok: true }) }
    if (at('/v1/library/sources')) return json({ sources: [SOURCE] })
    if (at('/v1/library/proposals')) return json({ proposals: [] })
    if (at('/v1/library')) return json({ groups: [{ region_id: SAI.id, name: SAI.name, count: 1, sources: [{ id: 'a', title: '筆記甲' }] }] })
    if (at('/v1/claims')) return json({ claims: [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    if (at('/v1/essence')) return json({ ok: true, essence: null })
    if (at('/v1/universe')) return json({ ok: true, candidates: [concept], totals: {}, growth_enabled: true, universe: {} })
    if (at('/v1/world/graph')) return json({ ok: true, graph: { domains: [{ id: SAI.id, label: SAI.name, lifecycle: 'CANDIDATE' }], placements: [{ id: 'p1', knowledge_ref: 'c1', domain_ref: SAI.id, lifecycle: 'CANDIDATE' }], links: [] } })
    if (at('/v1/world/districts')) return json({ ok: true, districts: { [SAI.id]: DISTRICT } })
    if (at('/v1/reviews/weekly')) return json({ ok: true, ...WEEK })
    if (at('/v1/letter/today')) { state.letters++; return json({ ok: true, letter: state.letter }) }
    if (at('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
    return json({})
  }))
  return state
}

const wait = (ms: number) => act(async () => { await new Promise((r) => setTimeout(r, ms)) })
async function mount(hash: string) {
  vi.stubEnv('DEV', false)
  vi.stubGlobal('EventSource', class { addEventListener() {} close() {} })
  location.hash = hash
  const { SaiWorkspace } = await import('./SaiWorkspace')
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter initialEntries={['/']}><SaiWorkspace /></MemoryRouter>) })
  const until = async (pred: () => boolean) => {
    for (let i = 0; i < 200; i++) { if (pred()) return; await wait(50) }
    throw new Error(`timed out: ${(host.textContent ?? '').replace(/\s+/g, ' ').slice(0, 180)}`)
  }
  const current = () => host.querySelector<HTMLElement>('.v84-workspace')?.dataset.map === 'current'
  await until(current)
  return { host, until, current, unmount: async () => { await act(async () => { root.unmount() }); host.remove() } }
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
  location.hash = ''
})

it('a refresh whose reads all fail leaves the star map as it was', async () => {
  const state = serve()
  const { host, until, current, unmount } = await mount('#/atlas')
  const map = () => host.querySelector('#map')?.textContent ?? ''
  expect(map()).toContain('定價模型')
  const before = state.universe
  state.down = true
  await act(async () => { window.dispatchEvent(new Event('sai:library')) })
  await until(() => state.universe > before)
  await until(current)
  await wait(300)
  await until(current)
  expect(map()).toContain('定價模型')
  expect(map()).toContain('Sai')
  await unmount()
}, 60_000)

describe('a decision in the weekly review refreshes the Library', () => {
  it.each([
    ['不對 on a new region', '[data-lrej="dom_new"]', 'POST /v1/world/domains/dom_new/reject'],
    ['移出', '[data-pdet="pl1"]', 'PATCH /v1/world/placements/pl1'],
    ['開這個區域', '[data-gacc="烘焙"]', 'POST /v1/library/proposals/groups/accept'],
  ])('%s', async (_name, button, write) => {
    const state = serve()
    const { host, until, unmount } = await mount('#/review')
    await until(() => host.querySelector(button) !== null)
    const before = state.library
    await act(async () => { host.querySelector<HTMLElement>(button)!.click() })
    await until(() => state.library > before)
    expect(state.writes).toEqual([write])
    await unmount()
  }, 60_000)
})

it('rejecting a region on the star map refreshes the Library', async () => {
  const state = serve()
  const { host, until, unmount } = await mount('#/atlas/dom_sai')
  await until(() => host.querySelector('#mapside [data-dreject]') !== null)
  const before = state.library
  await act(async () => { host.querySelector<HTMLElement>('#mapside [data-dreject]')!.click() })
  await until(() => state.library > before)
  expect(state.writes).toEqual(['POST /v1/world/domains/dom_sai/reject'])
  await unmount()
}, 60_000)

describe('the letter of today, when the Library changes', () => {
  const letter = (texts: string[], date = localDate(new Date().toISOString())) => ({
    date, since: '', total: 1, counts: {}, status: texts.length ? 'written' : 'empty',
    paragraphs: texts.map((text) => [{ text, refs: [] }]), insight: null, questions: [], evidence: {},
  })
  const changed = () => act(async () => { window.dispatchEvent(new Event('sai:library')) })

  it('is read again, and comes back when the file is Knowledge again', async () => {
    const state = serve()
    state.letter = letter(['讀了一份筆記。'])
    const { host, until, unmount } = await mount('#/letter')
    const text = () => host.querySelector('#v84r-letter')?.textContent ?? ''
    await until(() => text().includes('讀了一份筆記。'))
    state.letter = letter([])
    await changed()
    await until(() => !text().includes('讀了一份筆記。'))
    state.letter = letter(['讀了一份筆記。'])
    await changed()
    await until(() => text().includes('讀了一份筆記。'))
    await unmount()
  }, 60_000)

  it.each<[string, string[], string | undefined]>([
    ['no letter is stored for today', [], undefined],
    ['the letter is of another day', ['昨天的信。'], '2026-11-08'],
  ])('is not asked for when %s', async (_name, texts, date) => {
    const state = serve()
    state.letter = letter(texts, date)
    const { until, unmount } = await mount('#/letter')
    await until(() => state.letters > 0)
    const [read, before] = [state.letters, state.library]
    await changed()
    await until(() => state.library > before)
    expect(state.letters).toBe(read)
    await unmount()
  }, 60_000)
})
