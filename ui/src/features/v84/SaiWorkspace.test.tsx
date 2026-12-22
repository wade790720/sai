/**
 * @vitest-environment happy-dom
 */
import { act as reactAct } from 'react'
import { createRoot as reactCreateRoot, type Root } from 'react-dom/client'
import { BrowserRouter, MemoryRouter } from 'react-router-dom'
import { AsyncLocalStorage } from 'node:async_hooks'
import { afterEach, beforeEach, describe, expect, it as vitestIt, vi } from 'vitest'
import '../../i18n'
import { keepForwardEntries } from './replica/history.testing'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let ended = false
let gen = 0
const owner = new AsyncLocalStorage<number>()
const stale = () => ended || owner.getStore() !== gen
type Body = (...args: unknown[]) => void | Promise<void>
const it = Object.assign(
  (name: string, fn: Body, timeout?: number) => vitestIt(name, () => owner.run(gen, fn), timeout),
  { each: (cases: unknown[]) => (name: string, fn: Body, timeout?: number) =>
    vitestIt.each(cases)(name, (...args: unknown[]) => owner.run(gen, () => fn(...args)), timeout) },
) as unknown as typeof vitestIt
const open = new Set<Promise<unknown>>()
const roots = new Set<Root>()
const act = (<T,>(callback: () => T | Promise<T>): Promise<T> => {
  if (stale()) throw new Error('act() after the test ended')
  const done = Promise.resolve(reactAct(callback as () => Promise<T>))
  open.add(done)
  void done.finally(() => open.delete(done)).catch(() => undefined)
  return done
}) as typeof reactAct
function createRoot(host: HTMLElement): Root {
  const root = reactCreateRoot(host)
  const unmount = root.unmount.bind(root)
  root.unmount = () => { roots.delete(root); unmount() }
  roots.add(root)
  return root
}
async function load<T>(importer: () => Promise<T>): Promise<T> {
  if (stale()) throw new Error('load() after the test ended')
  const m = await importer()
  if (stale()) throw new Error('import finished after the test ended')
  return m
}
beforeEach(() => { ended = false; gen++ })
afterEach(async () => {
  ended = true
  vi.useRealTimers()
  await Promise.allSettled([...open])
  for (const root of [...roots]) await reactAct(async () => { root.unmount() })
  document.body.replaceChildren()
})
const mapState = (host: HTMLElement) => host.querySelector<HTMLElement>('.v84-workspace')?.dataset.map

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })

function emptyRoot(together: unknown = { since: null, today: '2026-11-09', conversations: 0 }) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/v1/workspace/together')) return together === 'fail' ? { ok: false, status: 500, json: async () => ({ ok: false }) } : json({ ok: true, ...(together as object) })
    if (url.includes('/v1/universe')) return json({ ok: true, candidates: [], totals: {}, growth_enabled: false })
    if (url.endsWith('/v1/library')) return json({ groups: [] })
    if (url.includes('/v1/library/sources')) return json({ sources: [] })
    if (url.includes('/v1/providers')) return json({ providers: [] })
    if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
    if (url.includes('/v1/conversations')) return json({ threads: [] })
    if (url.includes('gdrive')) return json({ connected: false, configured: false, picker_configured: false, imports: [] })
    if (url.endsWith('/__sai/volume')) return json({ volumes: [['empty', '空'], ['3y', '3 年']], current: 'empty' })
    return json({})
  }))
}

const SAI = { id: 'dom_sai', name: 'Sai' }
const librarySource = (id: string, title: string, region = SAI) => ({ id, title, source_kind: 'FILE', imported_at: '2026-11-01T00:00:00Z', active: true, citation_count: 0, primary_region: region, also_in: [], source_folder: '' })
type LibrarySource = ReturnType<typeof librarySource>

function libraryRoot(sources: () => LibrarySource[], ready: Promise<void> = Promise.resolve()) {
  const groups = () => [...new Map(sources().map((x) => [x.primary_region.id, x.primary_region])).values()].map((r) => {
    const inside = sources().filter((x) => x.primary_region.id === r.id)
    return { region_id: r.id, name: r.name, count: inside.length, sources: inside.map(({ id, title }) => ({ id, title })) }
  })
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/v1/library/sources')) return json({ sources: sources() })
    if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
    if (url.endsWith('/v1/library/retrieval')) return { ok: false, status: 404, json: async () => ({ ok: false, error: 'not_available' }) }
    if (url.includes('/v1/claims?')) return json({ claims: [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    if (url.includes('/v1/essence')) return json({ ok: true, essence: null })
    if (url.endsWith('/v1/library') || url.includes('/v1/library?')) return json({ groups: groups() })
    if (url.includes('/v1/universe')) { await ready; return json({ ok: true, candidates: [], totals: {}, growth_enabled: false, universe: {} }) }
    if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [], placements: [], links: [] } })
    if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
    if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
    return json({})
  }))
}

/** Waits in short act() steps until `pred` holds; one long act() would hold a page change back until it ends. */
async function until(pred: () => boolean, host: HTMLElement = document.body, tries = 100) {
  for (let i = 0; i < tries; i++) { if (pred()) return; await act(async () => { await new Promise((r) => setTimeout(r, 50)) }) }
  throw new Error(`timed out: ${(host.textContent ?? '').replace(/\s+/g, ' ').slice(0, 180)}`)
}

async function mount() {
  const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter initialEntries={['/']}><SaiWorkspace /></MemoryRouter>) })
  const waitFor = (pred: () => boolean) => until(pred, host)
  const unmount = async () => { await act(async () => { root.unmount() }); host.remove() }
  return { host, waitFor, unmount }
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
  location.hash = ''
})

