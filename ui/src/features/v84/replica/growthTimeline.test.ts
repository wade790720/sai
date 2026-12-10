/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

type Snap = NonNullable<ReplicaAdapter['history']>[number]
const dom = (id: string, n: number) => ({ id, source_count: n, concept_count: n })
const concept = (id: string) => ({ id: 'c' + id, label: id, n: 1 })
const domains = ['a', 'b', 'c'].map((id) => ({ id, label: id.toUpperCase(), count: 9, concepts: [concept(id)] }))
const HISTORY: Snap[] = [
  { date: '2026-10-01', domains: [dom('a', 2)], links: [] },
  { date: '2026-10-05', domains: [dom('a', 4), dom('b', 3)], links: [{ a: 'a', b: 'b', count: 1 }] },
  { date: '2026-11-08', domains: [dom('a', 9), dom('b', 9), dom('c', 9)], links: [{ a: 'a', b: 'b', count: 2 }] },
]

const adapter = (over: Partial<ReplicaAdapter>): ReplicaAdapter => ({
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains, links: [{ a: 'a', b: 'b', count: 2, since: '2026-10-05', concepts: [{ id: 'x', label: 'X' }] }], unknowns: [], districts: null, setAutomation: async () => undefined, history: HISTORY,
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  you: [],
  together: null,
  timeline: { load: () => Promise.resolve([]), resolve: () => [], text: (key) => key, lang: () => 'zh-TW' },
  ...over,
})

let root: HTMLElement
let handle: ReplicaHandle | null = null
function start(over: Partial<ReplicaAdapter> = {}) {
  if (!vi.isFakeTimers()) vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 10, 8, 12))
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
  handle = startReplica(root, adapter(over))
}
afterEach(() => { vi.useRealTimers(); handle?.destroy(); handle = null; root?.remove() })

const shown = () => Array.from(root.querySelectorAll<SVGElement>('#map .dist')).filter((g) => g.style.display !== 'none').length
const range = () => root.querySelector<HTMLInputElement>('#gtlRange')!
const drag = (i: number) => { range().value = String(i); range().dispatchEvent(new Event('input')) }
const label = () => root.querySelector('#gtlLab')?.textContent ?? ''

describe('star map timeline', () => {
  it('says so when the history could not be read', () => {
    start({ history: null })
    expect(root.querySelector('#gtl')?.textContent).toContain('讀不到每日紀錄')
    expect(root.querySelector('#gtlRange')).toBeNull()
  })

  it('shows no slider when only today is recorded and says when recording began', () => {
    start({ history: HISTORY.slice(2).map((h) => ({ ...h, date: '2026-11-08' })) })
    expect(root.querySelector('#gtlRange')).toBeNull()
    expect(root.querySelector('#gtl')?.textContent).toContain('從 11/8 開始記錄')
  })

  it('draws nothing on an empty map with no history', () => {
    start({ history: [], domains: [], links: [] })
    expect(root.querySelector('#gtl')).toBeNull()
  })

  it('starts at today and hides domains that did not exist yet while dragged back', () => {
    start()
    expect(shown()).toBe(3)
    expect(label()).toBe('今天 · 3 個區域 · 1 對區域共用概念')
    drag(0)
    expect(shown()).toBe(1)
    expect(label()).toContain('10/1 · 1 個區域 · 0 對區域共用概念')
    drag(1)
    expect(shown()).toBe(2)
    expect(label()).toContain('10/5 · 2 個區域 · 1 對區域共用概念')
    drag(2)
    expect(shown()).toBe(3)
    expect(root.querySelector('#map')?.classList.contains('tl')).toBe(false)
  })

  it('names what it counts, so a cross-region link with no shared concept does not read as zero links', async () => {
    const rel = { id: 'rel_ab', from: 'ca', to: 'cb', fromLabel: 'a', toLabel: 'b', fromRegion: 'a', toRegion: 'b', cross: true, confirmed: false, type: 'SUPPORTS', status: 'HYPOTHESIZED', notes: '', sources: [] }
    start({ links: [], conceptLinks: [rel], history: [{ date: '2026-10-01', domains: [dom('a', 1), dom('b', 1)], links: [] }] })
    await handle!.go('city')
    expect(root.querySelector('#mapside')?.textContent).toContain('跨區域的連結')
    expect(root.querySelector('#mapside')?.textContent).toContain('1 條，星圖上畫出 1 條')
    expect(label()).toBe('今天 · 3 個區域 · 0 對區域共用概念')
  })

  it('keeps a domain no snapshot ever recorded out of the rewound map and says why', () => {
    start({ domains: [...domains, { id: 'z', label: 'Z', count: 4, concepts: [concept('z')] }] })
    expect(shown()).toBe(4)
    drag(1)
    expect(shown()).toBe(2)
    expect(label()).toContain('未歸屬不在每日紀錄')
    expect(label()).toContain('大小是當天記錄的概念數')
    drag(2)
    expect(shown()).toBe(4)
    expect(label()).not.toContain('不在每日紀錄')
  })

  it('counts one step per day and adds today when the last snapshot is older', () => {
    start({ history: [HISTORY[0], { ...HISTORY[0], domains: [dom('a', 5)] }, HISTORY[1]] })
    expect(range().max).toBe('2')
    drag(1)
    expect(label()).toContain('10/5')
    drag(2)
    expect(label()).toBe('今天 · 3 個區域 · 1 對區域共用概念')
  })

  it('puts the live map back when the view leaves the star map', async () => {
    start()
    drag(0)
    expect(root.querySelector('#map')?.classList.contains('tl')).toBe(true)
    await handle!.go('district:r_0')
    expect(root.querySelector('#map')?.classList.contains('tl')).toBe(false)
    expect(shown()).toBe(3)
    expect(range().value).toBe('2')
    expect(root.querySelector('#mapside')?.textContent).toContain('9')
  })

  it('mutes the live label while playing', () => {
    vi.useFakeTimers()
    start()
    const play = root.querySelector<HTMLButtonElement>('#gtlPlay')!
    play.click()
    expect(root.querySelector('#gtlLab')?.getAttribute('aria-live')).toBe('off')
    play.click()
    expect(root.querySelector('#gtlLab')?.getAttribute('aria-live')).toBe('polite')
  })

  it('plays from the first snapshot to today and stops on the current day when asked', () => {
    vi.useFakeTimers()
    start()
    const play = root.querySelector<HTMLButtonElement>('#gtlPlay')!
    play.click()
    expect(label()).toContain('10/1')
    vi.advanceTimersByTime(700)
    expect(label()).toContain('10/5')
    play.click()
    vi.advanceTimersByTime(5000)
    expect(label()).toContain('10/5')
    play.click()
    vi.advanceTimersByTime(5000)
    expect(label()).toContain('今天')
    expect(play.textContent).toBe('播放')
  })
})
