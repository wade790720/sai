/**
 * @vitest-environment happy-dom
 *
 * The star map's 新進來源 marker shows how many sources wait to be activated, goes to 新進來源, and is gone at zero.
 */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { LibraryRoute, ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
  mock: false, dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains: [], links: [], unknowns: [], districts: null, setAutomation: async () => undefined, history: null,
  concept: () => undefined, threads: () => [], openChat: () => undefined, send: () => undefined, search: () => undefined,
  openPanel: () => undefined, startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null }) },
  self: { mount: () => undefined },
  you: [],
  together: null,
  timeline: { load: () => Promise.resolve([]), resolve: () => [], text: (key) => key, lang: () => 'zh-TW' },
  ...over,
})

const domains = (n: number): ReplicaAdapter['domains'] =>
  Array.from({ length: n }, (_, i) => ({ id: `d${i}`, label: `區域${i}`, count: 5 + i * 7, concepts: [] }))

let root: HTMLElement
let handle: ReplicaHandle | null = null
const library = (staged: () => number, mount: ReplicaAdapter['library']['mount'] = () => undefined) =>
  ({ mount, crumbs: () => [], palette: () => [], staged, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null }) })

function start(over: Partial<ReplicaAdapter> = {}) {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
  handle = startReplica(root, adapter(over))
  return handle
}
const settle = () => new Promise((r) => setTimeout(r, 30))
const marker = () => root.querySelector<SVGGElement>('#map .intake')

beforeEach(() => { location.hash = ''; history.replaceState(null, '', '/'); localStorage.clear() })
afterEach(() => { handle?.destroy(); handle = null; root?.remove() })

describe('星圖的新進來源', () => {
  it.each([false, true])('is absent when nothing is staged (mock %s)', async (mock) => {
    start({ mock, domains: domains(3), library: library(() => 0) })
    await settle()
    expect(marker()).toBeNull()
  })

  it.each([false, true])('shows the staged count with no mock box (mock %s)', async (mock) => {
    start({ mock, domains: domains(3), library: library(() => 7) })
    await settle()
    expect(marker()?.textContent).toContain('新進來源')
    expect(marker()?.textContent).toContain('7 份新來源')
    expect(marker()?.querySelector('.inum')?.textContent).toBe('7')
    expect(root.querySelector('#map .intake [data-mock], #map .intake.v84r-mockframe, #map [data-mock="新進來源"]')).toBeNull()
  })

  it('caps the number inside the circle at 99+', async () => {
    start({ library: library(() => 240) })
    await settle()
    expect(marker()?.querySelector('.inum')?.textContent).toBe('99+')
    expect(marker()?.textContent).toContain('240 份新來源')
  })

  it('opens 新進來源 when clicked', async () => {
    const mount = vi.fn<(el: HTMLElement, route: LibraryRoute) => void>()
    start({ domains: domains(2), library: library(() => 2, mount) })
    await settle()
    marker()!.querySelector('.ihit')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await new Promise((r) => setTimeout(r, 700))
    expect(mount).toHaveBeenCalled()
    expect(mount.mock.calls.at(-1)![1].view).toBe('intake')
    expect(root.querySelector('#doc')?.textContent ?? '').not.toContain('週回顧')
  })

  it('follows the count when the library changes, and disappears at zero', async () => {
    let n = 0
    const h = start({ library: library(() => n) })
    await settle()
    expect(marker()).toBeNull()
    n = 4
    h.redrawTimeline()
    expect(marker()?.textContent).toContain('4 份新來源')
    n = 5
    h.redrawTimeline()
    expect(root.querySelectorAll('#map .intake')).toHaveLength(1)
    expect(marker()?.textContent).toContain('5 份新來源')
    n = 0
    h.redrawTimeline()
    expect(marker()).toBeNull()
  })

  // The marker and domain labels are drawn at 1/k world units; domain circles are not.
  it.each([0.1, 0.18, 0.27, 0.5, 1, 2.6])('stays clear of 40 real domains at zoom %s', async (k) => {
    start({ domains: domains(40), library: library(() => 3) })
    await settle()
    const at = (g: Element) => {
      const m = /translate\(([-\d.]+)[ ,]+([-\d.]+)\)/.exec(g.getAttribute('transform') ?? '')!
      return { x: +m[1], y: +m[2] }
    }
    const a = at(marker()!)
    const hit = marker()!.querySelector('.ihit')!
    const num = (name: string) => +hit.getAttribute(name)!
    const box = { l: a.x + num('x') / k, r: a.x + (num('x') + num('width')) / k, t: a.y + num('y') / k, b: a.y + (num('y') + num('height')) / k }
    const hits = Array.from(root.querySelectorAll('#map .dist')).filter((g) => {
      const d = at(g)
      const r = +g.querySelector('.halo')!.getAttribute('r')!
      const label = +g.querySelector('.dl')!.getAttribute('x')! + (g.querySelector('.dl')!.textContent!.length * 14) / k
      return box.l < d.x + Math.max(r, label) && d.x - r < box.r && box.t < d.y + Math.max(r, 20 / k) && d.y - Math.max(r, 20 / k) < box.b
    })
    expect(hits).toHaveLength(0)
  })

  it('paints under the domains, so a click on a domain reaches the domain', async () => {
    start({ domains: domains(3), library: library(() => 3) })
    await settle()
    expect(root.querySelector('#gdist')!.firstElementChild).toBe(marker())
  })
})