describe('SaiWorkspace in a production build', () => {
  it('has no 「顯示 MOCK」 switch', async () => {
    vi.stubEnv('DEV', false)
    emptyRoot()
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    await until(() => host.querySelector('#doc [data-go="doc:lib"]') !== null, host)

    const ws = host.querySelector('.v84-workspace')
    expect(ws, 'workspace drawn').not.toBeNull()
    expect(host.querySelector('#bMock')).toBeNull()
    expect(host.querySelector('[data-mock], .v84r-todo, .v84r-mockblock')).toBeNull()
    expect(host.textContent).not.toContain('MOCK')
    expect(host.querySelectorAll('#doc [data-go="doc:lib"]')).toHaveLength(1)

    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)

  it.each([
    ['a real start date', { since: '2026-08-09', today: '2026-11-09', conversations: 37 }, '我們一起走了 3 個月', '37 則對話'],
    ['no record yet', { since: null, today: '2026-11-09', conversations: 0 }, null, null],
    ['a failed read', 'fail', null, null],
  ])('sidebar time together with %s', async (_name, together, text, title) => {
    vi.stubEnv('DEV', false)
    emptyRoot(together)
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    await until(() => host.querySelector('.since') !== null, host)

    const since = host.querySelector<HTMLElement>('.since')
    expect(since).not.toBeNull()
    expect(since!.hidden).toBe(text === null)
    expect(since!.textContent).toBe(text ?? '')
    expect(since!.title).toBe(title ?? '')
    expect(since!.hasAttribute('data-mock')).toBe(false)

    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)
})

describe('developer mode in the workspace', () => {
  it.each([
    ['start:prd', (): void => { vi.stubEnv('MODE', 'prd') }, false],
    ['start:dev', (): void => undefined, true],
  ] as const)('%s: no 真資料 tag on 今天 or a panel; the 資料量 switch only in developer mode', async (_name, stub, dev) => {
    stub()
    emptyRoot()
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    await until(() => host.querySelector('#doc') !== null, host)

    expect(host.querySelector('#doc')?.textContent).not.toContain('真資料')
    expect(host.querySelector('.v84r-realchip, .v84r-partchip')).toBeNull()
    expect(host.querySelector('.v84-volumes') !== null).toBe(dev)

    await act(async () => { host.querySelector<HTMLElement>('#bSettings')?.click() })
    await until(() => host.querySelector('.v84r-panelwrap .sn-set-page') !== null, host)
    expect(host.querySelector('.v84r-panelwrap .sn-set-page')).not.toBeNull()
    expect(host.querySelector('#ladder')?.textContent).toContain('設定')
    expect(host.querySelector('#side')?.textContent).not.toContain('真資料')

    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)
})

describe('the star map reads the Library regions', () => {
  it('draws a region with its source count, links to its originals, and redraws after a source moves', async () => {
    vi.stubEnv('DEV', false)
    const sai = { id: 'dom_sai', name: 'Sai' }
    const at = (region: typeof sai | null) => ({ primary_region: region, also_in: [], source_folder: '' })
    let groups = [
      { region_id: 'dom_sai', name: 'Sai', count: 23, sources: [{ id: 'a', title: '檢索筆記甲' }, { id: 'b', title: '檢索筆記乙' }] },
      { region_id: null, name: '未歸屬', count: 1, sources: [{ id: 'c', title: '不該成為節點' }] },
    ]
    const sources = [
      { id: 'a', title: '檢索筆記甲', source_kind: 'FILE', imported_at: '2026-11-01T00:00:00Z', active: true, citation_count: 0, ...at(sai) },
      { id: 'b', title: '檢索筆記乙', source_kind: 'FILE', imported_at: '2026-11-02T00:00:00Z', active: true, citation_count: 0, ...at(sai) },
      { id: 'c', title: '不該成為節點', source_kind: 'FILE', imported_at: null, active: true, citation_count: 0, ...at(null) },
    ]
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/v1/library/sources')) return json({ sources })
      if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
      if (url.endsWith('/v1/library/retrieval')) return { ok: false, status: 404, json: async () => ({ ok: false, error: 'not_available' }) }
      if (url.includes('/v1/claims?')) return json({ claims: [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
      if (url.includes('/v1/essence')) return json({ ok: true, essence: null })
      if (url.endsWith('/v1/library') || url.includes('/v1/library?')) return json({ groups })
      if (url.includes('/v1/universe')) return json({ ok: true, candidates: [], totals: {}, growth_enabled: false, universe: {} })
      if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [], placements: [], links: [] } })
      if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
      if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
      return json({})
    }))
    location.hash = '#/atlas'
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter initialEntries={['/map']}><SaiWorkspace /></MemoryRouter>) })

    const waitFor = async (pred: () => boolean | Promise<boolean>) => {
      for (let i = 0; i < 100; i++) {
        if (await pred()) return
        await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
      }
      throw new Error(`timed out: ${(host.textContent ?? '').replace(/\s+/g, ' ').slice(0, 180)}`)
    }
    await waitFor(() => (host.textContent ?? '').includes('23 份來源'))
    const mapText = host.querySelector('#map')?.textContent ?? ''
    expect(mapText).toContain('Sai')
    expect(mapText).toContain('23 份來源')
    expect(mapText).not.toContain('待提煉')
    expect(mapText).toContain('未歸屬')
    expect(mapText).not.toContain('檢索筆記甲')
    expect(host.textContent).not.toContain('星圖上還沒有區域')

    await waitFor(async () => {
      const node = Array.from(host.querySelectorAll('#map .dist')).find((el) => el.querySelector('.dl')?.textContent === 'Sai')
      await act(async () => { node?.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
      return !!host.querySelector('#mapside [data-go="shelf:dom_sai"]')
    })
    await act(async () => { host.querySelector<HTMLElement>('#mapside [data-go="shelf:dom_sai"]')?.click() })
    await waitFor(() => !!host.querySelector('[data-testid="v85-lib-region-page"][data-region-id="dom_sai"]'))
    expect(host.querySelector('[data-testid="v85-lib-region-page"]')?.textContent).toContain('檢索筆記乙')
    await act(async () => { host.querySelector<HTMLElement>('[data-testid="v85-region-on-map"]')?.click() })
    await waitFor(() => (host.querySelector('#mapside h2')?.textContent ?? '') === 'Sai')

    groups = [{ region_id: 'dom_new', name: '新區域', count: 4, sources: [] }, groups[1]]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await waitFor(() => !!host.querySelector('#bMap'))
    await act(async () => { host.querySelector<HTMLElement>('#bMap')?.click() })
    await waitFor(() => (host.querySelector('#map')?.textContent ?? '').includes('新區域'))
    expect(host.querySelector('#map')?.textContent).toContain('4 份來源')
    expect(host.querySelector('#map')?.textContent).not.toContain('23 份來源')

    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)

  it('keeps the Library screen mounted when a region count changes, and the map shows the new count after leaving', async () => {
    vi.stubEnv('DEV', false)
    const src = librarySource
    let sources = [src('a', '檢索筆記甲'), src('b', '檢索筆記乙')]
    libraryRoot(() => sources)
    location.hash = '#/library/shelf/dom_sai'
    const { host, waitFor, unmount } = await mount()
    const regionPage = () => host.querySelector('[data-testid="v85-lib-region-page"][data-region-id="dom_sai"]')
    await waitFor(() => (regionPage()?.textContent ?? '').includes('檢索筆記乙') && mapState(host) !== 'restarting')
    const before = regionPage()
    expect(before).not.toBeNull()

    sources = [...sources, src('c', '檢索筆記丙')]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await waitFor(() => (regionPage()?.textContent ?? '').includes('檢索筆記丙'))
    expect(mapState(host)).toBe('held')
    expect(before?.isConnected).toBe(true)
    expect(regionPage()).toBe(before)

    await act(async () => { host.querySelector<HTMLElement>('#bMap')?.click() })
    await waitFor(() => (host.querySelector('#map')?.textContent ?? '').includes('3 份來源'))
    await waitFor(() => location.hash === '#/atlas' && !(host.querySelector('#ladder')?.textContent ?? '').includes('今天'))
    await unmount()
  }, 30_000)

  it('「在星圖看」 on a region added while the map waits opens that region', async () => {
    vi.stubEnv('DEV', false)
    let sources = [librarySource('a', '檢索筆記甲')]
    libraryRoot(() => sources)
    location.hash = '#/library/shelf/dom_sai'
    const { host, waitFor, unmount } = await mount()
    await waitFor(() => (host.textContent ?? '').includes('檢索筆記甲') && mapState(host) !== 'restarting')

    sources = [...sources, librarySource('n', '新區域的筆記', { id: 'dom_new', name: '新區域' })]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await waitFor(() => mapState(host) === 'held')
    const go = document.createElement('button')
    go.dataset.go = 'shelf:dom_new'
    host.append(go)
    await act(async () => { go.click() })
    const link = () => host.querySelector<HTMLElement>('[data-region-id="dom_new"] [data-testid="v85-region-on-map"]')
    await waitFor(() => !!link())
    await act(async () => { link()?.click() })
    await waitFor(() => location.hash === '#/atlas/dom_new' && (host.querySelector('#ladder')?.textContent ?? '').includes('新區域'))
    await unmount()
  }, 30_000)

  it('「在星圖看」 after a region left the held map opens the region asked for, not the one now at its row', async () => {
    vi.stubEnv('DEV', false)
    const at = (id: string, name: string) => ({ id, name })
    const jia = at('dom_jia', '甲區'), yi = at('dom_yi', '乙區'), bing = at('dom_bing', '丙區')
    let sources = [librarySource('a', '甲的筆記', jia), librarySource('b', '乙的筆記', yi), librarySource('c', '丙的筆記', bing)]
    libraryRoot(() => sources)
    location.hash = '#/library/shelf/dom_yi'
    const { host, waitFor, unmount } = await mount()
    await waitFor(() => (host.textContent ?? '').includes('乙的筆記') && mapState(host) !== 'restarting')

    sources = [sources[1], sources[2], librarySource('a', '甲的筆記', bing)]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await waitFor(() => mapState(host) === 'held')
    const link = () => host.querySelector<HTMLElement>('[data-region-id="dom_yi"] [data-testid="v85-region-on-map"]')
    await waitFor(() => !!link())
    await act(async () => { link()?.click() })
    await waitFor(() => /[乙丙]區/.test(host.querySelector('#ladder')?.textContent ?? ''))
    expect(mapState(host)).toBe('current')
    expect(host.querySelector('#ladder')?.textContent).toContain('乙區')
    expect(host.querySelector('#ladder')?.textContent).not.toContain('丙區')
    expect(location.hash).toBe('#/atlas/dom_yi')
    await unmount()
  }, 30_000)

  async function mountWithSearch() {
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const { SearchShortcut } = await load(() => import('../search/SearchShortcut'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<BrowserRouter><SearchShortcut /><SaiWorkspace /></BrowserRouter>) })
    const waitFor = (pred: () => boolean) => until(pred)
    const rows = () => [...document.querySelectorAll<HTMLButtonElement>('#sai-search-results button')]
    const search = async (text: string, kind = '區域') => {
      await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true })) })
      await waitFor(() => !!document.querySelector('.sai-search input'))
      const input = document.querySelector<HTMLInputElement>('.sai-search input')!
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      await act(async () => { set.call(input, text); input.dispatchEvent(new Event('input', { bubbles: true })) })
      await waitFor(() => rows().some((b) => b.getAttribute('aria-label')?.startsWith(`${kind} · `)))
      return rows()
    }
    const unmount = async () => { await act(async () => { root.unmount() }); host.remove(); history.replaceState(null, '', '/') }
    return { host, waitFor, search, unmount }
  }

  it('⌘ K on a Library screen lists a region made while the map waits, and choosing it opens that region', async () => {
    vi.stubEnv('DEV', false)
    let sources = [librarySource('a', '檢索筆記甲')]
    libraryRoot(() => sources)
    history.replaceState(null, '', '/#/library/shelf/dom_sai')
    const { host, waitFor, search, unmount } = await mountWithSearch()
    await waitFor(() => (host.textContent ?? '').includes('檢索筆記甲') && mapState(host) !== 'restarting')

    sources = [...sources, librarySource('n', '新區域的筆記', { id: 'dom_new', name: '新區域' })]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await waitFor(() => mapState(host) === 'held')
    const rows = await search('新區域')
    const row = rows.find((b) => b.getAttribute('aria-label') === '區域 · 新區域')
    expect(row, rows.map((b) => b.getAttribute('aria-label')).join(' | ')).toBeTruthy()
    expect(host.textContent).toContain('檢索筆記甲')
    await act(async () => { row!.click() })
    await waitFor(() => location.hash === '#/atlas/dom_new' && (host.querySelector('#ladder')?.textContent ?? '').includes('新區域'))
    expect(location.search).toBe('')
    await unmount()
  }, 30_000)

  it('⌘ K drops a region the Library no longer has, and a link to a gone region opens no other region', async () => {
    vi.stubEnv('DEV', false)
    const jia = { id: 'dom_jia', name: '甲區' }, yi = { id: 'dom_yi', name: '乙區' }
    let sources = [librarySource('a', '甲的筆記', jia), librarySource('b', '乙的筆記', yi)]
    libraryRoot(() => sources)
    history.replaceState(null, '', '/#/library/shelf/dom_yi')
    const { host, waitFor, search, unmount } = await mountWithSearch()
    await waitFor(() => (host.textContent ?? '').includes('乙的筆記') && mapState(host) !== 'restarting')

    const old = await search('區')
    expect(old.map((b) => b.getAttribute('aria-label'))).toEqual(expect.arrayContaining(['區域 · 甲區', '區域 · 乙區']))
    sources = [sources[1], librarySource('a', '甲的筆記', yi)]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await waitFor(() => mapState(host) === 'held')
    await act(async () => { old.find((b) => b.getAttribute('aria-label') === '區域 · 甲區')!.click() })
    await waitFor(() => mapState(host) === 'current' && (location.hash === '#/atlas' || /[甲乙]區/.test(host.querySelector('#ladder')?.textContent ?? '')))
    expect(location.hash).toBe('#/atlas')
    expect(host.querySelector('#ladder')?.textContent).not.toContain('乙區')
    expect(host.querySelector('#ladder')?.textContent).not.toContain('甲區')
    const labels = (await search('區')).map((b) => b.getAttribute('aria-label'))
    expect(labels).toContain('區域 · 乙區')
    expect(labels).not.toContain('區域 · 甲區')
    await unmount()
  }, 30_000)

  it.each<[string, 'engine' | 'reload' | null]>([['', 'engine'], [' right after a reload, before the engine runs,', 'reload'], [' on an entry the engine did not write', null]])('one Back after ⌘ K%s returns to that page, the same page adds no entry, and 首頁 opens 今天', async (_name, from) => {
    vi.stubEnv('DEV', false)
    libraryRoot(() => [librarySource('a', '檢索筆記甲')])
    let start = () => {}
    const [answer, held] = [fetch, new Promise<void>((done) => { start = done })]
    if (from === 'reload') vi.stubGlobal('fetch', async (...args: Parameters<typeof fetch>) => { if (String(args[0]).includes('/v1/world/graph')) await held; return answer(...args) })
    history.replaceState(from === 'reload' ? { saiV84: true, eng: 'before', at: 3 } : null, '', '/#/library/shelf/dom_sai')
    const { host, waitFor, search, unmount } = await mountWithSearch()
    if (from !== 'reload') await waitFor(() => (host.textContent ?? '').includes('檢索筆記甲') && mapState(host) === 'current' && !!history.state?.saiV84)
    if (!from) await act(async () => { history.replaceState(null, '') })
    const pick = async (kind: string, name: string) => {
      const row = (await search(name, kind)).find((b) => b.getAttribute('aria-label') === `${kind} · ${name}`)
      await act(async () => { row!.click() })
      start()
    }
    const entries = history.length
    await pick('來源', '檢索筆記甲')
    await waitFor(() => location.hash === '#/library/source/a' && !!history.state?.saiV84)
    await pick('來源', '檢索筆記甲')
    await act(async () => { await new Promise((r) => setTimeout(r, 400)) })
    expect([location.hash, location.search, history.length]).toEqual(['#/library/source/a', '', entries + 1])
    await act(async () => { history.back() })
    await waitFor(() => location.hash === '#/library/shelf/dom_sai' && !!host.querySelector('[data-testid="v85-lib-region-page"]'))
    await pick('頁面', '首頁')
    await waitFor(() => location.hash === '#/today')
    await unmount()
  }, 30_000)

  const crumb = (host: HTMLElement) => host.querySelector('#ladder .current')?.textContent
  const recent = (host: HTMLElement) => [...host.querySelectorAll('#v84recent button')].map((b) => b.textContent)
  const HASH: Record<string, string> = { 今天: '#/today', 檔案庫: '#/library', 對話: '#/conversations', 星圖: '#/atlas' }
  async function visit(host: HTMLElement, button: string, name: string) {
    await until(() => host.querySelector<HTMLButtonElement>(button)?.disabled === false, host)
    await act(async () => { host.querySelector<HTMLElement>(button)?.click() })
    await until(() => crumb(host) === name && location.hash === HASH[name], host)
  }

  it('最近造訪, ← and → survive a map re-read that comes back after the person left the tour and browsed', async () => {
    vi.stubEnv('DEV', false)
    libraryRoot(() => [librarySource('a', '檢索筆記甲')])
    const { host, waitFor, unmount } = await mount()
    await waitFor(() => mapState(host) === 'current')

    let answer = () => {}
    const gate = new Promise<void>((r) => { answer = r })
    const answered = globalThis.fetch
    vi.stubGlobal('fetch', async (input: RequestInfo | URL) => {
      if (String(input).includes('/v1/universe')) await gate
      if (String(input).includes('/v1/providers')) return json({ providers: [] })
      return answered(input)
    })
    await act(async () => { host.querySelector<HTMLElement>('#v84indexOpen')?.click() })
    await act(async () => { host.querySelector<HTMLElement>('[data-v84nav="tour:first"]')?.click() })
    await waitFor(() => !!document.querySelector('.sn-set-modal'))
    await act(async () => { document.querySelector('.sn-set-modal')?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    await waitFor(() => mapState(host) === 'loading')
    await visit(host, '#bLib', '檔案庫')
    await visit(host, '#bChats', '對話')
    await visit(host, '#bMap', '星圖')
    expect(recent(host)).toEqual(['對話', '檔案庫', '今天'])

    const before = host.querySelector('#map')
    await act(async () => { answer() })
    await waitFor(() => mapState(host) === 'current' && host.querySelector('#map') !== before)
    expect(crumb(host)).toBe('星圖')
    expect(recent(host)).toEqual(['對話', '檔案庫', '今天'])
    await visit(host, '#v84back', '對話')
    await visit(host, '#v84back', '檔案庫')
    await visit(host, '#v84forward', '對話')
    await visit(host, '#v84forward', '星圖')
    await waitFor(() => host.querySelector<HTMLButtonElement>('#v84forward')?.disabled === true)
    await unmount()
  }, 30_000)

  it('← from a held Library page to the star map redraws the map and keeps →', async () => {
    vi.stubEnv('DEV', false)
    let sources = [librarySource('a', '檢索筆記甲')]
    libraryRoot(() => sources)
    const kept = keepForwardEntries()
    const { host, waitFor, unmount } = await mount()
    await waitFor(() => mapState(host) === 'current')
    await visit(host, '#bMap', '星圖')
    await visit(host, '#bLib', '檔案庫')
    sources = [...sources, librarySource('b', '檢索筆記乙')]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await waitFor(() => mapState(host) === 'held')

    await visit(host, '#v84back', '星圖')
    await waitFor(() => mapState(host) === 'current' && (host.querySelector('#map')?.textContent ?? '').includes('2 份來源'))
    await visit(host, '#v84forward', '檔案庫')
    await visit(host, '#v84back', '星圖')
    await visit(host, '#v84back', '今天')
    await unmount()
    kept.mockRestore()
  }, 30_000)

  it('a panel opened before the first data load does not stop the first map start', async () => {
    vi.stubEnv('DEV', false)
    let release = () => {}
    libraryRoot(() => [librarySource('a', '檢索筆記甲')], new Promise<void>((r) => { release = r }))
    vi.doMock('../sai-home/onboarding/useFirstRun', async () => {
      const { useState } = await import('react')
      return { useFirstRun: () => { const [open, setOpen] = useState(true); return [open, setOpen, true] } }
    })
    vi.doMock('../sai-home/onboarding/FirstRun', async () => {
      const { useEffect } = await import('react')
      return { FirstRun: ({ onDone }: { onDone: (review: boolean) => void }) => { useEffect(() => onDone(true), [onDone]); return null } }
    })
    try {
      const { host, waitFor, unmount } = await mount()
      await act(async () => { release() })
      await waitFor(() => !!host.querySelector('#ladder'))
      await unmount()
    } finally {
      vi.doUnmock('../sai-home/onboarding/useFirstRun')
      vi.doUnmock('../sai-home/onboarding/FirstRun')
    }
  }, 30_000)

  // shortcut: claim tallies need claims placed by region; until SAI-383 the Library sends no topic ids, so they read as unknown.
  it('stocks the district from confirmed concepts, entailed claims by region id and distinct sources', async () => {
    vi.stubEnv('DEV', false)
    const source = (id: string) => ({
      id, title: id, source_kind: 'FILE', imported_at: '2026-11-01T00:00:00Z', active: true, citation_count: 0,
      primary_region: { id: 'd1', name: '定價' }, also_in: [], source_folder: '',
    })
    const concept = (id: string, title: string, status: string) => ({
      id, kind: 'CONCEPT', status, lifecycle: status, title, created_at: '2026-11-01T00:00:00Z', payload: { id: `concept.${id}` },
    })
    const placed = (knowledge_ref: string, lifecycle: string) => ({
      id: `p.${knowledge_ref}`, knowledge_ref, domain_ref: 'd1', lifecycle, observation_count: 1, explicit: false, formation_reason: '', origin_mix: {}, independence_groups: [],
    })
    let claims = [
      { id: 'evidenced', status: 'confirmed', support_count: 1, quote_only_count: 0, review: 'disputed', region_ids: ['d1'] },
      { id: 'evidenced-2', status: 'confirmed', support_count: 1, quote_only_count: 0, review: 'none', region_ids: ['d1'] },
      { id: 'quote', status: 'confirmed', support_count: 0, quote_only_count: 2, region_ids: ['d1'], support: [{ counted: 'quote_only', quote_check: { label: 'SUPPORTED' }, support_label: 'UNCHECKED' }] },
      { id: 'loose', status: 'confirmed', support_count: 1, quote_only_count: 0, region_ids: [] as string[] },
      { id: 'cand', status: 'candidate', support_count: 4, quote_only_count: 0, region_ids: ['d1'] },
      { id: 'gone', status: 'rejected', support_count: 3, quote_only_count: 0, region_ids: ['d1'] },
    ]
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/claims/') && String(init?.method) === 'POST') {
        claims = [...claims, { id: 'added', status: 'confirmed', support_count: 1, quote_only_count: 0, review: 'none', region_ids: ['d1'] }]
        return json({ claim: claims[claims.length - 1] })
      }
      if (url.includes('/v1/claims?scope=library')) return json({ claims })
      if (url.includes('/v1/library/sources')) return json({ sources: [source('s1'), source('s1'), source('s2'), { ...source('s3'), primary_region: null }] })
      if (url.endsWith('/v1/library') || url.includes('/v1/library?')) return json({
        groups: [{ region_id: 'd1', name: '定價', count: 9, sources: [{ id: 's1' }, { id: 's2' }] }, { region_id: null, name: '未歸屬', count: 1, sources: [{ id: 's3' }] }],
      })
      if (url.includes('/v1/universe')) return json({
        ok: true, candidates: [concept('c-ok', '定價模型', 'CONFIRMED'), concept('c-cand', '候選想法', 'CANDIDATE'), concept('c-same', '檢索', 'CONFIRMED')],
totals: {}, growth_enabled: false,
      })
      if (url.includes('/v1/world/graph')) return json({
        ok: true,
        graph: {
          domains: [{ id: 'd1', label: '定價', lifecycle: 'CANDIDATE', observation_count: 1, explicit_user_named: false, formation_reason: '', origin_mix: {}, independence_groups: [] }],
          placements: [placed('c-ok', 'CONFIRMED'), placed('c-cand', 'CANDIDATE'), placed('c-same', 'CONFIRMED'), placed('c-old', 'CONFIRMED')],
          links: [],
          knowledge_nodes: [
            { id: 'c-ok', kind: 'CONCEPT', lifecycle: 'CONFIRMED', status: 'CONFIRMED', domain_placements: [{ domain_ref: 'd1' }] },
            { id: 'c-cand', kind: 'CONCEPT', lifecycle: 'PROVISIONAL', status: 'CANDIDATE', domain_placements: [{ domain_ref: 'd1' }] },
            { id: 'c-same', kind: 'CONCEPT', lifecycle: 'CONFIRMED', status: 'CONFIRMED', domain_placements: [{ domain_ref: 'd1' }] },
            { id: 'c-old', kind: 'CONCEPT', title: '舊概念', lifecycle: 'CONFIRMED', status: 'CONFIRMED', domain_placements: [{ domain_ref: 'd1' }] },
          ],
        },
      })
      if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
      if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
      return json({})
    }))
    location.hash = '#/atlas'
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter initialEntries={['/map']}><SaiWorkspace /></MemoryRouter>) })
    const waitFor = async (pred: () => boolean | Promise<boolean>) => {
      for (let i = 0; i < 100; i++) {
        if (await pred()) return
        await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
      }
      throw new Error(`timed out: ${(host.textContent ?? '').replace(/\s+/g, ' ').slice(0, 240)}`)
    }
    await waitFor(() => (host.querySelector('#map')?.textContent ?? '').includes('定價'))
    await waitFor(async () => {
      const node = Array.from(host.querySelectorAll('#map .dist')).find((el) => el.querySelector('.dl')?.textContent === '定價')
      await act(async () => { node?.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
      return (host.querySelector('#mapside')?.textContent ?? '').includes('9 份來源')
    })
    const side = host.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('存量 7')
    expect(side).toContain('成熟 50%')
    expect(side).toContain('爭議 1')
    expect(side).toContain('未歸屬 1')
    expect(side).not.toContain('未計入')
    const calls = (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.map((c) => String(c[0]))
    expect(calls.some((url) => url.includes('/v1/claims?scope=library&status=all'))).toBe(true)
    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)
})

