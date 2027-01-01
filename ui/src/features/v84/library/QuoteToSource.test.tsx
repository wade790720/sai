/**
 * @vitest-environment happy-dom
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ClaimEvidenceView, TopicClaim } from '../../../lib/runtimeApi'
import { PartsWorker } from '../../../test/partsWorker'
import { leavePage, returnFrom } from './kept'
import type { LibraryContext } from './LibraryScreens'
import { crumbs, routeId } from './model'
import { SourceScreen } from './SourceScreen'
import { TopicClaims } from './TopicReview'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown, status = 200) => ({ ok: status < 400, status, headers: new Headers(), json: async () => body })
const ref = (over: Partial<ClaimEvidenceView['ref']> = {}): ClaimEvidenceView['ref'] => ({
  source_id: 'web:x/y', segment_id: 'segment.0002', quote: '成本降低', independence_key: 'a', source_rev: 'abc', origin: 'essence', ...over,
})
const ev = (over: Partial<ClaimEvidenceView> = {}): ClaimEvidenceView => ({
  id: 'e1', side: 'support', ref: ref(), quote_check: { label: 'SUPPORTED' }, support_label: 'UNCHECKED', model: null, current: true,
  counted: 'quote_only', at: '2026-11-08T00:00:00Z', source_check: { state: 'current', reason: null }, ...over,
})
const claim = (over: Partial<TopicClaim> = {}): TopicClaim => ({
  id: 'clm_1', version: 1, text: '成本降低 30%', status: 'candidate', review: 'none', conditions: [], support: [ev()], counter: [],
  support_count: 0, quote_only_count: 1, mismatch_count: 0, counter_count: 0, at: '2026-11-08T00:00:00Z', ...over,
})
const PASSAGE = { ok: true, segments: [
  { id: 'segment.0001', text: '前一段', page: 1 }, { id: 'segment.0002', text: '成本降低的那一段', page: 2 }, { id: 'segment.0003', text: '後一段', page: 2 },
] }

let calls: string[] = []
function stub(over: { claims?: TopicClaim[]; passage?: ReturnType<typeof json>; markdown?: boolean; essence?: { summary: string } } = {}) {
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    calls.push(url)
    if (url.includes('/v1/claims?')) return json({ claims: over.claims ?? [claim()], integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    if (url.includes('/passage?')) return over.passage ?? json(PASSAGE)
    if (url.endsWith('/text')) return json({ ok: true, format: 'text', text: '', left_out: 0, cut: false })
    if (url.includes('/v1/essence')) return json({ essence: over.essence ?? null })
    if (url.endsWith('/v1/library/sources/web%3Ax%2Fy')) {
      return json({ source: { id: 'web:x/y', title: '年報.html', original_title: '年報.html', source_kind: 'FILE', summary: '', original: { uri: null, location: 'LOCAL_FILE', file: true, markdown: Boolean(over.markdown) }, concepts: [], candidates: [], citation_count: 0, cited_by: [], primary_region: null, also_in: [], source_folder: '', active: true, imported_at: '2026-11-05T00:00:00Z', unread_chars: 0, revisions: [], refs: [] } })
    }
    return json({ ok: false, error: 'not_found' }, 404)
  }))
}

let root: Root | null = null
let host: HTMLElement | null = null
const leave = () => { act(() => root?.unmount()); host?.remove(); root = null }
afterEach(() => { leave(); vi.unstubAllGlobals(); vi.unstubAllEnvs(); vi.restoreAllMocks(); history.replaceState(null, '') })

async function draw(node: React.ReactNode) {
  host = document.createElement('div')
  host.className = 'grid'
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(node) })
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  return host
}
const press = async (el: Element | null | undefined) => {
  expect(el).toBeTruthy()
  await act(async () => { (el as HTMLElement).click(); await new Promise((r) => setTimeout(r, 0)) })
}
const review = (regionId = 'dom_1') => draw(<TopicClaims regionId={regionId} title={(id) => (id === 'web:x/y' ? '年報.html' : id)} />)
/** What the engine does when the pressed quote opens its page, and when Back returns from it. */
const opened = () => leavePage('src:web%3Ax%2Fy?segment.0002', '#quote')
const back = () => { leave(); returnFrom('#quote'); return review() }
const evidenceButton = (el: HTMLElement) => el.querySelector('[data-testid="v85-claim"] [data-action="evidence"]')
const link = (el: Element) => el.querySelector<HTMLElement>('[data-testid="v85-claim"] [data-testid="v85-claim-evidence"] button')
const ctx = { lib: { tree: null, sources: null, notePage: () => undefined, refresh: () => undefined }, atlas: new Set(), onAsk: () => undefined, onOpenAnswer: () => undefined } as unknown as LibraryContext
const source = (key: string) => draw(<SourceScreen sourceKey={key} ctx={ctx} />)

