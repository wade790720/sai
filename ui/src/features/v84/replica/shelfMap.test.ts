/**
 * @vitest-environment happy-dom
 *
 * The star map draws shelf domains when the library has sources and no distilled concepts yet.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { LibraryTree } from '../../sai-home/knowledge/library/model'
import { mapSkeleton, shelfKey } from '../library/model'
import { aggregateDomainStock } from './domainStock'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'
import { zhText } from './zhText.testing'
import type { WeeklyReview } from '../../../lib/runtimeApi'

const emptyWeek: WeeklyReview = {
  week: { start: '2026-11-02', end: '2026-11-08' },
  numbers: { changes: 0, changes_by_kind: {}, reviews: 0, plans_confirmed: 0, plan_items: 0, plan_items_done: 0, recall_answers: 0, observations: 0, empty: true },
  evidence: [],
  latest_ended_week: null,
  summary: null,
}

const saiTree: LibraryTree = {
  domains: [
    {
      domain: 'Sai', count: 23,
      topics: [
        { topic: '商業策略', count: 3 },
        { topic: '檢索', count: 2 },
        { topic: '整體架構', count: 8 },
        { topic: '開發流程', count: 8 },
        { topic: '開發工具', count: 2 },
      ],
      direct_sources: [{ id: 'loose', title: '不該成為節點' }],
    },
    { domain: '未分類', count: 1, topics: [{ topic: '雜', count: 1 }] },
  ],
}

let root: HTMLElement
let handle: ReplicaHandle | null = null
let mounted: { view: string; shelf: string | null } | null = null
/** Read through a function so a prior `mounted = null` does not narrow `.shelf` to never. */
const mountedShelf = () => (mounted ? mounted.shelf : null)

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
  concept: () => undefined,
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

function start(over: Partial<ReplicaAdapter> = {}) {
  root = document.createElement('div')
  document.body.append(root)
  root.innerHTML = MARKUP
  handle = startReplica(root, adapter(over))
  return handle
}

const settle = () => new Promise((r) => setTimeout(r, 40))

beforeEach(() => { location.hash = ''; history.replaceState(null, '', '/'); localStorage.clear(); mounted = null })
afterEach(() => { handle?.destroy(); handle = null; root?.remove() })