describe('one interface: nothing leads to the old home', () => {
  const mount = async () => {
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    const waitFor = async (pred: () => boolean) => {
      for (let i = 0; i < 100 && !pred(); i++) await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
      expect(pred()).toBe(true)
    }
    return { host, waitFor, done: async () => { await act(async () => { root.unmount() }); host.remove() } }
  }
  afterEach(() => history.replaceState(null, '', '/'))

  it('today shows no plan section and no link to the old interface, and the sidebar has none either', async () => {
    vi.stubEnv('DEV', false)
    emptyRoot()
    const { host, waitFor, done } = await mount()
    await waitFor(() => host.querySelector('#doc .v84r-real') !== null)
    const today = host.querySelector('#doc')?.textContent ?? ''
    expect(today).toContain('本週')
    expect(today).not.toContain('舊版')
    expect(host.querySelector('a[href*="legacy"]')).toBeNull()
    expect(host.textContent).not.toContain('舊版介面')
    const calls = (fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.map((c) => String(c[0]))
    expect(calls.some((url) => url.includes('/v1/daily'))).toBe(false)
    await done()
  }, 30_000)

  it('?thread=<id> opens that conversation in the workspace and drops the parameter', async () => {
    vi.stubEnv('DEV', false)
    emptyRoot()
    const base = fetch as unknown as (input: RequestInfo | URL, init?: RequestInit) => Promise<unknown>
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => String(input).includes('/v1/conversations/t1/open')
      ? json({ thread: { id: 't1', title: '舊的對話', messages: [] } })
      : base(input, init)))
    history.replaceState(null, '', '/?thread=t1')
    const { host, waitFor, done } = await mount()
    await waitFor(() => host.querySelector('.v84r-panelwrap .sn-chat') !== null)
    await waitFor(() => host.querySelector('.sn-chat-head h2')?.textContent === '舊的對話')
    expect(host.querySelector('#ladder')?.textContent).toContain('對話')
    expect(location.search).toBe('')
    await done()
  }, 30_000)

  it('the sidebar 對話 opens the conversation page on a blank new conversation and saves nothing', async () => {
    vi.stubEnv('DEV', false)
    emptyRoot()
    const base = fetch as unknown as (input: RequestInfo | URL, init?: RequestInit) => Promise<unknown>
    const open = vi.fn()
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/conversations/t1/open')) { open(); return json({ thread: { id: 't1', title: '舊的對話', messages: [{ id: 'm1', role: 'USER', content: '你好' }] } }) }
      if (url.includes('/v1/conversations?')) return json({ threads: [{ id: 't1', title: '舊的對話', updated_at: '2026-11-15T10:00:00Z' }] })
      return base(input, init)
    }))
    localStorage.setItem('sai.lastThreadId', 't1')
    const { host, waitFor, done } = await mount()
    await waitFor(() => host.querySelector('#bChats') !== null)
    await waitFor(() => open.mock.calls.length > 0)
    const writes = () => (fetch as unknown as { mock: { calls: [unknown, RequestInit | undefined][] } }).mock.calls.filter(([, init]) => init?.method && init.method !== 'GET').length
    const before = writes()
    await act(async () => { host.querySelector<HTMLElement>('#bChats')?.click() })
    await waitFor(() => host.querySelector('.v84r-panelwrap .sn-chat') !== null)
    await waitFor(() => host.querySelector('.sn-chat-head h2')?.textContent !== '舊的對話')
    expect(host.querySelector('.sn-chat-list')?.textContent).toContain('舊的對話')
    expect(host.querySelector('.sn-chat-stream')?.textContent).not.toContain('你好')
    expect(host.querySelector('#composer')?.hasAttribute('hidden')).toBe(true)
    expect(host.querySelector('#ladder')?.textContent).toBe('對話')
    await act(async () => { host.querySelector<HTMLElement>('#bToday')?.click() })
    await waitFor(() => host.querySelector('.v84r-panelwrap .sn-chat') === null)
    await act(async () => { host.querySelector<HTMLElement>('#bChats')?.click() })
    await waitFor(() => host.querySelector('.v84r-panelwrap .sn-chat') !== null)
    expect(writes()).toBe(before)
    localStorage.removeItem('sai.lastThreadId')
    await done()
  }, 30_000)
})