describe('an evidence title', () => {
  it('opens its source at the quoted passage, from a claim card and from a contradiction card', async () => {
    const counter = ev({ id: 'e2', side: 'counter', counted: 'counter', support_label: 'CONTRADICTED', ref: ref({ source_id: 'b', segment_id: 'segment.0007' }) })
    stub({ claims: [claim({ counter: [counter], counter_count: 1, question: { said: 'e1', against: 'e2', at: '2026-11-08T00:00:00Z' } })] })
    const el = await review()
    expect([...el.querySelectorAll<HTMLElement>('[data-testid="v85-contradiction-side"] button')].map((b) => b.dataset.go))
      .toEqual(['src:web%3Ax%2Fy?segment.0002', 'src:b?segment.0007'])
    await press(evidenceButton(el))
    expect(link(el)?.textContent).toBe('年報.html')
    expect(link(el)?.dataset.go).toBe('src:web%3Ax%2Fy?segment.0002')
  })

  it('opens the source page alone when the evidence names no segment', async () => {
    stub({ claims: [claim({ support: [ev({ ref: ref({ segment_id: null }) })] })] })
    const el = await review()
    await press(evidenceButton(el))
    expect(link(el)?.dataset.go).toBe('src:web%3Ax%2Fy')
  })

  it('is plain text when the source is missing, and the freshness text stays', async () => {
    stub({ claims: [claim({ support: [ev({ source_check: { state: 'needs_review', reason: 'source_missing' } })] })] })
    const el = await review()
    await press(evidenceButton(el))
    expect(link(el)).toBeNull()
    expect(el.querySelector('[data-testid="v85-claim-evidence"] b')?.textContent).toContain('年報.html')
    expect(el.querySelector('[data-testid="v85-claim-freshness"]')?.textContent).toBe('待複核 · 來源不在了')
  })

  it('is plain text for research evidence, whose source is not in the library', async () => {
    stub({ claims: [claim({ support: [ev({ source_check: { state: 'unknown', reason: null }, ref: ref({ source_id: 'https://site.test/a', origin: 'research', segment_id: null }) })] })] })
    const el = await review()
    await press(evidenceButton(el))
    expect(link(el)).toBeNull()
    expect(el.querySelector('[data-testid="v85-claim-evidence"] b')?.textContent).toContain('https://site.test/a')
  })

  it('never shows the internal code of research evidence that has no web address', async () => {
    stub({ claims: [claim({ support: [ev({ source_check: { state: 'unknown', reason: null }, ref: ref({ source_id: 'rr_0123456789ab', origin: 'research', segment_id: null }) })] })] })
    const el = await review()
    await press(evidenceButton(el))
    expect(el.querySelector('[data-testid="v85-claim-evidence"] b')?.textContent).toMatch(/^來源 · /)
    expect(el.textContent).not.toContain('rr_0123')
  })

  it('opens the version the evidence recorded when a newer one exists', async () => {
    stub({ claims: [claim({ support: [ev({ ref: ref({ source_id: 'v1' }), source_check: { state: 'needs_review', reason: 'not_latest' } })] })] })
    const el = await review()
    await press(evidenceButton(el))
    expect(link(el)?.dataset.go).toBe('src:v1?segment.0002')
  })

  it('is named 來源 when the library has no title for it, never by its internal id', async () => {
    stub({ claims: [claim({ support: [ev({ ref: ref({ source_id: 'source.ingest.old' }), source_check: { state: 'needs_review', reason: 'not_latest' } })] })] })
    const el = await review()
    await press(evidenceButton(el))
    expect(link(el)?.textContent).toBe('來源')
    expect(link(el)?.dataset.go).toBe('src:source.ingest.old?segment.0002')
  })

  it('is plain text when the evidence has no recorded version and the library does not list its source', async () => {
    const unknown = { state: 'unknown', reason: null } as const
    stub({ claims: [claim({ support: [ev({ ref: ref({ source_id: 'gone', source_rev: null }), source_check: unknown }), ev({ id: 'e2', ref: ref({ source_rev: null }), source_check: unknown })] })] })
    const el = await review()
    await press(evidenceButton(el))
    expect([...el.querySelectorAll('[data-testid="v85-claim-evidence"]')].map((row) => row.querySelector('button')?.dataset.go ?? null)).toEqual([null, 'src:web%3Ax%2Fy?segment.0002'])
  })

  it('takes the place and the focus on every return, and only then', async () => {
    stub()
    let el = await review()
    await press(evidenceButton(el))
    link(el)!.getBoundingClientRect = () => ({ top: 300 }) as DOMRect
    await press(link(el))
    opened()
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: 900 } as DOMRect)
    for (const visit of ['back', 'forward, then back']) {
      el = await back()
      expect(el.scrollTop, visit).toBe(600)
      expect(document.activeElement, visit).toBe(link(el))
    }
    el.scrollTop = 0
    await press(evidenceButton(el))
    await press(evidenceButton(el))
    expect(link(el)).toBeTruthy()
    expect(el.scrollTop).toBe(0)
    await press(evidenceButton(el))
    el = await back()
    await press(evidenceButton(el))
    expect(link(el)).toBeTruthy()
    expect(el.scrollTop).toBe(0)
  })

  it('pressed but overtaken by Back does not count for a later link to the same passage', async () => {
    stub()
    let el = await review()
    await press(evidenceButton(el))
    await press(link(el))
    returnFrom('#overtaken')
    opened()
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: 900 } as DOMRect)
    el = await back()
    expect(el.scrollTop).toBe(0)
    expect(document.activeElement).not.toBe(link(el))
  })

  it('is the only thing in an evidence row with a link colour, so plain titles do not look like links', () => {
    const css = readFileSync(join(__dirname, 'library.css'), 'utf8')
    const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(([, sel]) => /\.lwhy blockquote/.test(sel))
    expect(rules.length).toBeGreaterThan(0)
    expect(rules.filter(([, , body]) => /--(blue|accent)/.test(body)).map(([, sel]) => sel.trim())).toEqual([])
  })

  it('of the second claim takes the place when a quote was opened from each of two claims', async () => {
    stub({ claims: [claim(), claim({ id: 'clm_2', support: [ev({ id: 'e2' })] })] })
    const open = async (el: HTMLElement, i: number, top: number) => {
      const card = el.querySelectorAll('[data-testid="v85-claim"]')[i]
      await press(card.querySelector('[data-action="evidence"]'))
      const button = card.querySelector<HTMLElement>('[data-testid="v85-claim-evidence"] button')!
      button.getBoundingClientRect = () => ({ top }) as DOMRect
      await press(button)
      opened()
    }
    await open(await review(), 0, 300)
    await open(await back(), 1, 500)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: 900 } as DOMRect)
    const el = await back()
    const links = [...el.querySelectorAll('[data-testid="v85-claim-evidence"] button')]
    expect(links).toHaveLength(2)
    expect(document.activeElement).toBe(links[1])
    expect(el.scrollTop).toBe(400)
  })

  it('has its claim still open, in the same place and focused, after going back; another region starts closed', async () => {
    stub()
    let el = await review()
    await press(evidenceButton(el))
    link(el)!.getBoundingClientRect = () => ({ top: 300 }) as DOMRect
    await press(link(el))
    opened()
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: 900 } as DOMRect)
    el = await back()
    expect(evidenceButton(el)?.getAttribute('aria-expanded')).toBe('true')
    expect(el.scrollTop).toBe(600)
    expect(document.activeElement).toBe(link(el))
    leave()
    el = await review('dom_2')
    expect(evidenceButton(el)?.getAttribute('aria-expanded')).toBe('false')
  })
})

