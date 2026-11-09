/**
 * @vitest-environment happy-dom
 *
 * Region names on the star map keep one screen size at every zoom, so with many regions they collide.
 * No two shown names may overlap; a hidden name stays whole and its region still opens on click.
 */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter = (domains: ReplicaAdapter['domains']): ReplicaAdapter => ({
  mock: false, dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains, links: [], unknowns: [], districts: null, setAutomation: async () => undefined, history: null,
  concept: () => undefined, threads: () => [], openChat: () => undefined, send: () => undefined, search: () => undefined,
  openPanel: () => undefined, startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], domainShelf: () => null, palette: () => [], staged: () => 0 },
  self: { mount: () => undefined },
  together: null,
  timeline: { load: () => Promise.resolve([]), resolve: () => [], text: (key) => key, lang: () => 'zh-TW' },
})

const domains = (n: number): ReplicaAdapter['domains'] =>
  Array.from({ length: n }, (_, i) => ({ id: `d${i}`, label: `知識區域${i}`, count: 3 + ((i * 37) % 120), concepts: [] }))

// happy-dom has no text layout. A name is 14px per character and 17px tall on screen, like .dl in replica.css,
// so in world units it is that divided by the zoom (the engine sets --ik = 1/zoom).
const FONT = 14
const LINE = 17
function textBox(this: SVGGraphicsElement) {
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
  location.hash = ''
  history.replaceState(null, '', '/')
  localStorage.clear()
  proto = Object.getPrototypeOf(document.createElementNS('http://www.w3.org/2000/svg', 'text'))
  realBBox = proto.getBBox
  proto.getBBox = textBox
})
afterEach(() => {
  proto.getBBox = realBBox
  handle?.destroy()
  handle = null
  root?.remove()
})

async function start(n: number) {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
  handle = startReplica(root, adapter(domains(n)))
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

describe('星圖區域名稱', () => {
  it.each([25, 60])('shows no name on top of another name or region with %i regions', async (n) => {
    await start(n)
    const all = regions()
    const shown = all.filter((x) => x.shown)
    const overlaps = shown.flatMap((a, i) =>
      shown.slice(i + 1).filter((c) => a.l < c.r && c.l < a.r && a.t < c.b && c.t < a.b).map((c) => `${a.name} × ${c.name}`))
    expect(overlaps).toEqual([])
    // Another region's circle can paint over a name, so a shown name stays off every other circle too.
    const covered = shown.flatMap((a) =>
      all.filter((c) => c.g !== a.g && Math.hypot(c.body.x - Math.max(a.l, Math.min(c.body.x, a.r)), c.body.y - Math.max(a.t, Math.min(c.body.y, a.b))) < c.body.r)
        .map((c) => `${a.name} under ${c.name}`))
    expect(covered).toEqual([])
    expect(shown.length).toBeGreaterThan(0)
  })

  it('keeps every name when the regions have room', async () => {
    await start(3)
    expect(regions().filter((x) => !x.shown).map((x) => x.name)).toEqual([])
  })

  it('keeps a hidden name whole, and a click on its region shows the full name', async () => {
    await start(60)
    await handle!.go('city')
    const hidden = regions().find((x) => !x.shown)!
    expect(hidden.name).toMatch(/^知識區域\d+$/)
    hidden.g.querySelector('.body')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(root.querySelector('#mapside h2')?.textContent).toBe(hidden.name)
    expect(hidden.g.classList.contains('foc')).toBe(true)
  })
})