describe('the orb after the navigation change', () => {
  it('does not count candidate knowledge on Today or the orb', async () => {
    emptyRoot()
    const base = globalThis.fetch as unknown as (input: RequestInfo | URL) => Promise<unknown>
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => String(input).includes('/v1/universe')
      ? json({ ok: true, totals: {}, growth_enabled: false, candidates: [{ id: 'mock-pending-1', kind: 'CONCEPT', status: 'CANDIDATE', governable: true, title: 'MOCK 待確認', display_title: 'MOCK 待確認', payload: { canonical_name: 'MOCK 待確認' }, metadata: {} }] })
      : base(input)))
    vi.stubEnv('DEV', false)
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    for (let i = 0; i < 40 && !host.querySelector('#v84r-today'); i++) await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
    expect(host.querySelector('#v84r-today')?.textContent ?? '').not.toContain('待確認的知識')
    expect(host.querySelector('#pstat')?.textContent ?? '').not.toContain('等你確認')
    expect(host.querySelector('#v84r-today')?.textContent ?? '').not.toContain('MOCK 待確認')
    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)
})

describe('the orb hears background jobs end (SAI-474)', () => {
  class FakeSource {
    static last: FakeSource | null = null
    listeners = new Map<string, (e: MessageEvent) => void>()
    closed = false
    url: string
    constructor(url: string) { this.url = url; FakeSource.last = this }
    addEventListener(type: string, fn: (e: MessageEvent) => void) { this.listeners.set(type, fn) }
    close() { this.closed = true }
    push(id: string, job: string, result: string, open: Record<string, string>) {
      const event = { event_id: id, event_type: 'job.finished', safe_metadata: { job, result, open, workspace_id: 'w' } }
      this.listeners.get('job')?.({ data: JSON.stringify(event) } as MessageEvent)
    }
  }
  it('an ending names itself, clears after a second on its screen, and an ending on that screen never shows', async () => {
    vi.stubEnv('DEV', false)
    libraryRoot(() => [])
    vi.stubGlobal('EventSource', FakeSource)
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    await until(() => FakeSource.last !== null && host.querySelector('#pstat') !== null, host)
    const source = FakeSource.last!
    expect(source.url).toContain('/v1/events?stream=jobs')
    const pstat = () => host.querySelector('#pstat')?.textContent ?? ''

    await act(async () => { source.push('e1', 'import', 'done', { view: 'lib' }) })
    expect(pstat()).toBe('匯入的檔案處理好了')
    await act(async () => { source.push('e1', 'import', 'done', { view: 'lib' }) })
    await act(async () => { source.push('e0', 'nonsense', 'done', { view: 'lib' }) })
    expect(pstat()).toBe('匯入的檔案處理好了')

    await act(async () => { host.querySelector<HTMLElement>('#bLib')!.click() })
    await until(() => !pstat().includes('匯入'), host)
    expect(JSON.parse(localStorage.getItem('sai-orb-seen') ?? '{}').jobs).toEqual(['e1'])

    await act(async () => { source.push('e2', 'import', 'failed', { view: 'lib' }) })
    expect(pstat(), 'it ended on the screen that shows it').not.toContain('匯入')
    await act(async () => { source.push('e3', 'research', 'done', { view: 'chats', id: 't-deleted' }) })
    expect(pstat(), 'its conversation is no longer listed').not.toContain('研究')
    await act(async () => { root.unmount() })
    expect(source.closed).toBe(true)
    host.remove()
  }, 30_000)
})