describe('the source page', () => {
  it.each([false, true])('scrolls to the quoted passage, marks it and focuses it (markdown: %s)', async (markdown) => {
    stub({ markdown })
    vi.stubGlobal('Worker', PartsWorker)
    const scroll = vi.fn()
    HTMLElement.prototype.scrollIntoView = scroll
    const el = await source('web%3Ax%2Fy?segment.0002')
    expect(calls.some((u) => u.endsWith('/v1/library/sources/web%3Ax%2Fy/passage?segment_id=segment.0002'))).toBe(true)
    const marked = el.querySelector('[data-testid="v85-passage-quoted"]')
    expect(marked?.textContent?.trim()).toBe('成本降低的那一段')
    expect(el.querySelector('[data-testid="v85-passage"]')?.textContent).toMatch(/前一段.*成本降低的那一段.*後一段/s)
    expect(el.querySelector('[data-testid="v85-passage"]')?.textContent).toContain('第 2 頁')
    expect(scroll.mock.contexts).toEqual([marked])
    expect(document.activeElement).toBe(marked)
  })

  it('scrolls when the passage and what stands above it are drawn, and not before', async () => {
    stub({ markdown: true })
    const workers: PartsWorker[] = []
    let held = true
    vi.stubGlobal('Worker', class extends PartsWorker {
      constructor() { super(); workers.push(this) }
      postMessage(message: string | null) { if (held) this.asked = message; else super.postMessage(message) }
      asked: string | null = null
      answer() { super.postMessage(this.asked) }
    })
    const scroll = vi.fn()
    HTMLElement.prototype.scrollIntoView = scroll
    const el = await source('web%3Ax%2Fy?segment.0002')
    held = false
    const answer = (i: number) => act(async () => { (workers[i] as PartsWorker & { answer(): void }).answer(); await new Promise((r) => setTimeout(r, 0)) })
    await answer(1)
    expect(el.querySelector('[data-testid="v85-passage-quoted"]')?.textContent?.trim()).toBe('成本降低的那一段')
    expect(scroll).not.toHaveBeenCalled()
    await answer(0)
    expect(scroll).toHaveBeenCalledTimes(1)
    await answer(2)
    expect(scroll).toHaveBeenCalledTimes(1)
  })

  it('scrolls once more when long text above gets its real height and moves the passage', async () => {
    stub()
    let top = 0
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(() => new DOMRect(0, top, 0, 0))
    const scroll = vi.fn(() => {
      top = 0
      if (scroll.mock.calls.length === 1) requestAnimationFrame(() => { top = -1600 })
    })
    HTMLElement.prototype.scrollIntoView = scroll
    await source('web%3Ax%2Fy?segment.0002')
    await vi.waitFor(() => expect(scroll).toHaveBeenCalledTimes(2))
    expect(top).toBe(0)
  })

  it.each([[2000, 'start'], [200, 'center']])('a passage %i px tall in a 900 px page stops at its %s', async (tall, block) => {
    stub()
    const scroll = vi.fn()
    HTMLElement.prototype.scrollIntoView = scroll
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(tall)
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(900)
    await source('web%3Ax%2Fy?segment.0002')
    expect(scroll).toHaveBeenCalledWith({ block })
  })

  it('shows the passage above the summary, so a late summary cannot push it away', async () => {
    stub({ essence: { summary: '這是摘要。' } })
    const el = await source('web%3Ax%2Fy?segment.0002')
    expect([...el.querySelectorAll('[data-n="lpass"], [data-n="lsum"]')].map((s) => s.getAttribute('data-n'))).toEqual(['lpass', 'lsum'])
  })

  it('opened without a segment reads no passage and does not scroll', async () => {
    stub()
    const scroll = vi.fn()
    HTMLElement.prototype.scrollIntoView = scroll
    const el = await source('web%3Ax%2Fy')
    expect(el.querySelector('h1')?.textContent).toContain('年報.html')
    expect(el.querySelector('[data-testid="v85-passage"], [role="alert"]')).toBeNull()
    expect(calls.some((u) => u.includes('/passage'))).toBe(false)
    expect(scroll).not.toHaveBeenCalled()
  })

  it('says so when the passage cannot be read, and still shows the source', async () => {
    stub({ passage: json({ ok: false, error: 'segment_not_found' }, 404) })
    const el = await source('web%3Ax%2Fy?segment.9999')
    expect(el.querySelector('[data-testid="v85-passage"] [role="alert"]')?.textContent).toBe('讀不到引文所在的段落。')
    expect(el.querySelector('h1')?.textContent).toContain('年報.html')
  })

  it('is the same source for the breadcrumb and the question box with or without a segment', () => {
    expect(routeId('web%3Ax%2Fy?segment.0002')).toBe('web:x/y')
    const found = crumbs({ view: 'src', shelf: null, source: 'web%3Ax%2Fy?segment.0002', domain: null },
      { tree: null, sources: null, source: (id) => (id === 'web:x/y' ? { title: '年報.html', primary_region: null } : undefined) }, ((k: string) => k) as never)
    expect(found[0].label).toBe('年報.html')
  })
})

