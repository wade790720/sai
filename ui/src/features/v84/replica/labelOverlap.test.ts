/**
 * @vitest-environment happy-dom
 *
 * Region names on the star map keep one screen size at every zoom, so with many regions they collide.
 * No two shown names may overlap; a hidden name stays whole and its region still opens on click.
 */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { YouClaim } from '../../sai-home/self/claims'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter = (domains: ReplicaAdapter['domains'], you: YouClaim[] = []): ReplicaAdapter => ({
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains, links: [], unknowns: [], districts: null, setAutomation: async () => undefined, history: null,
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  openPanel: () => undefined, startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  you,
  together: null,
  timeline: { load: () => Promise.resolve([]), resolve: () => [], text: (key) => key, lang: () => 'zh-TW' },
})

const domains = (n: number): ReplicaAdapter['domains'] =>
  Array.from({ length: n }, (_, i) => ({ id: `d${i}`, label: `知識區域${i}`, count: 3 + ((i * 37) % 120), concepts: [] }))

// happy-dom has no layout. The map is 1440px wide while `visible`; a hidden map is 0px wide and its text measures
// 0x0, as in Chrome. happy-dom's ResizeObserver never fires, so the test fires it when the map becomes visible.
let visible = true
let resized: (() => void)[] = []

// happy-dom has no text layout. A name is 14px per character and 17px tall on screen, like .dl in replica.css,
// so in world units it is that divided by the zoom (the engine sets --ik = 1/zoom).
const FONT = 14
const LINE = 17
function textBox(this: SVGGraphicsElement) {
  if (!visible) return new DOMRect(0, 0, 0, 0)
  const ik = +((this.closest('svg') as SVGSVGElement | null)?.style.getPropertyValue('--ik') || 1)
  const w = [...(this.textContent ?? '')].length * FONT * ik
  const h = LINE * ik
  const x = +(this.getAttribute('x') ?? 0)
  const y = +(this.getAttribute('y') ?? 0)
  const anchor = this.getAttribute('text-anchor')
  return new DOMRect(anchor === 'end' ? x - w : anchor === 'middle' ? x - w / 2 : x, y - h / 2, w, h)
}

let root: HTMLElement
let handle: ReplicaHandle | null = null
let proto: { getBBox: unknown }
let realBBox: unknown

beforeEach(() => {
  visible = true
  resized = []
  vi.stubGlobal('ResizeObserver', class {
    constructor(cb: () => void) { resized.push(cb) }
    observe() {}
    disconnect() {}
  })
  location.hash = ''
  history.replaceState(null, '', '/')
  localStorage.clear()
  proto = Object.getPrototypeOf(document.createElementNS('http://www.w3.org/2000/svg', 'text'))
  realBBox = proto.getBBox
  proto.getBBox = textBox
})
afterEach(() => {
  vi.unstubAllGlobals()
  proto.getBBox = realBBox
  handle?.destroy()
  handle = null
  root?.remove()
})

async function start(n: number, you: YouClaim[] = []) {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  Object.defineProperty(root.querySelector('#map')!, 'clientWidth', { configurable: true, get: () => (visible ? 1440 : 0) })
  document.body.append(root)
  handle = startReplica(root, adapter(domains(n), you))
  await new Promise((r) => setTimeout(r, 30))
}

function regions() {
  const k = +/scale\(([-\d.e]+)\)/.exec(root.querySelector('#world')!.getAttribute('transform')!)![1]
  return Array.from(root.querySelectorAll<SVGGElement>('#map .dist')).map((g) => {
    const m = /translate\(([-\d.]+)[ ,]+([-\d.]+)\)/.exec(g.getAttribute('transform')!)!
    const label = g.querySelector<SVGGraphicsElement>('.dl')!
    const b = label.getBBox()
    const x = (+m[1] + b.x) * k
    const y = (+m[2] + b.y) * k
    const body = { x: +m[1] * k, y: +m[2] * k, r: +g.querySelector('.body')!.getAttribute('r')! * k }
    return { g, name: label.textContent, shown: !g.classList.contains('lhide'), body, l: x, t: y, r: x + b.width * k, b: y + b.height * k }
  })
}

