/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter = (domains: ReplicaAdapter['domains'], unknowns: ReplicaAdapter['unknowns'] = [], staged = () => 0): ReplicaAdapter => ({
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains, links: [], unknowns, districts: null,
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], staged, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  timeline: { resolve: () => [] },
  together: null,
})

const domains = (n: number): ReplicaAdapter['domains'] =>
  Array.from({ length: n }, (_, i) => ({ id: `d${i}`, label: `知識區域${i}`, count: 3 + ((i * 37) % 120), concepts: [] }))

// happy-dom has no layout. The map is 1440px wide while `visible`; a hidden map is 0px wide and its text measures
// 0x0, as in Chrome. happy-dom's ResizeObserver never fires, so the test fires it when the map becomes visible.
let visible = true
let width = 1440
let height = 0
let resized: (() => void)[] = []

// happy-dom has no text layout.
const FONT = 14
const LINE = 17
function textBox(this: SVGGraphicsElement) {
  if (!visible) return new DOMRect(0, 0, 0, 0)
  const ik = +((this.closest('svg') as SVGSVGElement | null)?.style.getPropertyValue('--ik') || 1)
  const w = [...(this.textContent ?? '')].length * FONT * ik
  const h = LINE * ik
  const x = +(this.getAttribute('x') ?? 0)
  const y = +(this.getAttribute('y') ?? 0)
  // replica.css centers .cap captions.
  const anchor = this.getAttribute('text-anchor') ?? (this.classList.contains('cap') ? 'middle' : null)
  return new DOMRect(anchor === 'end' ? x - w : anchor === 'middle' ? x - w / 2 : x, y - h / 2, w, h)
}

let root: HTMLElement
let handle: ReplicaHandle | null = null
let proto: { getBBox: unknown }
let realBBox: unknown

