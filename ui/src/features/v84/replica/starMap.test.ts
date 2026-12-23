/** @vitest-environment happy-dom */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { LibraryTree } from '../../sai-home/knowledge/library/model'
import { mapSkeleton } from '../library/model'
import { aggregateDomainStock } from './domainStock'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'
import { zhText } from './zhText.testing'
import type { WeeklyReview } from '../../../lib/runtimeApi'

const emptyWeek: WeeklyReview = {
  week: { start: '2026-11-02', end: '2026-11-08' },
  numbers: { changes: 0, changes_by_kind: {}, empty: true },
  evidence: [],
  latest_ended_week: null,
  summary: null,
}

const saiTree: LibraryTree = {
  regions: [{ region: { id: 'dom_sai', name: 'Sai' }, count: 23, sourceIds: [], refined: { done: 0, total: 23 } }],
  unplaced: { count: 1, sourceIds: ['loose'], refined: { done: 0, total: 1 } },
}

let root: HTMLElement
let handle: ReplicaHandle | null = null
let mounted: { view: string; shelf: string | null; refined?: string | null } | null = null
/** Read through a function so a prior `mounted = null` does not narrow `.shelf` to never. */
const mountedShelf = () => (mounted ? mounted.shelf : null)

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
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
    concept: () => undefined,
  newChat: () => undefined,
  openChat: () => undefined,
  send: () => undefined,
  search: () => undefined,
  startTour: () => undefined,
  onView: () => undefined,
  onTheme: () => undefined,
  weekly: { load: () => Promise.resolve(emptyWeek), write: () => Promise.reject(new Error('no model')) },
  library: {
    mount: (_el, route) => { mounted = route.view === 'refined' ? { view: route.view, shelf: route.shelf, refined: route.refined } : { view: route.view, shelf: route.shelf } },
    crumbs: () => [],
    staged: () => 0,
    proposals: () => 0,
    reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }),
  },
  self: { mount: () => undefined },
  you: [],
  timeline: { resolve: () => [] },
  together: null,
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