function overlaps() {
  const all = regions()
  const shown = all.filter((x) => x.shown)
  const names = shown.flatMap((a, i) =>
    shown.slice(i + 1).filter((c) => a.l < c.r && c.l < a.r && a.t < c.b && c.t < a.b).map((c) => `${a.name} × ${c.name}`))
  // Another region's circle can paint over a name, so a shown name stays off every other circle too.
  // The selected region always shows its name; the others yield to it.
  const covered = shown.filter((a) => !a.g.matches('.foc')).flatMap((a) =>
    all.filter((c) => c.g !== a.g && Math.hypot(c.body.x - Math.max(a.l, Math.min(c.body.x, a.r)), c.body.y - Math.max(a.t, Math.min(c.body.y, a.b))) < c.body.r)
      .map((c) => `${a.name} under ${c.name}`))
  return [...names, ...covered]
}

describe('星圖區域名稱', () => {
  it.each([25, 60])('shows no name on top of another name or region with %i regions', async (n) => {
    await start(n)
    expect(overlaps()).toEqual([])
    expect(regions().filter((x) => x.shown).length).toBeGreaterThan(0)
  })

  it('shows no region name on top of a 你 node or its name with 100 claims present', async () => {
    const layers: YouClaim['layer'][] = ['self', 'goal', 'other']
    const you = Array.from({ length: 100 }, (_, i): YouClaim => ({ id: `ctx_${i}`, layer: layers[i % 3], text: `個人脈絡${i}`, status: i % 4 ? 'confirmed' : 'candidate', at: '2026-11-01T00:00:00Z' }))
    await start(25, you)
    expect(root.querySelectorAll('#map .dist.you')).toHaveLength(100)
    expect(overlaps()).toEqual([])
    expect(regions().filter((x) => x.shown && x.g.matches(':not(.you)')).length).toBeGreaterThan(0)
  })

  it.each([3, 5])('keeps every name when %i regions have room', async (n) => {
    await start(n)
    expect(regions().filter((x) => !x.shown).map((x) => x.name)).toEqual([])
  })

  it('keeps a hidden name whole, and selecting its region shows its name', async () => {
    await start(60)
    await handle!.go('city')
    const hidden = regions().find((x) => !x.shown)!
    expect(hidden.name).toMatch(/^知識區域\d+$/)
    expect(hidden.g.querySelector('title')?.textContent).toBe(hidden.name)
    hidden.g.querySelector('.body')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(root.querySelector('#mapside h2')?.textContent).toBe(hidden.name)
    expect(hidden.g.classList.contains('lhide')).toBe(false)
    expect(overlaps()).toEqual([])
  })

  it('names every region in a title, hidden or not', async () => {
    await start(60)
    expect(regions().map((x) => x.g.querySelector('title')?.textContent)).toEqual(regions().map((x) => x.name))
  })

  it('sorts the names again once a map measured while hidden becomes visible', async () => {
    visible = false
    await start(60)
    visible = true
    for (const cb of resized) cb()
    expect(regions().filter((x) => !x.shown).length).toBeGreaterThan(0)
    expect(overlaps()).toEqual([])
  })

  it('sorts the names again when a region is renamed', async () => {
    // With 15 regions a shown name, renamed very long, must not create overlaps after re-declutter.
    await start(15)
    const long = '很長的區域名稱'.repeat(6)
    const all = regions()
    const top = all.find((a) => a.shown && !a.g.matches('.foc') && all.some((c) => c.g !== a.g &&
      Math.hypot(c.body.x - Math.max(a.l, Math.min(c.body.x, a.l + long.length * FONT)), c.body.y - Math.max(a.t, Math.min(c.body.y, a.b))) < c.body.r))
      || all.find((a) => a.shown && !a.g.matches('.foc'))
    expect(top).toBeDefined()
    handle!.relabelDomain(`d${/\d+$/.exec(top!.name!)![0]}`, long)
    expect(top!.g.querySelector('title')?.textContent).toBe(long)
    expect(overlaps()).toEqual([])
  })
})