describe('going back to the review in the whole app', () => {
  const REGION = { id: 'dom_1', name: '倉庫' }
  const SOURCES = [['web:x/y', '年報.html'], ['web:x/z', '手冊.md']].map(([id, title]) => ({
    id, title, source_kind: 'FILE', imported_at: '2026-11-05T00:00:00Z', active: true, citation_count: 0, primary_region: REGION, also_in: [], source_folder: '',
  }))
  const QUOTED = 'src:web%3Ax%2Fy?segment.0002'
  const FAR = 600

  let listed = SOURCES
  function stubApp() {
    stub()
    listed = SOURCES
    const base = fetch as unknown as (input: RequestInfo | URL) => Promise<unknown>
    vi.stubEnv('DEV', false)
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (listed !== SOURCES && url.includes('sources/web')) return json({ ok: false, error: 'not_found' }, 404)
      if (/claims|passage|essence|sources\/web/.test(url)) return base(url)
      if (url.includes('/v1/library/sources')) return json({ sources: listed })
      if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
      if (url.endsWith('/v1/library')) return json({ groups: [{ region_id: REGION.id, name: REGION.name, count: listed.length, sources: listed }] })
      if (url.includes('/v1/universe')) return json({ ok: true, candidates: [], totals: {}, growth_enabled: false, universe: {} })
      if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [], placements: [], links: [] } })
      if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
      if (url.includes('/v1/conversations')) return json({ threads: [] })
      if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
      return json({})
    }))
  }
  async function load() {
    const { SaiWorkspace } = await import('../SaiWorkspace')
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root?.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
  }
  const step = (ms = 50) => act(async () => { await new Promise((r) => setTimeout(r, ms)) })
  async function until(what: string, ok: () => boolean) {
    for (let i = 0; i < 100 && !ok(); i++) await step()
    expect(ok(), what).toBe(true)
    await step(400)
  }
  const grid = () => host!.querySelector<HTMLElement>('#docView .grid')!
  const quote = () => link(host!)
  const onRegion = () => until('the region page', () => location.hash === '#/library/shelf/dom_1' && Boolean(evidenceButton(host!)))
  const onPassage = () => until('the passage', () => Boolean(host!.querySelector('[data-testid="v85-passage-quoted"]')))
  const go = async (n: number) => { await act(async () => { history.go(n) }) }
  const click = async (el: HTMLElement | null | undefined) => { expect(el).toBeTruthy(); await act(async () => { el!.click() }) }
  const restored = () => [grid().scrollTop, document.activeElement === quote()]
  const atTop = () => [grid().scrollTop, document.activeElement?.tagName]

  /** The region page after its quote was opened and Back pressed once. The title stood at 300 and is drawn at 900. */
  async function quoteAndBack(whileAway = () => {}) {
    stubApp()
    history.replaceState(null, '', '/#/library/shelf/dom_1')
    await load()
    await onRegion()
    await click(evidenceButton(host!) as HTMLElement)
    quote()!.getBoundingClientRect = () => ({ top: 300 }) as DOMRect
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: 900, left: 0, width: 0, height: 0 } as DOMRect)
    await click(quote())
    await onPassage()
    whileAway()
    await go(-1)
    await onRegion()
    expect(document.activeElement).toBe(quote())
  }

  it('back, forward and back again finds the quote each time, also after a reload of the source page', async () => {
    await quoteAndBack()
    expect(restored()).toEqual([FAR, true])
    await go(1)
    await onPassage()
    await go(-1)
    await onRegion()
    expect(restored()).toEqual([FAR, true])
    await go(1)
    await onPassage()
    leave()
    await load()
    await onPassage()
    await go(-1)
    await onRegion()
    expect(restored()).toEqual([FAR, true])
  }, 60_000)

  it('Back from a source that was deleted while it was open still returns to the quote', async () => {
    await quoteAndBack()
    expect(host!.querySelector('[data-go="src:web%3Ax%2Fy"]')).toBeTruthy()
    await go(1)
    await onPassage()
    listed = SOURCES.slice(1)
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await step(1000)
    await go(-1)
    await onRegion()
    expect(restored()).toEqual([FAR, true])
    expect(host!.querySelector('[data-go="src:web%3Ax%2Fz"]')).toBeTruthy()
    expect(host!.querySelector('[data-go="src:web%3Ax%2Fy"]')).toBeNull()
  }, 60_000)

  const ordinary = () => host!.querySelector<HTMLElement>('[data-go="src:web%3Ax%2Fz"]')
  const samePassage = () => { const b = document.createElement('button'); b.dataset.go = QUOTED; host!.querySelector('#docView')!.append(b); return b }
  it.each<[string, () => HTMLElement | null, string]>([
    ['an ordinary source', ordinary, '#/library/source/web'],
    ['the side bar', () => host!.querySelector<HTMLElement>('#bLib'), '#/library'],
    ['another link to the same passage', samePassage, '#/library/source/web'],
  ])('after leaving by %s it stays at the top, with the focus on the heading', async (_name, way, hash) => {
    await quoteAndBack()
    grid().scrollTop = 0
    await click(way())
    await until('the other page', () => location.hash.startsWith(hash) && !location.hash.includes('shelf'))
    await go(-1)
    await onRegion()
    expect(atTop()).toEqual([0, 'H1'])
  }, 60_000)

  it.each([['', false], [', also after a reload of the source page', true]])('after leaving by Back and coming forward again it stays at the top%s', async (_name, reload) => {
    stubApp()
    history.replaceState(null, '', '/#/library')
    await load()
    await until('the Library', () => Boolean(host!.querySelector('[data-go="shelf:dom_1"]')))
    await click(host!.querySelector<HTMLElement>('[data-go="shelf:dom_1"]'))
    await onRegion()
    await click(evidenceButton(host!) as HTMLElement)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ top: 900, left: 0, width: 0, height: 0 } as DOMRect)
    await click(quote())
    await onPassage()
    if (reload) { leave(); await load(); await onPassage() }
    await go(-1)
    await onRegion()
    expect(document.activeElement).toBe(quote())
    await go(-1)
    await until('the Library', () => location.hash === '#/library')
    await go(1)
    await onRegion()
    expect(atTop()).toEqual([0, 'H1'])
  }, 60_000)

  it('a reload of a later page keeps the quote for the way back', async () => {
    await quoteAndBack()
    quote()!.getBoundingClientRect = () => ({ top: 300 }) as DOMRect
    await click(quote())
    await onPassage()
    await click(host!.querySelector<HTMLElement>('#bLib'))
    await until('the Library', () => location.hash === '#/library')
    leave()
    await load()
    await until('the Library again', () => Boolean(host!.querySelector('[data-go="shelf:dom_1"]')))
    await go(-1)
    await onPassage()
    await go(-1)
    await onRegion()
    expect(restored()).toEqual([FAR, true])
  }, 60_000)

  it('a reload while standing on the review does not jump, and the claim is still open', async () => {
    await quoteAndBack()
    leave()
    await load()
    await onRegion()
    expect(quote()).toBeTruthy()
    expect(grid().scrollTop).toBe(0)
    expect(document.activeElement).not.toBe(quote())
  }, 60_000)

  it('puts the title in the middle when the window got shorter, where its old height may not be on screen', async () => {
    const shown: unknown[] = []
    vi.spyOn(HTMLElement.prototype, 'scrollIntoView').mockImplementation(function (this: HTMLElement, how) { shown.push([this.dataset.kept, how]) })
    const height = innerHeight
    await quoteAndBack(() => { vi.stubGlobal('innerHeight', height - 300) })
    expect(shown.at(-1)).toEqual([quote()!.dataset.kept, { block: 'center' }])
  }, 60_000)
})