describe('Library regions on the star map', () => {
  it('draws each region with the Library source count, then 未歸屬, and hides the empty state', async () => {
    const h = start({ domains: mapSkeleton([], saiTree, null, '未歸屬') })
    await h.go('city')
    await settle()
    const labels = Array.from(root.querySelectorAll('#map .dl')).map((el) => el.textContent)
    expect(labels).toEqual(['Sai', '未歸屬'])
    expect(root.querySelector('#map .dsub')?.textContent).toBe('23 份來源')
    const text = root.textContent ?? ''
    expect(text).not.toContain('這裡還沒有知識')
    expect(text).not.toContain('星圖上還沒有區域')
  })

  it('draws one node for a region the index and the Library share by id, and keeps the other concept region', async () => {
    const h = start({
      domains: mapSkeleton([
        { id: 'dom_sai', label: 'Sai', count: 1, concepts: [{ id: 'c1', label: '另一概念', n: 1, alsoIn: [] }] },
        { id: 'dom-other', label: '另一區域', count: 1, concepts: [{ id: 'c2', label: '一個概念', n: 2, alsoIn: [] }] },
      ], saiTree, null, '未歸屬'),
    })
    await h.go('city')
    await settle()
    const labels = Array.from(root.querySelectorAll('#map .dl')).map((el) => el.textContent)
    expect(labels.filter((l) => l === 'Sai')).toHaveLength(1)
    expect(labels).toContain('另一區域')
    const sai = Array.from(root.querySelectorAll('#map .dist')).find((el) => el.querySelector('.dl')?.textContent === 'Sai')
    expect(sai?.querySelector('.dsub')?.textContent).toBe('23 份來源')
  })

  it('shows governed stock on the district, not the topic list or the shelf total', async () => {
    const h = start({
      domains: [{
        id: 'dom-sai',
        label: 'Sai',
        count: 23,
        confirmedConcepts: 1,
        evidencedClaims: 1,
        confirmedClaims: 2,
        candidateClaims: 1,
        uniqueSources: 2,
        concepts: [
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
        { id: 'a', status: 'confirmed', support_count: 1, review: 'disputed', counter_count: 4, region_ids: ['dom-sai'] },
        {
          id: 'b',
          status: 'confirmed',
          support_count: 0,
          review: 'disputed',
          quote_only_count: 2,
          region_ids: ['dom-sai'],
          support: [{ counted: 'quote_only', support_label: 'UNCHECKED', quote_check: { label: 'SUPPORTED' } }],
        },
        { id: 'c', status: 'confirmed', support_count: 1, review: 'none', region_ids: ['dom-sai'] },
        { id: 'd', status: 'candidate', support_count: 1, review: 'disputed', region_ids: ['dom-sai'] },
      ],
      sources: [{ id: 's1', domain: 'Sai' }],
    })
    expect(stock.disputedClaims).toBe(1)
    const h = start({
      domains: [{
        ...domain,
        count: 1,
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
    const h = start({ domains: mapSkeleton([], saiTree, null, '未歸屬') })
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
        confirmedConcepts: 0,
        evidencedClaims: 0,
        confirmedClaims: 0,
        candidateClaims: 0,
        uniqueSources: 0,
        concepts: [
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

  it('opens a region page from its address, after a reload and after going back', async () => {
    const domains = mapSkeleton([{ id: 'dom_sai', label: 'Sai', count: 1, concepts: [] }], saiTree, null, '未歸屬')
    location.hash = '#/library/shelf/dom_sai'
    const h = start({ domains })
    for (let i = 0; i < 40 && mountedShelf() !== 'dom_sai'; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted).toEqual({ view: 'shelf', shelf: 'dom_sai' })
    mounted = null
    await h.go('doc:letter')
    for (let i = 0; i < 40 && location.hash !== '#/today'; i++) await new Promise((r) => setTimeout(r, 50))
    root.querySelector<HTMLButtonElement>('#v84back')?.click()
    for (let i = 0; i < 40 && mountedShelf() !== 'dom_sai'; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted).toEqual({ view: 'shelf', shelf: 'dom_sai' })
  })

  it('offers 整理檔案庫 on the 未歸屬 panel when no suggestion waits, and it opens the organise screen', async () => {
    const h = start({ domains: mapSkeleton([], saiTree, null, '未歸屬') })
    await h.go('district:r_1')
    await settle()
    expect(root.querySelector('#mapside h2')?.textContent).toBe('未歸屬')
    const action = root.querySelector<HTMLElement>('#mapside [data-go="doc:reorg"]')
    expect(action?.textContent).toBe('整理檔案庫→')
    action?.click()
    for (let i = 0; i < 40 && mounted?.view !== 'reorg'; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted).toEqual({ view: 'reorg', shelf: null })
  })

  it('has no 整理檔案庫 on 未歸屬 while a suggestion waits, nor on a region panel', async () => {
    let waiting = 1
    const h = start({ domains: mapSkeleton([], saiTree, null, '未歸屬'), library: { ...adapter().library, proposals: () => waiting } })
    await h.go('district:r_1')
    await settle()
    expect(root.querySelector('#mapside h2')?.textContent).toBe('未歸屬')
    expect(root.querySelector('#mapside [data-go="shelf:unplaced"]')).toBeTruthy()
    expect(root.querySelector('#mapside [data-go="doc:reorg"]')).toBeNull()
    waiting = 0
    h.redrawTimeline()
    expect(root.querySelector('#mapside [data-go="doc:reorg"]')).toBeTruthy()
    await h.go('district:r_0')
    await settle()
    expect(root.querySelector('#mapside h2')?.textContent).toBe('Sai')
    expect(root.querySelector('#mapside [data-go="doc:reorg"]')).toBeNull()
  })

  it('keeps the empty state when the library and the concepts are both empty', async () => {
    const h = start({ domains: mapSkeleton([], { regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, [], '未歸屬') })
    await h.go('city')
    await settle()
    expect(root.querySelector('#mapside')?.textContent).toContain('星圖上還沒有區域')
    expect(root.textContent).not.toContain('已提煉')
  })
})

describe('concepts, refined documents and links on the star map', () => {
  const two: ReplicaAdapter['domains'] = [
    { id: 'dom_a', label: '甲區', count: 2, sources: 4, toRefine: 1, libraryKey: 'dom_a', concepts: [
      { kind: 'concept', id: 'c1', label: '損失趨避', n: 3, alsoIn: ['乙區'] },
      { kind: 'concept', id: 'c2', label: '錨定', n: 1, alsoIn: [] },
      { kind: 'refined', id: 'ref_1', label: '行為經濟學筆記', stale: true },
    ] },
    { id: 'dom_b', label: '乙區', count: 2, sources: 2, toRefine: 0, libraryKey: 'dom_b', concepts: [
      { kind: 'concept', id: 'c3', label: '犯錯後搶回', n: 2, alsoIn: [] },
      { kind: 'concept', id: 'c1', label: '損失趨避', n: 3, alsoIn: ['甲區'] },
    ] },
  ]
  const link = (id: string, from: string, to: string, over: Partial<NonNullable<ReplicaAdapter['conceptLinks']>[number]> = {}) => ({
    id, from, to, fromLabel: from, toLabel: to, fromRegion: from === 'c3' ? 'dom_b' : 'dom_a', toRegion: to === 'c3' ? 'dom_b' : 'dom_a',
    cross: (from === 'c3') !== (to === 'c3'), confirmed: false, type: 'SUPPORTS', status: 'HYPOTHESIZED', notes: '', sources: [], ...over,
  })
  const links = [
    link('rel_x', 'c3', 'c1', { fromLabel: '犯錯後搶回', toLabel: '損失趨避', notes: '兩者都在說怕輸', sources: [{ label: '棋譜一', go: 'src:s1' }] }),
    link('rel_ok', 'c1', 'c2', { confirmed: true, type: 'RELATED_TO', status: 'SUPPORTED' }),
  ]
  const until = async (ok: () => boolean) => { for (let i = 0; i < 40 && !ok(); i++) await new Promise((r) => setTimeout(r, 50)) }

  it('draws a cross-region hypothesis dashed and a confirmed link solid', async () => {
    const h = start({ domains: two, conceptLinks: links })
    await h.go('city')
    await settle()
    const cross = root.querySelector('#map .clink[data-k="rel_x"]')
    const ok = root.querySelector('#map .clink[data-k="rel_ok"]')
    expect(cross?.classList.contains('x')).toBe(true)
    expect(cross?.classList.contains('hyp')).toBe(true)
    expect(ok?.classList.contains('x')).toBe(false)
    expect(ok?.classList.contains('hyp')).toBe(false)
    expect(cross?.querySelector('.kl')?.getAttribute('d')).toMatch(/^M.+L.+/)
    expect(root.querySelector('#mapside')?.textContent).toContain('跨區域的連結')
    expect(root.querySelector('#mapside')?.textContent).toContain('1 條，星圖上畫出 1 條')
  })

  it('draws a concept in each region it is placed in, and says where else it is', async () => {
    const h = start({ domains: two })
    await h.go('district:dom_b')
    await settle()
    const copies = Array.from(root.querySelectorAll('#map .top')).filter((el) => el.querySelector('.tlb')?.textContent?.startsWith('損失趨避'))
    expect(copies).toHaveLength(2)
    expect(copies.map((el) => el.querySelector('.tlb')?.textContent)).toEqual(['損失趨避 · 3 · 也在 乙區', '損失趨避 · 3 · 也在 甲區'])
    expect(root.querySelector('#ladder')?.textContent).toContain('乙區')
  })

  it('shows a link type, status and basis, and a rejection removes it through the review path', async () => {
    const rejected: string[] = []
    const h = start({ domains: two, conceptLinks: links, rejectLink: async (id) => { rejected.push(id) } })
    await h.go('city')
    await settle()
    root.querySelector<SVGElement>('#map .clink[data-k="rel_x"] .khit')?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('犯錯後搶回 → 損失趨避')
    expect(side).toContain('支持 · 假設 · 跨區域')
    expect(side).toContain('兩者都在說怕輸')
    expect(side).toContain('棋譜一')
    root.querySelector<HTMLButtonElement>('#mapside [data-kreject]')?.click()
    await until(() => !root.querySelector('#map .clink[data-k="rel_x"]'))
    expect(rejected).toEqual(['rel_x'])
    expect(root.querySelector('#map .clink[data-k="rel_x"]')).toBeNull()
    expect(root.querySelector('#mapside')?.textContent).not.toContain('犯錯後搶回 → 損失趨避')
  })

  it('opens the region when its label is clicked across a link line, and the line elsewhere opens the link', async () => {
    const h = start({ domains: two, conceptLinks: links })
    await h.go('city')
    await settle()
    const label = Array.from(root.querySelectorAll<SVGTextElement>('#map .dist .dl')).find((el) => el.textContent === '甲區')!
    // happy-dom has no layout: the label's text box sits at 100..160 x 40..60 on screen.
    label.getBoundingClientRect = () => new DOMRect(100, 40, 60, 20)
    const line = root.querySelector<SVGElement>('#map .clink[data-k="rel_x"] .khit')!
    line.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 130, clientY: 50 }))
    await settle()
    expect(root.querySelector('#mapside h2')?.textContent).toBe('甲區')
    line.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 300, clientY: 50 }))
    await settle()
    expect(root.querySelector('#mapside h2')?.textContent).toBe('犯錯後搶回 → 損失趨避')
  })

  it('leaves a region view as it is when the click lands inside the region name', async () => {
    const h = start({ domains: mapSkeleton([], saiTree, null, '未歸屬') })
    await h.go('district:r_0')
    await settle()
    const label = Array.from(root.querySelectorAll<SVGTextElement>('#map .dist .dl')).find((el) => el.textContent === 'Sai')!
    label.getBoundingClientRect = () => new DOMRect(100, 40, 60, 20)
    root.querySelector('#map')!.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 130, clientY: 50 }))
    for (let i = 0; i < 10 && !mounted; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted).toBeNull()
    expect(root.querySelector('#stage')?.classList.contains('lv-district')).toBe(true)
  })

  it('stays in the region when a document or concept hit under the centre name is clicked', async () => {
    const h = start({ domains: two })
    await h.go('district:dom_a')
    await settle()
    const label = Array.from(root.querySelectorAll<SVGTextElement>('#map .dist.foc .dl')).find((el) => el.textContent === '甲區')!
    // happy-dom has no layout: the centre name's text box sits at 100..160 x 40..60 on screen.
    label.getBoundingClientRect = () => new DOMRect(100, 40, 60, 20)
    const docHit = root.querySelector<SVGElement>('#map .dist.foc .top[data-t="rf_ref_1"] .hit')!
    const conceptHit = root.querySelector<SVGElement>('#map .dist.foc .top[data-t="rc_c1"] .hit')!
    docHit.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 130, clientY: 50 }))
    await settle()
    expect(mounted).toBeNull()
    expect(root.querySelector('#stage')?.classList.contains('lv-district')).toBe(true)
    conceptHit.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 140, clientY: 48 }))
    await settle()
    expect(root.querySelector('#stage')?.classList.contains('lv-topic')).toBe(false)
    expect(root.querySelector('#stage')?.classList.contains('lv-district')).toBe(true)
    docHit.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 300, clientY: 50 }))
    await until(() => mounted?.view === 'refined')
    expect(mounted?.refined).toBe('ref_1')
    await h.go('district:dom_a')
    await settle()
    root.querySelector<SVGElement>('#map .dist.foc .top[data-t="rc_c2"] .hit')!
      .dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 300, clientY: 80 }))
    await until(() => root.querySelector('#stage')?.classList.contains('lv-topic') === true)
    expect(root.querySelector('#stage')?.classList.contains('lv-topic')).toBe(true)
  })

  it('the wheel over the centre name opens nothing, and beside it opens the document under the pointer', async () => {
    const h = start({ domains: two })
    await h.go('district:dom_a')
    await settle()
    const label = Array.from(root.querySelectorAll<SVGTextElement>('#map .dist.foc .dl')).find((el) => el.textContent === '甲區')!
    label.getBoundingClientRect = () => new DOMRect(100, 40, 60, 20)
    const docHit = root.querySelector<SVGElement>('#map .dist.foc .top[data-t="rf_ref_1"] .hit')!
    const wheel = (el: Element, clientX: number) => el.dispatchEvent(Object.assign(new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: -100 }), { clientX, clientY: 50 }))
    wheel(docHit, 130)
    wheel(root.querySelector('#map')!, 130)
    for (let i = 0; i < 20 && !mounted; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted).toBeNull()
    expect(root.querySelector('#stage')?.classList.contains('lv-district')).toBe(true)
    wheel(docHit, 300)
    await until(() => mounted?.view === 'refined')
    expect(mounted?.refined).toBe('ref_1')
  })

  it.each([[3, 10, true], [0.5, 4, false]])('the outline of the centre name is measured in screen pixels: at scale %s a click %s px beside it stays: %s', async (scale, beside, stays) => {
    const h = start({ domains: two })
    await h.go('district:dom_a')
    await settle()
    const label = Array.from(root.querySelectorAll<SVGTextElement>('#map .dist.foc .dl')).find((el) => el.textContent === '甲區')!
    label.getBoundingClientRect = () => new DOMRect(100, 40, 60, 20)
    label.style.strokeWidth = '4px'
    label.getScreenCTM = () => ({ a: scale }) as DOMMatrix
    root.querySelector('#map .dist.foc .top[data-t="rf_ref_1"] .hit')!.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 160 + beside, clientY: 50 }))
    for (let i = 0; i < 20 && !mounted; i++) await new Promise((r) => setTimeout(r, 50))
    expect(mounted === null).toBe(stays)
  })

  it('opens a link by its route from another page, selected with its rejection', async () => {
    const h = start({ domains: two, conceptLinks: links })
    await h.go('doc:letter')
    await settle()
    await h.go('link:rel_x')
    await settle()
    expect(root.querySelector('#mapside h2')?.textContent).toBe('犯錯後搶回 → 損失趨避')
    expect(root.querySelector('#mapside [data-kreject]')?.textContent).toBe('不對')
    expect(root.querySelector('#mapside [data-kconfirm]')?.textContent).toBe('對')
    await h.go('link:rel_ok')
    await settle()
    expect(root.querySelector('#mapside')?.textContent).toContain('你已確認')
    expect(root.querySelector('#mapside [data-kreject]')).toBeNull()
  })

  it('keeps the link and says so when the rejection fails; a confirmed link offers no rejection', async () => {
    const h = start({ domains: two, conceptLinks: links, rejectLink: () => Promise.reject(new Error('409')) })
    await h.go('district:dom_a')
    await settle()
    root.querySelector<HTMLElement>('#mapside [data-k="rel_x"]')?.click()
    await settle()
    root.querySelector<HTMLButtonElement>('#mapside [data-kreject]')?.click()
    await until(() => (root.querySelector('#mapside')?.textContent ?? '').includes('沒有完成'))
    expect(root.querySelector('#map .clink[data-k="rel_x"]')).toBeTruthy()
    root.querySelector<HTMLElement>('#mapside [data-kclose]')?.click()
    await settle()
    root.querySelector<HTMLElement>('#mapside [data-k="rel_ok"]')?.click()
    await settle()
    expect(root.querySelector('#mapside')?.textContent).toContain('你已確認')
    expect(root.querySelector('#mapside [data-kreject]')).toBeNull()
  })

  it('opens a refined document from its node, and the shelf link goes to the Library region', async () => {
    const h = start({ domains: two })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('4 份來源')
    expect(side).toContain('行為經濟學筆記 過時')
    root.querySelector<HTMLElement>('#mapside [data-go="shelf:dom_a"]')?.click()
    await until(() => mountedShelf() === 'dom_a')
    expect(mounted).toEqual({ view: 'shelf', shelf: 'dom_a' })
    await h.go('district:r_0')
    await settle()
    root.querySelector<HTMLElement>('#mapside [data-t="rf_ref_1"]')?.click()
    await until(() => mounted?.view === 'refined')
    expect(mounted).toEqual({ view: 'refined', shelf: 'dom_a', refined: 'ref_1' })
  })

  it('lists every link of a busy region behind 全部 N 條, and the 13th can be opened and rejected', async () => {
    const many: ReplicaAdapter['domains'] = [{ id: 'dom_a', label: '甲區', count: 15, sources: 1, toRefine: 0, libraryKey: 'dom_a', concepts: [
      { kind: 'concept', id: 'hub', label: '中心', n: 9, alsoIn: [] },
      ...Array.from({ length: 5 }, (_, i) => ({ kind: 'concept' as const, id: `e${i}`, label: `端點${i}`, n: 1, alsoIn: [] })),
    ] }]
    const busy = Array.from({ length: 14 }, (_, i) => ({
      id: `rel_${i}`, from: 'hub', to: `e${i}`, fromLabel: '中心', toLabel: `端點${i}`, fromRegion: 'dom_a', toRegion: 'dom_a',
      cross: false, confirmed: false, type: 'SUPPORTS', status: 'HYPOTHESIZED', notes: `第 ${i} 條的理由`, sources: [],
    }))
    const rejected: string[] = []
    const h = start({ domains: many, conceptLinks: busy, rejectLink: async (id) => { rejected.push(id) } })
    await h.go('district:dom_a')
    await settle()
    expect(root.querySelectorAll('#mapside [data-k]')).toHaveLength(12)
    expect(root.querySelector('#mapside')?.textContent).toContain('14 條，星圖上畫出 5 條')
    root.querySelector<HTMLElement>('#mapside [data-kmore]')?.click()
    await settle()
    expect(root.querySelectorAll('#mapside [data-k]')).toHaveLength(14)
    root.querySelector<HTMLElement>('#mapside [data-k="rel_12"]')?.click()
    await settle()
    expect(root.querySelector('#mapside')?.textContent).toContain('第 12 條的理由')
    root.querySelector<HTMLButtonElement>('#mapside [data-kreject]')?.click()
    await until(() => rejected.length > 0)
    expect(rejected).toEqual(['rel_12'])
  })

  it('gives the plain concept key to the copy in its home region', async () => {
    const h = start({ domains: [
      { id: 'dom_a', label: '甲區', count: 1, concepts: [{ kind: 'concept', id: 'c1', label: '損失趨避', n: 3, alsoIn: ['乙區'] }] },
      { id: 'dom_b', label: '乙區', count: 1, concepts: [{ kind: 'concept', id: 'c1', label: '損失趨避', n: 3, alsoIn: ['甲區'], home: true }] },
    ] })
    await h.go('city')
    await settle()
    expect(root.querySelector('#map .dist[data-id="r_1"] .top')?.getAttribute('data-t')).toBe('rc_c1')
    expect(root.querySelector('#map .dist[data-id="r_0"] .top')?.getAttribute('data-t')).toBe('rc_c1~dom_a')
  })

  it('gives the plain concept key to the concept when a refined node in an earlier region has the same id', async () => {
    const h = start({ domains: [
      { id: 'dom_a', label: '甲區', count: 1, concepts: [{ kind: 'refined', id: 'c1', label: '筆記', stale: false }] },
      { id: 'dom_b', label: '乙區', count: 1, concepts: [{ kind: 'concept', id: 'c1', label: '損失趨避', n: 3 }] },
    ] })
    await h.go('city')
    await settle()
    expect(root.querySelector('#map .dist[data-id="r_1"] .top')?.getAttribute('data-t')).toBe('rc_c1')
  })
})