describe('the loading screen before the data arrives', () => {
  it.each(['light', 'dark'])('is drawn in the saved %s theme, not the default', async (theme) => {
    localStorage.setItem('sai-theme', theme)
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => undefined)))
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })

    const loading = host.querySelector<HTMLElement>('.v84r-loading')
    expect(loading, 'still loading').not.toBeNull()
    expect(loading!.dataset.theme).toBe(theme)

    await act(async () => { root.unmount() })
    host.remove()
  })
})

describe('concepts live on the star map', () => {
  const domain = (id: string, label: string) => ({ id, label, lifecycle: 'CANDIDATE', observation_count: 1, explicit_user_named: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
  const placed = (knowledge_ref: string, domain_ref: string) => ({ id: `p.${knowledge_ref}.${domain_ref}`, knowledge_ref, domain_ref, lifecycle: 'CANDIDATE', observation_count: 1, explicit: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
  function conceptRoot() {
    emptyRoot()
    const base = fetch as unknown as (input: RequestInfo | URL, init?: RequestInit) => Promise<unknown>
    const placements = [placed('c1', 'd1')]
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/world/placements') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body)) as { knowledge_ref: string; domain_ref: string }
        placements.push(placed(body.knowledge_ref, body.domain_ref))
        return json({ ok: true, placement: placements[placements.length - 1] })
      }
      if (url.includes('/v1/universe')) return json({ ok: true, totals: {}, growth_enabled: false, candidates: [{ id: 'c1', kind: 'CONCEPT', status: 'CANDIDATE', title: '定價模型', created_at: '2026-11-01T00:00:00Z', payload: { id: 'concept.pricing' } }] })
      if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [domain('d1', '定價'), domain('d2', '招募')], placements: [...placements], links: [] } })
      return base(input, init)
    }))
  }
  const mountAt = async (url: string) => {
    history.replaceState(null, '', url)
    const { SaiWorkspace } = await load(() => import('./SaiWorkspace'))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    const waitFor = async (pred: () => boolean) => {
      for (let i = 0; i < 120 && !pred(); i++) await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
      expect(pred()).toBe(true)
    }
    return { host, waitFor, done: async () => { await act(async () => { root.unmount() }); host.remove() } }
  }
  afterEach(() => history.replaceState(null, '', '/'))

  it('a search hit opens the concept page by its payload id, and adding a 區域 there re-reads the map and stays on the concept', async () => {
    vi.stubEnv('DEV', false)
    conceptRoot()
    const { host, waitFor, done } = await mountAt(`/?go=${encodeURIComponent('concept:concept.pricing')}`)
    const regions = () => host.querySelector('[data-testid="v84-concept-regions"]')?.textContent ?? ''
    await waitFor(() => regions().includes('定價'))
    expect(host.querySelector('#tdoc h1')?.textContent).toBe('定價模型')
    expect(regions()).not.toContain('招募')
    await act(async () => { host.querySelector<HTMLButtonElement>('button[aria-label="加入其他區域"]')!.click() })
    const row = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent?.includes('招募'))!
    await act(async () => { row.click() })
    await waitFor(() => regions().includes('招募'))
    expect(host.querySelector('#tdoc h1')?.textContent).toBe('定價模型')
    expect(host.querySelector('[data-testid="v84-concept-done"]')?.textContent).toBe('已加入「招募」。')
    const posts = (fetch as unknown as { mock: { calls: [unknown, RequestInit | undefined][] } }).mock.calls.filter(([u, i]) => String(u).includes('/v1/world/placements') && i?.method === 'POST')
    expect(posts.map(([, i]) => JSON.parse(String(i?.body)))).toEqual([{ knowledge_ref: 'c1', domain_ref: 'd2' }])

    const crumb = [...host.querySelectorAll<HTMLButtonElement>('#ladder button')].find((b) => b.textContent?.includes('定價') && !b.textContent.includes('模型'))!
    await act(async () => { crumb.click() })
    await waitFor(() => !(host.querySelector('#ladder')?.textContent ?? '').includes('定價模型') && host.querySelector('button[data-t="rc_c1"]') !== null)
    await act(async () => { host.querySelector<HTMLElement>('button[data-t="rc_c1"]')!.click() })
    await waitFor(() => (host.querySelector('[data-testid="v84-concept-regions"]')?.textContent ?? '').includes('招募'))
    expect(host.querySelector('[data-testid="v84-concept-done"]')).toBeNull()
    await done()
  }, 30_000)

  function crowdedRoot(others: 'd2' | 'loose') {
    emptyRoot()
    const base = fetch as unknown as (input: RequestInfo | URL, init?: RequestInit) => Promise<unknown>
    const extra = Array.from({ length: 7 }, (_, i) => ({ id: `x${i}`, kind: 'CONCEPT', status: 'CANDIDATE', title: `其他${i}`, created_at: '2026-11-01T00:00:00Z', payload: {} }))
    let concepts = [...extra, { id: 'c1', kind: 'CONCEPT', status: 'CANDIDATE', title: '定價模型', created_at: '2026-11-01T00:00:00Z', payload: { id: 'concept.pricing' } }]
    let placements = [placed('c1', 'd1'), ...(others === 'd2' ? extra.map((c) => placed(c.id, 'd2')) : [])]
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/knowledge/merge')) {
        const body = JSON.parse(String(init?.body)) as { keep: string; drop: string[] }
        concepts = concepts.filter((c) => !body.drop.includes(c.id))
        placements = placements.filter((p) => !body.drop.includes(p.knowledge_ref))
        return json({ keep: body.keep, drop: body.drop, citation_count: 0 })
      }
      if (url.includes('/v1/world/placements/') && init?.method === 'PATCH') {
        const id = decodeURIComponent(url.split('/v1/world/placements/')[1].split('?')[0])
        const gone = placements.find((p) => p.id === id)
        placements = placements.filter((p) => p.id !== id)
        return json({ ok: true, placement: gone })
      }
      if (url.includes('/v1/universe')) return json({ ok: true, totals: {}, growth_enabled: false, candidates: concepts })
      if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [domain('d1', '定價'), domain('d2', '招募')], placements: [...placements], links: [] } })
      return base(input, init)
    }))
  }

  it('a merge into a concept the map does not draw opens the kept concept and says it merged', async () => {
    vi.stubEnv('DEV', false)
    crowdedRoot('d2')
    const { host, waitFor, done } = await mountAt(`/?go=${encodeURIComponent('concept:c1')}`)
    await waitFor(() => (host.querySelector('[data-testid="v84-concept-regions"]')?.textContent ?? '').includes('定價'))
    await act(async () => { host.querySelector<HTMLButtonElement>('button[aria-label="合併到…"]')!.click() })
    const row = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent?.includes('其他6'))!
    await act(async () => { row.click() })
    await act(async () => { document.querySelector<HTMLButtonElement>('[data-testid="v84-concept-merge-confirm"]')!.click() })
    await waitFor(() => host.querySelector('[data-testid="v84-concept-done"]')?.textContent === '已併入「其他6」。')
    expect(host.querySelector('#tdoc h1')?.textContent).toBe('其他6')
    await done()
  }, 30_000)

  it('removing the last 區域 of a concept 未歸屬 does not draw opens it and says it is unplaced', async () => {
    vi.stubEnv('DEV', false)
    crowdedRoot('loose')
    const { host, waitFor, done } = await mountAt(`/?go=${encodeURIComponent('concept:c1')}`)
    await waitFor(() => (host.querySelector('[data-testid="v84-concept-regions"]')?.textContent ?? '').includes('定價'))
    await act(async () => { host.querySelector<HTMLButtonElement>('button[aria-label="從「定價」移出"]')!.click() })
    await waitFor(() => host.querySelector('[data-testid="v84-concept-done"]')?.textContent === '已從「定價」移出。這個概念現在是未歸屬。')
    expect(host.querySelector('#tdoc h1')?.textContent).toBe('定價模型')
    expect(host.querySelector('[data-testid="v84-concept-unplaced"]')).not.toBeNull()
    await done()
  }, 30_000)

  it('a 區域 with more concepts than the map draws lists every one in its panel, and each opens', async () => {
    vi.stubEnv('DEV', false)
    emptyRoot()
    const base = fetch as unknown as (input: RequestInfo | URL, init?: RequestInit) => Promise<unknown>
    const many = Array.from({ length: 20 }, (_, i) => ({ id: `m${i}`, kind: 'CONCEPT', status: 'CANDIDATE', title: `概念${String(i).padStart(2, '0')}`, created_at: '2026-11-01T00:00:00Z', payload: {} }))
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/universe')) return json({ ok: true, totals: {}, growth_enabled: false, candidates: many })
      if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [domain('d2', '招募')], placements: many.map((c) => placed(c.id, 'd2')), links: [] } })
      return base(input, init)
    }))
    const media = window.matchMedia.bind(window)
    vi.stubGlobal('matchMedia', (q: string) => (q.includes('reduced-motion') ? { ...media(q), matches: true } : media(q)))
    const { host, waitFor, done } = await mountAt('/#/atlas/d2')
    const rows = () => [...host.querySelectorAll<HTMLElement>('#mapside button[data-t^="rc_m"]')]
    await waitFor(() => rows().length > 0)
    expect(rows().length).toBe(6)
    const all = host.querySelector<HTMLElement>('#mapside [data-kmore="c:d2"]')
    expect(all?.textContent).toBe('全部 20 個概念')
    await act(async () => { all!.click() })
    for (let i = 0; i < 20 && rows().length < many.length; i++) await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
    expect(rows().length).toBe(many.length)
    for (const { title } of many) {
      await act(async () => { rows().find((r) => r.textContent?.startsWith(title))!.click() })
      await waitFor(() => host.querySelector('#tdoc h1')?.textContent === title && location.hash.startsWith('#/atlas/d2/rc_'))
      await act(async () => { [...host.querySelectorAll<HTMLButtonElement>('#ladder button')].find((b) => b.textContent?.includes('招募'))!.click() })
      await waitFor(() => location.hash === '#/atlas/d2' && rows().length === many.length)
    }
    await done()
  }, 90_000)

  it('a 區域 with six or fewer concepts lists them all and has no 全部 button', async () => {
    vi.stubEnv('DEV', false)
    emptyRoot()
    const base = fetch as unknown as (input: RequestInfo | URL, init?: RequestInit) => Promise<unknown>
    const few = Array.from({ length: 6 }, (_, i) => ({ id: `f${i}`, kind: 'CONCEPT', status: 'CANDIDATE', title: `少${i}`, created_at: '2026-11-01T00:00:00Z', payload: {} }))
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/universe')) return json({ ok: true, totals: {}, growth_enabled: false, candidates: few })
      if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [domain('d2', '招募')], placements: few.map((c) => placed(c.id, 'd2')), links: [] } })
      return base(input, init)
    }))
    const { host, waitFor, done } = await mountAt('/#/atlas/d2')
    await waitFor(() => host.querySelectorAll('#mapside button[data-t^="rc_f"]').length === few.length)
    expect(host.querySelector('#mapside [data-kmore^="c:"]')).toBeNull()
    await done()
  }, 30_000)

  it('search opens the drawn copy of a concept whose home 區域 does not draw it', async () => {
    vi.stubEnv('DEV', false)
    emptyRoot()
    const base = fetch as unknown as (input: RequestInfo | URL, init?: RequestInit) => Promise<unknown>
    const crowd = Array.from({ length: 6 }, (_, i) => ({ id: `x${i}`, kind: 'CONCEPT', status: 'CANDIDATE', title: `其他${i}`, created_at: '2026-11-01T00:00:00Z', payload: {} }))
    const target = { id: 't1', kind: 'CONCEPT', status: 'CANDIDATE', title: '兩區概念', created_at: '2026-11-01T00:00:00Z', payload: {} }
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/universe')) return json({ ok: true, totals: {}, growth_enabled: false, candidates: [...crowd, target] })
      if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [domain('d1', '定價'), domain('d2', '招募')], placements: [...crowd.map((c) => placed(c.id, 'd1')), placed('t1', 'd1'), placed('t1', 'd2')], links: [] } })
      return base(input, init)
    }))
    const { host, waitFor, done } = await mountAt(`/?go=${encodeURIComponent('concept:t1')}`)
    await waitFor(() => host.querySelector('#tdoc h1')?.textContent === '兩區概念')
    expect(host.querySelector('#ladder')?.textContent).toContain('招募')
    await done()
  }, 30_000)

  it('?view=knowledge, the retired knowledge map, opens the star map and no panel', async () => {
    vi.stubEnv('DEV', false)
    conceptRoot()
    const { host, waitFor, done } = await mountAt('/?view=knowledge')
    await waitFor(() => (host.querySelector('#ladder')?.textContent ?? '').includes('星圖'))
    expect(location.search).toBe('')
    await done()
  }, 30_000)
})

describe('a test body that outlives its test', () => {
  let release = (): void => undefined
  let late: Promise<unknown>[] = []
  it('parks in an await that is not act() or load()', () => {
    const parked = new Promise<void>((r) => { release = r })
    late = [
      (async () => { await parked; return load(() => import('./SaiWorkspace')) })(),
      (async () => { await parked; return act(async () => undefined) })(),
    ]
    for (const p of late) p.catch(() => undefined)
  })

  it('wakes in the next test, where its load() and act() throw', async () => {
    release()
    await expect(late[0]).rejects.toThrow('load() after the test ended')
    await expect(late[1]).rejects.toThrow('act() after the test ended')
  })
})
