/**
 * @vitest-environment happy-dom
 *
 * A shelf key addresses the current domain and topic names. `tpc_` is the claim-store id.
 * The star map may use the shelf key and still ask for claims with `tpc_`. A topic with no
 * registry row is still a shelf you can open.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { ClaimEvidenceView, TopicClaim, WeeklyReview } from '../../../lib/runtimeApi'
import type { LibrarySource, LibraryTree } from '../../sai-home/knowledge/library/model'
import { ShowMockContext } from '../mock'
import { LibraryHost, type LibraryContext } from '../library/LibraryScreens'
import { mapDomainNames, mapSkeleton, shelfKey, shelfOfSource, type LibraryRoute } from '../library/model'
import { aggregateDomainStock } from './domainStock'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'
import { zhText } from './zhText.testing'
import type { LibraryStore } from '../library/useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const DOMAIN = 'Sai'
const TOPIC = '檢索'
const RENAMED = '搜尋'
const OTHER = '其他'
const DRAFT = '草稿'
const DISPLAY = '顯示名'
const TPC = 'tpc_search'
const TPC_OTHER = 'tpc_other'
const CONCEPT = 'c-old'
const CLAIM_ID = 'clm_kept'
const EVIDENCE_ID = 'ev_kept'
const QUOTE = '成本穩定，沒有降價'
const CLAIM_TEXT = '定價維持原價。'

const emptyWeek: WeeklyReview = {
  week: { start: '2026-11-02', end: '2026-11-08' },
  numbers: { changes: 0, changes_by_kind: {}, reviews: 0, plans_confirmed: 0, plan_items: 0, plan_items_done: 0, recall_answers: 0, observations: 0, empty: true },
  evidence: [],
  latest_ended_week: null,
  summary: null,
}

const evidence: ClaimEvidenceView = {
  id: EVIDENCE_ID,
  side: 'support',
  ref: { source_id: 'src-b', segment_id: null, quote: QUOTE, independence_key: 'src-b', source_rev: null, origin: 'essence' },
  quote_check: { label: 'SUPPORTED' },
  support_label: 'ENTAILED',
  model: null,
  current: true,
  counted: 'support',
  at: '2026-11-08T00:00:00Z',
}

const claim: TopicClaim = {
  id: CLAIM_ID,
  version: 2,
  text: CLAIM_TEXT,
  status: 'confirmed',
  review: 'none',
  conditions: [],
  support: [evidence],
  counter: [],
  support_count: 1,
  topic_ids: [TPC],
  quote_only_count: 0,
  mismatch_count: 0,
  counter_count: 0,
  at: '2026-11-08T00:00:00Z',
}

function source(id: string, topic: string, title: string): LibrarySource {
  return {
    id, title, source_kind: 'FILE', imported_at: '2026-11-05T00:00:00Z', active: true, citation_count: 0, domain: DOMAIN, topic,
  }
}

function world(topicName: string, moved: boolean) {
  const tree: LibraryTree = {
    domains: [{
      domain: DOMAIN,
      count: 4,
      topics: [
        { topic: topicName, count: moved ? 1 : 2, topic_id: TPC },
        { topic: OTHER, count: moved ? 2 : 1, topic_id: TPC_OTHER },
        { topic: DRAFT, count: 1, topic_id: null },
      ],
    }],
  }
  const sources = [
    source('src-a', moved ? OTHER : topicName, '會移動的筆記'),
    source('src-b', topicName, '留下的筆記'),
    source('src-c', OTHER, '其他筆記'),
    source('src-d', DRAFT, '草稿筆記'),
  ]
  return { tree, sources }
}

function project(tree: LibraryTree, sources: readonly LibrarySource[], display = DOMAIN) {
  const names = mapDomainNames(display, display === DOMAIN ? undefined : DOMAIN)
  const nodes = mapSkeleton([{
    id: 'dom-sai',
    label: names.label,
    ...(names.shelfLabel ? { shelfLabel: names.shelfLabel } : {}),
    count: 1,
    concepts: [{ id: CONCEPT, label: TOPIC, n: 1 }],
  }], tree)
  const stock = aggregateDomainStock(nodes, {
    concepts: [{ id: CONCEPT, domainId: 'dom-sai', lifecycle: 'CONFIRMED' }],
    claims: [{ id: CLAIM_ID, status: 'confirmed', support_count: 1, topic_ids: [TPC], review: 'none' }],
    sources: sources.map((row) => ({ id: row.id, domain: row.domain })),
    topics: tree.domains.flatMap((d) => d.topics.map((t) => ({ topicId: t.topic_id ?? null, domainLabel: d.domain }))),
  })
  return nodes.map((d, i) => ({ ...d, ...stock[i] }))
}

let mapRoot: HTMLElement
let handle: ReplicaHandle | null = null
let mounted: { view: string; shelf: string | null } | null = null
let conceptAsked: string[] = []
let reactRoot: Root | null = null
let shelfHost: HTMLElement | null = null

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
  mock: false,
  dev: false,
  text: zhText,
  dateline: '11 月 9 日',
  greeting: '早安。',
  todayHTML: '',
  letter: () => ({ props: '', html: '' }),
  domains: [],
  links: [],
  unknowns: [],
  districts: null,
  setAutomation: async () => undefined,
  history: null,
  concept: (id) => {
    conceptAsked.push(id)
    return id === CONCEPT
      ? { label: TOPIC, description: '概念正文', confirmed: true, sources: [], shelves: [] }
      : undefined
  },
  threads: () => [],
  openChat: () => undefined,
  send: () => undefined,
  search: () => undefined,
  startTour: () => undefined,
  openPanel: () => undefined,
  onView: () => undefined,
  onTheme: () => undefined,
  weekly: { load: () => Promise.resolve(emptyWeek), write: () => Promise.reject(new Error('no model')) },
  library: {
    mount: (_el, route) => { mounted = { view: route.view, shelf: route.shelf } },
    crumbs: () => [],
    domainShelf: () => null,
    palette: () => [],
    staged: () => 0,
  },
  self: { mount: () => undefined },
  you: [],
  together: null,
  timeline: { load: () => Promise.resolve([]), resolve: () => [], text: (key) => key, lang: () => 'zh-TW' },
  ...over,
})

function stopMap() {
  handle?.destroy()
  handle = null
  mapRoot?.remove()
}

function start(domains: ReplicaAdapter['domains']) {
  stopMap()
  mounted = null
  conceptAsked = []
  mapRoot = document.createElement('div')
  document.body.append(mapRoot)
  mapRoot.innerHTML = MARKUP
  handle = startReplica(mapRoot, adapter({ domains }))
  return handle
}

const settle = () => new Promise((r) => setTimeout(r, 40))

async function committedShelf() {
  let hash = ''
  let lt: string | null = null
  for (let i = 0; i < 40; i++) {
    const snap = (history.state as { snapshot?: { doc?: string; lt?: string | null } } | null)?.snapshot
    hash = location.hash
    if (snap?.doc === 'shelf') lt = snap.lt ?? null
    if (hash.includes('/library/shelf/') && lt) return { hash, lt }
    await new Promise((r) => setTimeout(r, 50))
  }
  return { hash, lt }
}

function row(prefix: string, label: string) {
  return [...mapRoot.querySelectorAll<HTMLElement>('#mapside [data-t]')].find((el) => {
    const id = el.getAttribute('data-t') ?? ''
    return id.startsWith(prefix) && (el.textContent ?? '').includes(label)
  })
}

async function openTopic(label: string) {
  const h = handle
  if (!h) throw new Error('map not started')
  await h.go('district:r_0')
  await settle()
  const topic = row('rs_', label)
  const concept = row('rc_', TOPIC)
  expect(topic, label).toBeTruthy()
  expect(concept, 'concept row').toBeTruthy()
  topic?.click()
  await settle()
  const route = await committedShelf()
  return {
    mapNodeId: topic?.getAttribute('data-t'),
    conceptNodeId: concept?.getAttribute('data-t'),
    shelf: mounted?.shelf ?? null,
    hash: route.hash,
    committed: route.lt,
    stock: mapRoot.querySelector('#mapside')?.textContent ?? '',
  }
}

function stub(calls: string[]) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    calls.push(url)
    const body = (value: unknown) => ({ ok: true, status: 200, json: async () => value })
    if (url.includes('/v1/claims?')) {
      const id = new URL(url, 'http://sai.test').searchParams.get('topic_id')
      const claims = id === TPC ? [claim] : []
      return body({ claims, count: claims.length, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    }
    if (url.includes(`/v1/claims/${CLAIM_ID}`)) return body({ versions: [] })
    if (url.includes('/v1/essence')) return body({ essence: null })
    if (url.includes('/v1/versions/')) return body({ versions: [] })
    return body({ ok: true })
  }))
}

async function drawShelf(tree: LibraryTree, sources: LibrarySource[], shelf: string) {
  await act(async () => { reactRoot?.unmount() })
  shelfHost?.remove()
  const calls: string[] = []
  stub(calls)
  const lib: LibraryStore = {
    tree, sources, proposals: [], essences: new Map(), failed: false,
    refresh: vi.fn(), setProposals: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(),
    source: (id) => {
      const row = sources.find((item) => item.id === id)
      return row && { title: row.title, domain: row.domain, topic: row.topic }
    },
  }
  const ctx: LibraryContext = { lib, atlas: new Set(), onAsk: vi.fn() }
  shelfHost = document.createElement('div')
  document.body.append(shelfHost)
  const shell = document.createElement('div')
  document.body.append(shell)
  reactRoot = createRoot(shell)
  const route: LibraryRoute = { view: 'shelf', shelf, source: null, domain: null }
  await act(async () => {
    reactRoot?.render(<ShowMockContext.Provider value={false}><LibraryHost host={shelfHost!} route={route} ctx={ctx} onDrawn={() => undefined} /></ShowMockContext.Provider>)
  })
  for (let i = 0; i < 20; i++) {
    await act(async () => { await new Promise((r) => setTimeout(r, 10)) })
    if (shelfHost.textContent?.includes(CLAIM_TEXT) || calls.some((url) => url.includes('/v1/claims?'))) break
  }
  return { host: shelfHost, calls }
}

beforeEach(() => {
  location.hash = ''
  history.replaceState(null, '', '/')
  localStorage.clear()
  mounted = null
  conceptAsked = []
  setAppLocale('zh-TW')
})

afterEach(() => {
  stopMap()
  act(() => { reactRoot?.unmount() })
  shelfHost?.remove()
  reactRoot = null
  shelfHost = null
  vi.unstubAllGlobals()
})

describe('topic shelf address and registry id', () => {
  it('opens a shelf from the map key and asks for claims with tpc_, even when a topic has no registry id', async () => {
    const { tree, sources } = world(TOPIC, false)
    const domains = project(tree, sources)
    const search = domains[0].concepts.find((node) => node.kind === 'topic' && node.label === TOPIC)
    const draft = domains[0].concepts.find((node) => node.kind === 'topic' && node.label === DRAFT)
    const concept = domains[0].concepts.find((node) => node.kind === 'concept')
    expect(search).toMatchObject({ id: shelfKey(DOMAIN, TOPIC), shelf: shelfKey(DOMAIN, TOPIC) })
    expect(draft).toMatchObject({ id: shelfKey(DOMAIN, DRAFT), shelf: shelfKey(DOMAIN, DRAFT) })
    expect(search?.id).not.toBe(TPC)
    expect(concept).toMatchObject({ id: CONCEPT, label: TOPIC })

    start(domains)
    const opened = await openTopic(TOPIC)
    const key = shelfKey(DOMAIN, TOPIC)
    expect(opened.mapNodeId).toBe(`rs_${key}`)
    expect(opened.conceptNodeId).toBe(`rc_${CONCEPT}`)
    expect(opened.shelf).toBe(key)
    expect(opened.committed).toBe(key)
    expect(decodeURIComponent(opened.hash.split('/library/shelf/')[1] ?? '')).toBe(key)
    expect(opened.stock).toContain('存量 6')
    const searchRows = [...mapRoot.querySelectorAll('#mapside [data-t]')].filter((el) => el.textContent?.includes(TOPIC))
    expect(searchRows.map((el) => el.getAttribute('data-t')).sort()).toEqual([`rc_${CONCEPT}`, `rs_${key}`].sort())

    stopMap()
    const page = await drawShelf(tree, sources, key)
    expect(page.host.textContent).toContain(CLAIM_TEXT)
    expect(page.calls.some((url) => url.includes(`/v1/claims?topic_id=${TPC}`))).toBe(true)
    expect(page.calls.some((url) => url.includes(key))).toBe(false)
    const evidenceButton = page.host.querySelector<HTMLElement>('[data-testid="v85-claim"] button[aria-expanded]')
    await act(async () => { evidenceButton?.click(); await new Promise((r) => setTimeout(r, 0)) })
    expect(page.host.textContent).toContain(QUOTE)
    expect(page.calls.some((url) => url.includes(`/v1/claims/${CLAIM_ID}`))).toBe(true)
    expect(page.calls.some((url) => url.includes(EVIDENCE_ID))).toBe(false)

    const draftPage = await drawShelf(tree, sources, shelfKey(DOMAIN, DRAFT))
    expect(draftPage.host.querySelector('h1')?.textContent).toBe(DRAFT)
    expect(draftPage.host.textContent).not.toContain(CLAIM_TEXT)
    expect(draftPage.calls.some((url) => url.includes('/v1/claims?'))).toBe(false)
  }, 20_000)

  it('gives a renamed topic a new shelf key and leaves the old registry id behind', async () => {
    const before = world(TOPIC, false)
    const after = world(RENAMED, false)
    const renamed = after.tree.domains[0].topics.find((topic) => topic.topic === RENAMED)
    if (renamed) renamed.topic_id = null
    const beforeKey = shelfKey(DOMAIN, TOPIC)
    const afterKey = shelfKey(DOMAIN, RENAMED)
    expect(afterKey).not.toBe(beforeKey)

    start(project(before.tree, before.sources))
    const first = await openTopic(TOPIC)
    stopMap()
    start(project(after.tree, after.sources))
    const second = await openTopic(RENAMED)
    expect(second.mapNodeId).toBe(`rs_${afterKey}`)
    expect(second.mapNodeId).not.toBe(first.mapNodeId)
    expect(second.conceptNodeId).toBe(first.conceptNodeId)
    expect(second.conceptNodeId).toBe(`rc_${CONCEPT}`)
    expect(second.shelf).toBe(afterKey)
    expect(second.committed).toBe(afterKey)
    expect(decodeURIComponent(second.hash.split('/library/shelf/')[1] ?? '')).toBe(afterKey)
    const stillTwo = [...mapRoot.querySelectorAll('#mapside [data-t]')]
    expect(stillTwo.some((el) => el.getAttribute('data-t') === `rc_${CONCEPT}` && el.textContent?.includes(TOPIC))).toBe(true)
    expect(stillTwo.some((el) => el.getAttribute('data-t') === `rs_${afterKey}` && el.textContent?.includes(RENAMED))).toBe(true)

    await handle?.go('district:r_0')
    await settle()
    row('rc_', TOPIC)?.click()
    for (let i = 0; i < 30 && !(mapRoot.querySelector('#tdoc')?.textContent ?? '').includes('概念正文'); i++) {
      await new Promise((r) => setTimeout(r, 50))
    }
    expect(conceptAsked).toContain(CONCEPT)
    expect(conceptAsked.every((id) => id === CONCEPT)).toBe(true)

    stopMap()
    const page = await drawShelf(after.tree, after.sources, afterKey)
    expect(page.host.querySelector('h1')?.textContent).toBe(RENAMED)
    expect(page.host.textContent).not.toContain(CLAIM_TEXT)
    expect(page.host.textContent).toContain('這個主題還沒有主張')
    expect(page.calls.some((url) => url.includes('/v1/claims?'))).toBe(false)
    expect(page.calls.some((url) => url.includes(TPC))).toBe(false)
    expect(page.calls.some((url) => url.includes(CLAIM_ID))).toBe(false)
    expect(page.calls.some((url) => url.includes(EVIDENCE_ID))).toBe(false)

    const stale = await drawShelf(after.tree, after.sources, beforeKey)
    expect(stale.host.querySelector('h1')?.textContent).toBe(TOPIC)
    expect(stale.host.textContent).not.toContain(CLAIM_TEXT)
    expect(stale.calls.some((url) => url.includes('/v1/claims?'))).toBe(false)
    expect(stale.calls.some((url) => url.includes(TPC))).toBe(false)
  }, 20_000)

  it('moves one source onto another shelf and leaves both topic keys and both registry ids', async () => {
    const before = world(TOPIC, false)
    const after = world(TOPIC, true)
    const key = shelfKey(DOMAIN, TOPIC)
    const otherKey = shelfKey(DOMAIN, OTHER)
    expect(shelfOfSource(before.tree, before.sources[0])?.key).toBe(key)
    expect(shelfOfSource(after.tree, after.sources[0])?.key).toBe(otherKey)
    expect(before.sources[0].id).toBe('src-a')

    start(project(before.tree, before.sources))
    const first = await openTopic(TOPIC)
    stopMap()
    start(project(after.tree, after.sources))
    const second = await openTopic(TOPIC)
    expect(second.mapNodeId).toBe(first.mapNodeId)
    expect(second.mapNodeId).toBe(`rs_${key}`)
    expect(second.conceptNodeId).toBe(`rc_${CONCEPT}`)
    expect(second.shelf).toBe(key)
    expect(decodeURIComponent(second.hash.split('/library/shelf/')[1] ?? '')).toBe(key)
    expect(second.stock).toContain('存量 6')
    const ids = [...mapRoot.querySelectorAll('#mapside [data-t]')].map((el) => el.getAttribute('data-t'))
    expect(ids).toContain(`rs_${otherKey}`)
    expect(ids).not.toContain('src-a')
    expect(ids.every((id) => id !== TPC && id !== TPC_OTHER && id !== CLAIM_ID && id !== EVIDENCE_ID)).toBe(true)

    stopMap()
    const origin = await drawShelf(after.tree, after.sources, key)
    expect(origin.calls.some((url) => url.includes(`/v1/claims?topic_id=${TPC}`))).toBe(true)
    const other = await drawShelf(after.tree, after.sources, otherKey)
    expect(other.host.querySelector('h1')?.textContent).toBe(OTHER)
    expect(other.calls.some((url) => url.includes(`/v1/claims?topic_id=${TPC}`))).toBe(false)
    expect(other.calls.some((url) => url.includes(`/v1/claims?topic_id=${TPC_OTHER}`))).toBe(true)
    expect(other.host.textContent).not.toContain(CLAIM_TEXT)
  }, 20_000)

  it('keeps the shelf key when only the domain display name changes', async () => {
    const { tree, sources } = world(TOPIC, false)
    const key = shelfKey(DOMAIN, TOPIC)
    start(project(tree, sources, DISPLAY))
    const opened = await openTopic(TOPIC)
    expect(opened.mapNodeId).toBe(`rs_${key}`)
    expect(opened.conceptNodeId).toBe(`rc_${CONCEPT}`)
    expect(opened.shelf).toBe(key)
    expect(decodeURIComponent(opened.hash.split('/library/shelf/')[1] ?? '')).toBe(key)
    expect(opened.stock).toContain('存量 6')
    const labels = [...mapRoot.querySelectorAll('#map .dl')].map((el) => el.textContent)
    expect(labels.filter((label) => label === DISPLAY)).toHaveLength(1)
    expect(labels).not.toContain(DOMAIN)

    stopMap()
    const page = await drawShelf(tree, sources, key)
    expect(page.host.querySelector('h1')?.textContent).toBe(TOPIC)
    expect(page.calls.some((url) => url.includes(`/v1/claims?topic_id=${TPC}`))).toBe(true)
    expect(page.host.textContent).toContain(CLAIM_TEXT)
  }, 20_000)
})

describe('the + control enters the same node a click opens', () => {
  const level = () => mapRoot.querySelector('#stage')?.className ?? ''
  async function until(ok: () => boolean) {
    for (let i = 0; i < 40 && !ok(); i++) await new Promise((r) => setTimeout(r, 50))
  }
  async function backToDomain() {
    await handle?.go('district:r_0')
    await until(() => level() === 'lv-district')
    await settle()
    mounted = null
    conceptAsked = []
  }
  function plus() {
    mapRoot.querySelector<HTMLElement>('#zin')?.click()
  }
  const conceptShown = () => (mapRoot.querySelector('#tdoc')?.textContent ?? '').includes('概念正文')

  it('opens the Library shelf for a topic node and the concept page for a same-named concept node', async () => {
    const { tree, sources } = world(TOPIC, false)
    const key = shelfKey(DOMAIN, TOPIC)
    start(project(tree, sources))
    await backToDomain()

    row('rs_', TOPIC)?.click()
    await until(() => mounted !== null)
    expect(mounted).toMatchObject({ view: 'shelf', shelf: key })

    await backToDomain()
    plus()
    await until(() => mounted !== null || level() === 'lv-topic')
    expect(level()).not.toBe('lv-topic')
    expect(mounted).toMatchObject({ view: 'shelf', shelf: key })
    expect(conceptAsked).toEqual([])

    await backToDomain()
    row('rc_', TOPIC)?.click()
    await until(conceptShown)
    expect(conceptAsked).toContain(CONCEPT)

    await backToDomain()
    plus()
    await until(() => level() === 'lv-topic' && conceptShown())
    expect(level()).toBe('lv-topic')
    expect(conceptAsked).toContain(CONCEPT)
    expect(mounted).toBeNull()
  }, 20_000)

  it('does not pick the first node when nothing is picked in a domain with many nodes', async () => {
    const { tree, sources } = world(TOPIC, false)
    start(project(tree, sources))
    await backToDomain()
    expect(mapRoot.querySelectorAll('#map .top.ft')).toHaveLength(0)
    plus()
    await settle()
    await settle()
    expect(level()).toBe('lv-district')
    expect(mounted).toBeNull()
    expect(conceptAsked).toEqual([])
  }, 20_000)

  it('enters the only node of a one-node domain', async () => {
    const { tree, sources } = world(TOPIC, false)
    const only = project(tree, sources).map((d) => ({ ...d, concepts: d.concepts.filter((c) => c.kind === 'topic' && c.label === TOPIC) }))
    start(only)
    await backToDomain()
    plus()
    await until(() => mounted !== null)
    expect(mounted).toMatchObject({ view: 'shelf', shelf: shelfKey(DOMAIN, TOPIC) })
  }, 20_000)

  it('goes back to the domain, not a topic page, when - is pressed on a shelf opened from the map', async () => {
    const { tree, sources } = world(TOPIC, false)
    start(project(tree, sources))
    await backToDomain()
    row('rs_', TOPIC)?.click()
    await until(() => mounted !== null && level() === 'lv-doc')
    // The map-to-page transition holds the engine busy for about 620 ms.
    await new Promise((r) => setTimeout(r, 800))
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: '-', bubbles: true }))
    await until(() => level() !== 'lv-doc')
    await settle()
    expect(level()).toBe('lv-district')
  }, 20_000)
})