beforeEach(() => {
  visible = true
  width = 1440
  height = 0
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

async function start(n: number, unknowns: ReplicaAdapter['unknowns'] = [], staged?: () => number) {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  Object.defineProperty(root.querySelector('#map')!, 'clientWidth', { configurable: true, get: () => (visible ? width : 0) })
  Object.defineProperty(root.querySelector('#map')!, 'clientHeight', { configurable: true, get: () => height })
  document.body.append(root)
  handle = startReplica(root, adapter(domains(n), unknowns, staged))
  await new Promise((r) => setTimeout(r, 30))
}

function regions() {
  const k = +/scale\(([-\d.e]+)\)/.exec(root.querySelector('#world')!.getAttribute('transform')!)![1]
  return Array.from(root.querySelectorAll<SVGGElement>('#map .dist')).map((g) => {
    const m = /translate\(([-\d.]+)[ ,]+([-\d.]+)\)/.exec(g.getAttribute('transform')!)!
    const label = g.querySelector<SVGGraphicsElement>('.dl')!
    const b = label.getBBox()
    const x = (+m[1] + b.x) * k
    // replica.css draws a region name 8px above its y, at every zoom. happy-dom applies no CSS, so the lift is added here.
    const y = (+m[2] + b.y) * k + 4 * k - 8
    const body = { x: +m[1] * k, y: +m[2] * k, r: +g.querySelector('.body')!.getAttribute('r')! * k }
    return { g, name: label.textContent, shown: !g.classList.contains('lhide'), body, l: x, t: y, r: x + b.width * k, b: y + b.height * k }
  })
}

function overlaps() {
  const all = regions()
  const { k } = camera()
  const sai = { name: 'Sai', body: { x: 0, y: 0, r: 80 * k } }
  const shown = all.filter((x) => x.shown)
  const names = shown.flatMap((a, i) =>
    shown.slice(i + 1).filter((c) => a.l < c.r && c.l < a.r && a.t < c.b && c.t < a.b).map((c) => `${a.name} × ${c.name}`))
  const covered = shown.filter((a) => !a.g.matches('.foc')).flatMap((a) =>
    [...all, sai].filter((c) => !('g' in c) || c.g !== a.g).filter((c) => Math.hypot(c.body.x - Math.max(a.l, Math.min(c.body.x, a.r)), c.body.y - Math.max(a.t, Math.min(c.body.y, a.b))) < c.body.r)
      .map((c) => `${a.name} under ${c.name}`))
  return [...names, ...covered]
}

const ask = (n: number): ReplicaAdapter['unknowns'] =>
  Array.from({ length: n }, (_, i) => ({ id: `u${i}`, question: `我該怎麼把第${i}件事做好？`, near: `d${i * 7}`, asked: 1 }))

function camera() {
  const t = root.querySelector('#world')!.getAttribute('transform')!
  const [, x, y, k] = /translate\(([-\d.e]+)[ ,]+([-\d.e]+)\) scale\(([-\d.e]+)\)/.exec(t)!
  const [, cx, cy] = /translate\(([-\d.e]+)[ ,]+([-\d.e]+)\)$/.exec(t)!
  return { half: +x, halfY: +y, k: +k, camX: -cx, camY: -cy }
}

function unknowns() {
  const { half, halfY, k, camX, camY } = camera()
  const names = regions().filter((x) => x.shown)
  return Array.from(root.querySelectorAll<SVGGElement>('#map .neb')).map((g) => {
    const [, x, y] = /translate\(([-\d.]+) ([-\d.]+)\)/.exec(g.getAttribute('transform')!)!.map(Number)
    const reach = (r: number) => names.some((a) => Math.hypot(x * k - Math.max(a.l, Math.min(x * k, a.r)), y * k - Math.max(a.t, Math.min(y * k, a.b))) < r * k)
    const ring = Math.max(28, 14 / k) * k
    const sx = half + (x - camX) * k
    const sy = halfY + (y - camY) * k
    return { hidden: g.classList.contains('lhide'), quiet: g.classList.contains('quiet'), glow: reach(80 * 1.12), ring: reach(ring / k), inFrame: sx - ring >= 0 && sx + ring <= width && sy - ring >= 0 && sy + ring <= 2 * halfY }
  })
}

const hits = (a: DOMRect, b: { l: number; t: number; r: number; b: number }) => a.left < b.r && b.l < a.right && a.top < b.b && b.t < a.bottom

// The stage and the controls that lie over the map, in window pixels. The map view is still 4% larger than its place, as while a level change ends.
function overMap(composer: [number, number, number, number]) {
  const rect = (sel: string, r: () => DOMRect) => { root.querySelector(sel)!.getBoundingClientRect = r }
  Object.defineProperty(root.querySelector('#map')!, 'clientHeight', { configurable: true, get: () => 700 })
  rect('#stage', () => new DOMRect(268, 52, width, 700))
  rect('#map', () => new DOMRect(268 - width * .02, 52 - 700 * .018, width * 1.04, 700 * 1.04))
  rect('.cbox', () => new DOMRect(268 + composer[0], 52 + composer[1], composer[2] - composer[0], composer[3] - composer[1]))
  for (const cb of resized) cb()
}
// A region's name box in the map's own pixels.
function onMap(a: { l: number; t: number; r: number; b: number }) {
  const { half, halfY, k, camX, camY } = camera()
  return { l: a.l + half - camX * k, t: a.t + halfY - camY * k, r: a.r + half - camX * k, b: a.b + halfY - camY * k }
}

describe('星圖區域名稱', () => {
  it.each([25, 60])('shows no name on top of another name or region with %i regions', async (n) => {
    await start(n)
    expect(overlaps()).toEqual([])
    expect(regions().filter((x) => x.shown).length).toBeGreaterThan(0)
  })

  it.each([[1, 700], [8, 700], [8, 1440], [25, 1440]])('centres Sai and its %i regions in a %ipx map, with no empty half', async (n, w) => {
    width = w
    await start(n)
    await handle!.go('city')
    const { half, k, camX } = camera()
    const right = Math.max(...regions().map((x) => Math.max(x.body.x + x.body.r, x.r)))
    // The orbit captions stand left of Sai.
    const left = Math.min(...Array.from(root.querySelectorAll<SVGGraphicsElement>('#map .orbl')).map((t) => t.getBBox().x * k))
    expect(Math.abs((left + right) / 2 - camX * k)).toBeLessThan(half * .16)
  })

  it.each([700, 1440])('shows the outer orbit whole in a %ipx map with no region yet', async (w) => {
    width = w
    await start(0)
    await handle!.go('city')
    const { half, k, camX } = camera()
    expect((565 - camX) * k).toBeLessThanOrEqual(half)
  })

  it.each([3, 5])('keeps every name when %i regions have room', async (n) => {
    await start(n)
    expect(regions().filter((x) => !x.shown).map((x) => x.name)).toEqual([])
  })

  it.each([[8, 12, 416], [8, 8, 416], [3, 7, 416], [8, 12, 500]])('shows the name of each of %i regions among %i unknowns in a %ipx map, clear of every ? and its glow', async (n, u, w) => {
    width = w
    await start(n, ask(u).map((x, i) => ({ ...x, near: `d${i % n}` })))
    expect(regions().filter((x) => !x.shown).map((x) => x.name)).toEqual([])
    expect(overlaps()).toEqual([])
    const nebs = unknowns()
    expect(nebs).toHaveLength(u)
    expect(nebs.filter((x) => x.hidden || x.ring || !x.inFrame)).toEqual([])
    expect(nebs.filter((x) => x.glow && !x.quiet)).toEqual([])
  })

  it.each(['city', 'district:d0'])('shows no name under the composer on %s, also while the map view is still scaled', async (route) => {
    await start(8)
    await handle!.go(route)
    const names = regions().filter((x) => x.shown && !x.g.matches('.foc')).map((x) => ({ name: x.name, ...onMap(x) })).filter((x) => x.t > 60 && x.t < 640)
    expect(names.length).toBeGreaterThan(0)
    // The composer's top edge covers the lower 3px of the name, then its bottom edge the upper 3px.
    for (const [a, top] of names.flatMap((x) => [[x, x.b - 3], [x, x.t - 47]] as const)) {
      const box: [number, number, number, number] = [a.l - 20, top, a.r + 20, top + 50]
      overMap(box)
      const under = regions().filter((x) => x.shown && !x.g.matches('.foc')).map((x) => ({ name: x.name, ...onMap(x) })).filter((x) => hits(new DOMRect(box[0], box[1], box[2] - box[0], box[3] - box[1]), x))
      expect(under.map((x) => x.name)).toEqual([])
    }
  })

  it.each(['city', 'district:d0'])('never draws the map mirrored or as a dot in a very low window on %s', async (route) => {
    await start(8)
    Object.defineProperty(root.querySelector('#map')!, 'clientHeight', { configurable: true, get: () => 200 })
    for (const cb of resized) cb()
    await handle!.go(route)
    // The camera only records the first size it sees, and fits the map to the next one.
    width = 1400
    for (const cb of resized) cb()
    expect(camera().halfY).toBe(100)
    expect(camera().k).toBeGreaterThan(0.01)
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

  it.each([[3, 3], [25, 3], [8, 12]])('keeps unknowns on the map with %i regions and %i unknowns, dropping only a glow that reaches a name, and hides orbit labels that would cover one', async (n, u) => {
    await start(n, ask(u).map((u) => ({ ...u, near: `d${+u.near.slice(1) % n}` })))
    const { k } = camera()
    const names = regions().filter((x) => x.shown)
    const nebs = unknowns()
    expect(nebs).toHaveLength(u)
    // Hiding an unknown would clear the names too, so every one must stay on the map.
    expect(nebs.filter((x) => x.hidden || x.ring || !x.inFrame)).toEqual([])
    expect(nebs.map((x) => x.quiet)).toEqual(nebs.map((x) => x.glow))
    const labels = Array.from(root.querySelectorAll<SVGGraphicsElement>('#map > #world > g > .orbl, #map > #world > g > .cap')).filter((t) => !t.classList.contains('lhide'))
    const covering = labels.filter((t) => {
      const b = t.getBBox()
      return names.some((a) => hits(new DOMRect(b.x * k, b.y * k, b.width * k, b.height * k), a))
    })
    expect(covering.map((t) => t.textContent)).toEqual([])
  })

  // A 960x540 window leaves the map 293px high, and an unknown then reaches 知識.
  it('hides a caption that an unknown would cover in a low map', async () => {
    width = 500
    height = 293
    await start(1, ask(3).map((x) => ({ ...x, near: 'd0' })))
    // The browser measures the captions again on document.fonts.ready, which happy-dom lacks.
    handle!.relabel()
    const { k } = camera()
    const labels = Array.from(root.querySelectorAll<SVGGraphicsElement>('#map .orbl, #map .cap')).filter((t) => !t.classList.contains('lhide'))
    expect(labels.length).toBeGreaterThan(0)
    const under = labels.filter((t) => {
      const b = t.getBBox()
      return Array.from(root.querySelectorAll('#map .neb')).some((g) => {
        const [, x, y] = /translate\(([-\d.]+) ([-\d.]+)\)/.exec(g.getAttribute('transform')!)!.map(Number)
        return Math.hypot(x - Math.max(b.x, Math.min(x, b.x + b.width)), y - Math.max(b.y, Math.min(y, b.y + b.height))) < Math.max(28, 14 / k)
      })
    })
    expect(under.map((t) => t.textContent)).toEqual([])
  })

  it.each(['is there from the start', 'arrives later'])('shows no name or caption on 新進來源 when it %s', async (when) => {
    width = 500
    height = 583
    const later = when === 'arrives later'
    let staged = later ? 0 : 12
    await start(25, ask(3), () => staged)
    if (later) {
      expect(root.querySelector('#map .intake')).toBeNull()
      staged = 12
      handle!.redrawTimeline()
    }
    const { k } = camera()
    const [, x, y] = /translate\(([-\d.]+) ([-\d.]+)\)/.exec(root.querySelector('#map .intake')!.getAttribute('transform')!)!.map(Number)
    const hit = root.querySelector('#map .intake .ihit')!
    const [dx, dy, w, h] = ['x', 'y', 'width', 'height'].map((name) => +hit.getAttribute(name)!)
    const mark = new DOMRect(x * k + dx, y * k + dy, w, h)
    const names = regions().filter((a) => a.shown)
    const captions = Array.from(root.querySelectorAll<SVGGraphicsElement>('#map .orbl, #map .cap')).filter((t) => !t.classList.contains('lhide')).map((t) => {
      const b = t.getBBox()
      return { name: t.textContent, l: b.left * k, t: b.top * k, r: b.right * k, b: b.bottom * k }
    })
    expect(names.length).toBeGreaterThan(0)
    expect(captions.length).toBeGreaterThan(0)
    expect([...names, ...captions].filter((a) => hits(mark, a)).map((a) => a.name)).toEqual([])
  })

  it.each([[25, 1], [25, 3], [60, 3]])('keeps every unknown whole inside a 420px map with %i regions and %i unknowns', async (n, u) => {
    width = 420
    await start(n, ask(u).map((x) => ({ ...x, near: `d${+x.near.slice(1) % n}` })))
    const nebs = unknowns()
    expect(nebs).toHaveLength(u)
    expect(nebs.filter((x) => x.hidden || x.ring || !x.inFrame)).toEqual([])
    expect(nebs.map((x) => x.quiet)).toEqual(nebs.map((x) => x.glow))
  })

  it.each([[3, 1440], [3, 420], [8, 420]])('never puts a long name on the Sai orb with %i regions in a %ipx map', async (n, w) => {
    width = w
    await start(n)
    for (let i = 0; i < n; i++) {
      handle!.relabelDomain(`d${i}`, '名字很長的區域SomeVeryLongRegionName')
      expect(overlaps()).toEqual([])
      handle!.relabelDomain(`d${i}`, `知識區域${i}`)
    }
  })

  it('shows an empty name as empty', async () => {
    await start(3)
    handle!.relabelDomain('d0', '')
    expect(regions().find((x) => x.g.querySelector('title')?.textContent === '')!.name).toBe('')
  })

  it.each([1440, 420])('cuts a name wider than the room for it inside a %ipx map, and keeps it whole in the title', async (w) => {
    width = w
    await start(8)
    const right = regions().reduce((a, c) => (c.body.x > a.body.x ? c : a))
    const long = '名字很長的區域SomeVeryLongRegionName'
    handle!.relabelDomain(`d${/\d+$/.exec(right.name!)![0]}`, long)
    const label = right.g.querySelector('.dl')!
    // At 420px the room left of the region ends at the Sai orb.
    expect(label.textContent).toMatch(w === 1440 ? /^名字很長的區域.*…$/ : /^名字.*…$/)
    expect(right.g.querySelector('title')?.textContent).toBe(long)
    const { half, k, camX } = camera()
    const after = regions().find((x) => x.g === right.g)!
    expect(after.shown).toBe(true)
    expect(half + after.r - camX * k).toBeLessThanOrEqual(w)
    expect(overlaps()).toEqual([])
  })

  it('shows a whole Latin name when the map has room for it', async () => {
    await start(3)
    const right = regions().reduce((a, c) => (c.body.x > a.body.x ? c : a))
    handle!.relabelDomain(`d${/\d+$/.exec(right.name!)![0]}`, 'Psychology')
    expect(right.g.querySelector('.dl')!.textContent).toBe('Psychology')
    expect(overlaps()).toEqual([])
  })

  it('shows no terrain label on top of another, and no fog glow on a region name', async () => {
    await start(25, ask(3))
    await handle!.go('city')
    const terrain = root.querySelector<HTMLElement>('#terrain')!
    Object.defineProperty(terrain, 'clientWidth', { configurable: true, value: 1100 })
    Object.defineProperty(terrain, 'clientHeight', { configurable: true, value: 800 })
    const canvas = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
      putImageData() {},
      drawImage() {},
    } as unknown as CanvasRenderingContext2D)
    try {
      root.querySelector<HTMLElement>('[data-vm="terrain"]')!.click()
      await new Promise((r) => setTimeout(r, 30))
      const shown = (t: Element) => !t.closest('.lhide') && !t.closest('svg.dense .tpeak .tps')
      const boxes = Array.from(terrain.querySelectorAll<SVGGraphicsElement>('svg text')).filter(shown).map((t) => {
        const b = t.getBBox()
        return { text: t.textContent, name: t.matches('.tpk'), l: b.x, t: b.y, r: b.x + b.width, b: b.y + b.height }
      })
      expect(boxes.filter((x) => x.name).length).toBeGreaterThan(0)
      expect(Array.from(terrain.querySelectorAll('.tpeak')).map((g) => g.querySelector('title')?.textContent)).toEqual(domains(25).map((d) => d.label))
      const pairs = boxes.flatMap((a, i) => boxes.slice(i + 1).filter((c) => hits(new DOMRect(a.l, a.t, a.r - a.l, a.b - a.t), c)).map((c) => `${a.text} × ${c.text}`))
      expect(pairs).toEqual([])
      const names = boxes.filter((a) => a.name)
      const reach = (c: Element) => {
        const [x, y, r] = ['cx', 'cy', 'r'].map((n) => +c.getAttribute(n)!)
        return names.some((a) => Math.hypot(x - Math.max(a.l, Math.min(x, a.r)), y - Math.max(a.t, Math.min(y, a.b))) < r)
      }
      const fogs = Array.from(terrain.querySelectorAll('.tfogg')).map((g) => ({
        hidden: g.classList.contains('lhide'), quiet: g.classList.contains('quiet'), glow: reach(g.querySelector('.tfogglow')!),
        inFrame: (([x, y, r]) => x - r >= 0 && x + r <= 1100 && y - r >= 0 && y + r <= 800)(['cx', 'cy', 'r'].map((n) => +g.querySelector('.tfog')!.getAttribute(n)!)),
      }))
      expect(fogs).toHaveLength(3)
      expect(fogs.filter((x) => x.hidden || !x.inFrame)).toEqual([])
      expect(fogs.map((x) => x.quiet)).toEqual(fogs.map((x) => x.glow))
      const peak = Array.from(terrain.querySelectorAll('.tpeak')).find((g) => g.querySelector('title')?.textContent === '知識區域0')!
      handle!.relabelDomain('d0', '改過名字的區域')
      expect(peak.querySelector('title')?.textContent).toBe('改過名字的區域')
      expect(peak.querySelector('.tpk')?.textContent).toBe('▲ 改過名字的區域')
    } finally {
      canvas.mockRestore()
    }
  })
})
