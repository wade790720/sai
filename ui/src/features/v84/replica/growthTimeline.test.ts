/**
 * @vitest-environment happy-dom
 *
 * The star map's timeline replays stored daily snapshots only. Fewer than two snapshots means no slider.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

type Snap = NonNullable<ReplicaAdapter['history']>[number]
const dom = (id: string, n: number) => ({ id, source_count: n, concept_count: n })
const concept = (id: string) => ({ id: 'c' + id, label: id, n: 1 })
const domains = ['a', 'b', 'c'].map((id) => ({ id, label: id.toUpperCase(), count: 9, unit: '個概念', concepts: [concept(id)] }))
const HISTORY: Snap[] = [
  { date: '2026-10-01', domains: [dom('a', 2)], links: [] },
  { date: '2026-10-05', domains: [dom('a', 4), dom('b', 3)], links: [{ a: 'a', b: 'b', count: 1 }] },
  { date: '2026-11-08', domains: [dom('a', 9), dom('b', 9), dom('c', 9)], links: [{ a: 'a', b: 'b', count: 2 }] },
]

const adapter = (over: Partial<ReplicaAdapter>): ReplicaAdapter => ({
  mock: false, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains, links: [{ a: 'a', b: 'b', count: 2, since: '2026-10-05', concepts: [{ id: 'x', label: 'X' }] }], unknowns: [], history: HISTORY,
  concept: () => undefined, threads: () => [], openChat: () => undefined, send: () => undefined, search: () => undefined,
  openPanel: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], domainShelf: () => null, palette: () => [], staged: () => 0 },
  ...over,
})

let root: HTMLElement
let handle: ReplicaHandle | null = null
function start(over: Partial<ReplicaAdapter> = {}) {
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

  it('shows no slider for one snapshot and says when recording began', () => {
    start({ history: HISTORY.slice(0, 1) })
    expect(root.querySelector('#gtlRange')).toBeNull()
    expect(root.querySelector('#gtl')?.textContent).toContain('從 10/1 開始記錄')
  })

  it('draws nothing on an empty map with no history', () => {
    start({ history: [], domains: [], links: [] })
    expect(root.querySelector('#gtl')).toBeNull()
  })

  it('starts at today and hides domains that did not exist yet while dragged back', () => {
    start()
    expect(shown()).toBe(3)
    expect(label()).toBe('今天 · 3 個領域 · 1 條連結')
    drag(0)
    expect(shown()).toBe(1)
    expect(label()).toBe('10/1 · 1 個領域 · 0 條連結')
    drag(1)
    expect(shown()).toBe(2)
    expect(label()).toBe('10/5 · 2 個領域 · 1 條連結')
    drag(2)
    expect(shown()).toBe(3)
    expect(root.querySelector('#map')?.classList.contains('tl')).toBe(false)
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