describe('shelf skeleton on the star map', () => {
  it('draws each shelf domain with a source count and hides the empty state', async () => {
    const h = start({ domains: mapSkeleton([], saiTree) })
    await h.go('city')
    await settle()
    const labels = Array.from(root.querySelectorAll('#map .dl')).map((el) => el.textContent)
    expect(labels).toContain('Sai')
    expect(labels).not.toContain('未分類')
    expect(root.querySelector('#map .dsub')?.textContent).toBe('23 份來源')
    const text = root.textContent ?? ''
    expect(text).not.toContain('這裡還沒有知識')
    expect(text).not.toContain('星圖上還沒有區域')
    expect(text).not.toContain('不該成為節點')
  })

  it('lists each topic with its source count and 已提煉 0/n, then opens that topic source list', async () => {
    const h = start({ domains: mapSkeleton([], saiTree) })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    for (const [name, count] of [['商業策略', '3'], ['檢索', '2'], ['整體架構', '8'], ['開發流程', '8'], ['開發工具', '2']] as const) {
      expect(side).toContain(name)
      expect(side).toContain(`${count} 份來源`)
    }
    expect(side.match(/已提煉 0\/\d+/g)?.length).toBe(5)
    expect(side).not.toContain('不該成為節點')
    const row = Array.from(root.querySelectorAll('#mapside [data-t]')).find((el) => el.textContent?.includes('檢索'))
    expect(row).toBeTruthy()
    ;(row as HTMLElement).click()
    await settle()
    expect(mounted).toEqual({ view: 'shelf', shelf: shelfKey('Sai', '檢索') })
  })

  it('draws one node when the shelf and a formal domain share a name, and keeps the other concept domain', async () => {
    const h = start({
      domains: mapSkeleton([
        { id: 'dom-sai', label: 'Sai', count: 1, concepts: [{ id: 'c1', label: '另一概念', n: 1 }] },
        { id: 'dom-other', label: '另一領域', count: 1, concepts: [{ id: 'c2', label: '一個概念', n: 2 }] },
      ], saiTree),
    })
    await h.go('city')
    await settle()
    const labels = Array.from(root.querySelectorAll('#map .dl')).map((el) => el.textContent)
    expect(labels.filter((l) => l === 'Sai')).toHaveLength(1)
    expect(labels).toContain('另一領域')
    expect(labels).not.toContain('未分類')
    const sai = Array.from(root.querySelectorAll('#map .dist')).find((el) => el.querySelector('.dl')?.textContent === 'Sai')
    expect(sai?.querySelector('.dsub')?.textContent).toBe('23 份來源')
  })

  it('opens a same-name topic on its shelf and a same-name concept on its own page', async () => {
    const topicId = `rs_${shelfKey('Sai', '檢索')}`
    const conceptId = 'rc_c-old'
    const h = start({
      domains: mapSkeleton([
        { id: 'dom-sai', label: 'Sai', count: 2, concepts: [{ id: 'c-old', label: '檢索', n: 4 }, { id: 'c-keep', label: '另一概念', n: 1 }] },
      ], saiTree),
      concept: (id) => id === 'c-old'
        ? { label: '檢索', description: '概念正文', confirmed: false, sources: [], shelves: [] }
        : undefined,
    })
    await h.go('district:r_0')
    await settle()
    const row = (id: string) => root.querySelector<HTMLElement>(`#mapside [data-t="${id}"]`)
    expect(row(topicId)?.textContent).toContain('檢索')
    expect(row(conceptId)?.textContent).toContain('檢索')
    const topicHead = Array.from(root.querySelectorAll('#mapside h4')).find((el) => el.textContent?.includes('主題'))
    const conceptHead = Array.from(root.querySelectorAll('#mapside h4')).find((el) => (el.textContent ?? '').includes('概念') && !(el.textContent ?? '').includes('主題'))
    expect(topicHead?.nextElementSibling?.querySelector(`[data-t="${topicId}"]`)).toBeTruthy()
    expect(conceptHead?.nextElementSibling?.querySelector(`[data-t="${conceptId}"]`)).toBeTruthy()

    row(topicId)?.click()
    await settle()
    expect(mounted).toEqual({ view: 'shelf', shelf: shelfKey('Sai', '檢索') })

    mounted = null
    await h.go('district:r_0')
    await settle()
    row(conceptId)?.click()
    for (let i = 0; i < 30 && !(root.querySelector('#tdoc')?.textContent ?? '').includes('概念正文'); i++) {
      await new Promise((r) => setTimeout(r, 50))
    }
    expect(mounted).toBeNull()
    const page = root.querySelector('#tdoc')?.textContent ?? ''
    expect(page).toContain('概念正文')
    expect(page).toContain('候選，你還沒確認')
    expect(page).not.toContain('你已確認')
  })

  it('opens the concept page when a concept node also carries a shelf field', async () => {
    const shelf = shelfKey('Sai', '檢索')
    const h = start({
      domains: [{
        id: 'dom-sai',
        label: 'Sai',
        count: 1,
        unit: 'concepts',
        concepts: [{ kind: 'concept', id: 'c-hole', label: '檢索', n: 1, shelf }],
      }],
      concept: (id) => id === 'c-hole'
        ? { label: '檢索', description: '概念仍在自己的頁', confirmed: true, sources: [], shelves: [] }
        : undefined,
    })
    await h.go('district:r_0')
    await settle()
    const row = root.querySelector<HTMLElement>('#mapside [data-t="rc_c-hole"]')
    expect(row).toBeTruthy()
    row?.click()
    for (let i = 0; i < 30 && !(root.querySelector('#tdoc')?.textContent ?? '').includes('概念仍在自己的頁'); i++) {
      await new Promise((r) => setTimeout(r, 50))
    }
    expect(mounted).toBeNull()
    const page = root.querySelector('#tdoc')?.textContent ?? ''
    expect(page).toContain('概念仍在自己的頁')
    expect(page).toContain('你已確認')
  })

  it('shows governed stock on the district, not the topic list or the shelf total', async () => {
    const h = start({
      domains: [{
        id: 'dom-sai',
        label: 'Sai',
        count: 23,
        unit: 'sources',
        confirmedConcepts: 1,
        evidencedClaims: 1,
        confirmedClaims: 2,
        candidateClaims: 1,
        uniqueSources: 2,
        concepts: [
          { kind: 'topic', id: shelfKey('Sai', '檢索'), label: '檢索', n: 9, shelf: shelfKey('Sai', '檢索') },
          { kind: 'topic', id: shelfKey('Sai', '其他'), label: '其他', n: 8, shelf: shelfKey('Sai', '其他') },
          { kind: 'concept', id: 'c-cand', label: '檢索', n: 4 },
          { kind: 'concept', id: 'c-ok', label: '已確認', n: 1 },
        ],
      }],
    })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('檢索')
    expect(side).toContain('存量 4')
    expect(side).toContain('成熟 33%')
    expect(side).not.toContain('爭議')
    expect(side).not.toContain('未歸屬')
    expect(side).not.toContain('未計入')
    expect(side).not.toContain('存量 23')
    expect(side).not.toContain('存量 28')
    await h.go('city')
    await settle()
    const terrain = root.querySelector<HTMLElement>('#terrain')
    Object.defineProperty(terrain, 'clientWidth', { configurable: true, value: 900 })
    Object.defineProperty(terrain, 'clientHeight', { configurable: true, value: 700 })
    const canvas = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
      putImageData() {},
      drawImage() {},
    } as unknown as CanvasRenderingContext2D)
    try {
      root.querySelector<HTMLElement>('[data-vm="terrain"]')?.click()
      await settle()
      const peaks = terrain?.textContent ?? ''
      expect(peaks).toContain('存量 4')
      expect(peaks).toContain('成熟 33%')
    } finally {
      canvas.mockRestore()
    }
  })

  it('labels disputed claims and claims that have no topic', async () => {
    const h = start({
      domains: [{
        id: 'dom-sai',
        label: 'Sai',
        count: 2,
        unit: 'concepts',
        confirmedConcepts: 1,
        evidencedClaims: 1,
        confirmedClaims: 2,
        candidateClaims: 0,
        uniqueSources: 1,
        disputedClaims: 1,
        unplacedClaims: 2,
        concepts: [{ kind: 'concept', id: 'c-ok', label: '已確認', n: 1 }],
      }],
    })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('存量 3')
    expect(side).toContain('爭議 1')
    expect(side).toContain('未歸屬 2')
    expect(side).not.toContain('未計入')
    await h.go('city')
    await settle()
    const terrain = root.querySelector<HTMLElement>('#terrain')
    Object.defineProperty(terrain, 'clientWidth', { configurable: true, value: 900 })
    Object.defineProperty(terrain, 'clientHeight', { configurable: true, value: 700 })
    const canvas = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
      putImageData() {},
      drawImage() {},
    } as unknown as CanvasRenderingContext2D)
    try {
      root.querySelector<HTMLElement>('[data-vm="terrain"]')?.click()
      await settle()
      const peaks = terrain?.textContent ?? ''
      expect(peaks).toContain('爭議 1')
      expect(peaks).toContain('未歸屬 2')
    } finally {
      canvas.mockRestore()
    }
  })

  it('shows 爭議 from stock only when a confirmed claim has ENTAILED support', async () => {
    const domain = {
      id: 'dom-sai',
      label: 'Sai',
      concepts: [{ kind: 'concept' as const, id: 'c-ok', label: '已確認', n: 1 }],
    }
    const [stock] = aggregateDomainStock([domain], {
      concepts: [{ id: 'c-ok', domainId: 'dom-sai', lifecycle: 'CONFIRMED' }],
      claims: [
        { id: 'a', status: 'confirmed', support_count: 1, review: 'disputed', counter_count: 4, topic_ids: ['t-sai'] },
        {
          id: 'b',
          status: 'confirmed',
          support_count: 0,
          review: 'disputed',
          quote_only_count: 2,
          topic_ids: ['t-sai'],
          support: [{ counted: 'quote_only', support_label: 'UNCHECKED', quote_check: { label: 'SUPPORTED' } }],
        },
        { id: 'c', status: 'confirmed', support_count: 1, review: 'none', topic_ids: ['t-sai'] },
        { id: 'd', status: 'candidate', support_count: 1, review: 'disputed', topic_ids: ['t-sai'] },
      ],
      sources: [{ id: 's1', domain: 'Sai' }],
      topics: [{ topicId: 't-sai', domainLabel: 'Sai' }],
    })
    expect(stock.disputedClaims).toBe(1)
    const h = start({
      domains: [{
        ...domain,
        count: 1,
        unit: 'concepts',
        confirmedConcepts: stock.confirmedConcepts,
        evidencedClaims: stock.evidencedClaims,
        confirmedClaims: stock.confirmedClaims,
        candidateClaims: stock.candidateClaims,
        uniqueSources: stock.uniqueSources,
        disputedClaims: stock.disputedClaims,
        unplacedClaims: stock.unplacedClaims,
      }],
    })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('爭議 1')
    expect(side).not.toContain('爭議 2')
    await h.go('city')
    await settle()
    const terrain = root.querySelector<HTMLElement>('#terrain')
    Object.defineProperty(terrain, 'clientWidth', { configurable: true, value: 900 })
    Object.defineProperty(terrain, 'clientHeight', { configurable: true, value: 700 })
    const canvas = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
      putImageData() {},
      drawImage() {},
    } as unknown as CanvasRenderingContext2D)
    try {
      root.querySelector<HTMLElement>('[data-vm="terrain"]')?.click()
      await settle()
      const peaks = terrain?.textContent ?? ''
      expect(peaks).toContain('爭議 1')
      expect(peaks).not.toContain('爭議 2')
    } finally {
      canvas.mockRestore()
    }
  })

  it('says the stock is missing instead of counting topics as confirmed concepts', async () => {
    const h = start({ domains: mapSkeleton([], saiTree) })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('23 份來源')
    expect(side).toContain('資料不足')
    expect(side).toContain('未計入')
    expect(side).not.toMatch(/存量/)
  })

  it('shows an honest zero when every governed count is zero', async () => {
    const h = start({
      domains: [{
        id: 'dom-sai',
        label: 'Sai',
        count: 5,
        unit: 'concepts',
        confirmedConcepts: 0,
        evidencedClaims: 0,
        confirmedClaims: 0,
        candidateClaims: 0,
        uniqueSources: 0,
        concepts: [
          { kind: 'topic', id: 't', label: '檢索', n: 5, shelf: 't' },
        ],
      }],
    })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('存量 0')
    expect(side).toContain('資料不足')
    expect(side).not.toContain('存量 5')
    expect(side).not.toContain('存量 1')
  })

  it('draws no maturity mountain when claim tallies are unknown', async () => {
    const h = start({
      domains: [{
        id: 'dom-gap',
        label: '缺口',
        count: 1,
        unit: 'concepts',
        confirmedConcepts: 1,
        evidencedClaims: null,
        confirmedClaims: null,
        candidateClaims: null,
        uniqueSources: 2,
        concepts: [{ kind: 'concept', id: 'c-ok', label: '已確認', n: 1 }],
      }],
    })
    await h.go('city')
    await settle()
    expect(Number(root.querySelector('#map .dist .body')?.getAttribute('r'))).toBe(16)
    const terrain = root.querySelector<HTMLElement>('#terrain')
    Object.defineProperty(terrain, 'clientWidth', { configurable: true, value: 900 })
    Object.defineProperty(terrain, 'clientHeight', { configurable: true, value: 700 })
    const canvas = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
      putImageData() {},
      drawImage() {},
    } as unknown as CanvasRenderingContext2D)
    try {
      root.querySelector<HTMLElement>('[data-vm="terrain"]')?.click()
      await settle()
      const bands = Array.from(terrain?.querySelectorAll('path.tctr') ?? [])
      expect(bands.length).toBeGreaterThan(0)
      expect(bands.every((path) => (path.getAttribute('d') ?? '') === '')).toBe(true)
      const peak = terrain?.querySelector('.tpeak .tps')?.textContent ?? ''
      expect(peak).toContain('資料不足')
      expect(peak).toContain('未計入')
      expect(peak).not.toContain('成熟')
      expect(peak).not.toMatch(/存量/)
    } finally {
      canvas.mockRestore()
    }
  })

  it('labels a measured zero maturity without calling it missing', async () => {
    const h = start({
      domains: [{
        id: 'dom-zero',
        label: '空',
        count: 0,
        unit: 'concepts',
        confirmedConcepts: 0,
        evidencedClaims: 0,
        confirmedClaims: 3,
        candidateClaims: 0,
        uniqueSources: 0,
        concepts: [],
      }],
    })
    await h.go('district:r_0')
    await settle()
    expect(root.querySelector('#mapside')?.textContent ?? '').toContain('存量 0 · 成熟 0%')
  })

  it('does not enlarge a 資料不足 domain from confirmed concepts filled in as zero claims', async () => {
    const h = start({
      domains: [{
        id: 'dom-gap',
        label: '缺口',
        count: 1,
        unit: 'concepts',
        confirmedConcepts: 9,
        evidencedClaims: null,
        confirmedClaims: null,
        candidateClaims: null,
        uniqueSources: null,
        concepts: [{ kind: 'concept', id: 'c-ok', label: '已確認', n: 1 }],
      }],
    })
    await h.go('city')
    await settle()
    const radius = Number(root.querySelector('#map .dist .body')?.getAttribute('r'))
    const leaked = 16 + Math.sqrt(9) * 1.9
    const verifiedZero = 16 + Math.sqrt(1) * 1.9
    expect(radius).toBe(16)
    expect(radius).toBeLessThan(verifiedZero)
    expect(radius).toBeLessThan(leaked)
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('資料不足')
    expect(side).not.toMatch(/存量/)
  })

  it('opens the current shelf after a display name or a domain move, and a previous shelf link stays on the old place', async () => {
    const conceptId = 'c-price'
    const current = shelfKey('商業', '方案')
    const previous = shelfKey('定價', '方案')
    const tree: LibraryTree = {
      domains: [{ domain: '商業', count: 2, topics: [{ topic: '方案', count: 2, topic_id: 'tpc_keep' }] }],
    }
    const domains = mapSkeleton([
      { id: 'dom-price', label: '顯示名', shelfLabel: '商業', count: 1, concepts: [{ id: conceptId, label: '方案', n: 1 }] },
    ], tree)
    const h = start({
      domains,
      concept: (id) => id === conceptId
        ? { label: '方案', description: '概念正文', confirmed: true, sources: [], shelves: [] }
        : undefined,
    })
    await h.go('district:r_0')
    await settle()
    const topicRow = root.querySelector<HTMLElement>(`#mapside [data-t="rs_${current}"]`)
    const conceptRow = root.querySelector<HTMLElement>(`#mapside [data-t="rc_${conceptId}"]`)
    expect(topicRow?.textContent).toContain('方案')
    expect(conceptRow?.textContent).toContain('方案')
    expect(root.querySelector(`[data-t="rs_${previous}"]`)).toBeNull()
    expect(root.querySelector('[data-t*="tpc_keep"]')).toBeNull()
    topicRow?.click()
    await settle()
    expect(mounted).toEqual({ view: 'shelf', shelf: current })

    const shelfUrl = `#/library/shelf/${encodeURIComponent(current)}`
    let address = location.hash
    for (let i = 0; i < 40 && !address.includes(shelfUrl); i++) {
      await new Promise((r) => setTimeout(r, 50))
      address = location.hash
    }
    expect(address).toContain(shelfUrl)
    mounted = null
    await h.go('doc:letter')
    for (let i = 0; i < 40 && location.hash !== '#/today'; i++) await new Promise((r) => setTimeout(r, 50))
    root.querySelector<HTMLButtonElement>('#v84back')?.click()
    for (let i = 0; i < 40 && mountedShelf() !== current; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted).toEqual({ view: 'shelf', shelf: current })

    handle?.destroy()
    root.remove()
    mounted = null
    location.hash = `#/library/shelf/${encodeURIComponent(current)}`
    start({ domains })
    for (let i = 0; i < 40 && mountedShelf() !== current; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted).toEqual({ view: 'shelf', shelf: current })

    handle?.destroy()
    root.remove()
    mounted = null
    location.hash = `#/library/shelf/${encodeURIComponent(previous)}`
    start({ domains })
    for (let i = 0; i < 40 && mountedShelf() !== previous; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted).toEqual({ view: 'shelf', shelf: previous })
  })

  it('keeps the empty state when the library and the concepts are both empty', async () => {
    const h = start({ domains: mapSkeleton([], { domains: [] }) })
    await h.go('city')
    await settle()
    expect(root.querySelector('#mapside')?.textContent).toContain('星圖上還沒有區域')
    expect(root.textContent).not.toContain('已提煉')
  })
})
