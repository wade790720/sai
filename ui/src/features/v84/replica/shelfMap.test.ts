/**
 * @vitest-environment happy-dom
 *
 * The star map draws shelf domains when the library has sources and no distilled concepts yet.
 */
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { LibraryTree } from '../../sai-home/knowledge/library/model'
import { mapSkeleton } from '../library/model'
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
      domain: 'Sai', code: 10, count: 23,
      topics: [
        { topic: '商業策略', count: 3, code: 11 },
        { topic: '檢索', count: 2, code: 12 },
        { topic: '整體架構', count: 8, code: 13 },
        { topic: '開發流程', count: 8, code: 14 },
        { topic: '開發工具', count: 2, code: 15 },
      ],
      direct_sources: [{ id: 'loose', title: '不該成為節點', code: '10.01' }],
    },
    { domain: '未分類', code: null, count: 1, topics: [{ topic: '雜', count: 1 }] },
  ],
}

let root: HTMLElement
let handle: ReplicaHandle | null = null
let mounted: { view: string; shelf: string | null } | null = null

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

  it('lists each topic with its source count and 還沒提煉, then opens that topic source list', async () => {
    const h = start({ domains: mapSkeleton([], saiTree) })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    for (const [name, count] of [['商業策略', '3'], ['檢索', '2'], ['整體架構', '8'], ['開發流程', '8'], ['開發工具', '2']] as const) {
      expect(side).toContain(name)
      expect(side).toContain(`${count} 份來源`)
    }
    expect(side.match(/還沒提煉/g)?.length).toBe(5)
    expect(side).not.toContain('不該成為節點')
    const row = Array.from(root.querySelectorAll('#mapside [data-t]')).find((el) => el.textContent?.includes('檢索'))
    expect(row).toBeTruthy()
    ;(row as HTMLElement).click()
    await settle()
    expect(mounted).toEqual({ view: 'shelf', shelf: '12' })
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

  it('keeps the empty state when the library and the concepts are both empty', async () => {
    const h = start({ domains: mapSkeleton([], { domains: [] }) })
    await h.go('city')
    await settle()
    expect(root.querySelector('#mapside')?.textContent).toContain('星圖上還沒有區域')
    expect(root.textContent).not.toContain('還沒提煉')
  })
})
