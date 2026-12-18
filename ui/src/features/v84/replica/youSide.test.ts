/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { YouClaim } from '../../sai-home/self/claims'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains: [], links: [], unknowns: [], districts: null, setAutomation: async () => undefined,
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  you: [],
  timeline: { resolve: () => [] },
  together: null,
  ...over,
})

const claim = (id: string, layer: YouClaim['layer'], text: string, status: YouClaim['status'] = 'confirmed'): YouClaim =>
  ({ id, layer, text, status, at: '2026-11-01T00:00:00Z' })

const SPARSE = [
  claim('ctx_v', 'self', '資料不要外流'),
  claim('ctx_g', 'goal', '年底前跑完半馬', 'candidate'),
  claim('ctx_p', 'other', '住在台北'),
]

// happy-dom has no text layout: a name is 14px per character and 17px tall on screen, like .dl in replica.css.
function textBox(this: SVGGraphicsElement) {
  const ik = +((this.closest('svg') as SVGSVGElement | null)?.style.getPropertyValue('--ik') || 1)
  const w = [...(this.textContent ?? '')].length * 14 * ik
  const h = 17 * ik
  const x = +(this.getAttribute('x') ?? 0)
  const y = +(this.getAttribute('y') ?? 0)
  const anchor = this.getAttribute('text-anchor')
  return new DOMRect(anchor === 'end' ? x - w : anchor === 'middle' ? x - w / 2 : x, y - h / 2, w, h)
}

let root: HTMLElement
let handle: ReplicaHandle | null = null
let proto: { getBBox: unknown }
let realBBox: unknown
const settle = () => new Promise((r) => setTimeout(r, 30))

beforeEach(() => {
  location.hash = ''
  history.replaceState(null, '', '/')
  localStorage.clear()
  proto = Object.getPrototypeOf(document.createElementNS('http://www.w3.org/2000/svg', 'text'))
  realBBox = proto.getBBox
  proto.getBBox = textBox
})
afterEach(() => {
  vi.useRealTimers()
  proto.getBBox = realBBox
  handle?.destroy()
  handle = null
  root?.remove()
})

async function start(over: Partial<ReplicaAdapter> = {}) {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  Object.defineProperty(root.querySelector('#map')!, 'clientWidth', { configurable: true, get: () => 1440 })
  Object.defineProperty(root.querySelector('#map')!, 'clientHeight', { configurable: true, get: () => 900 })
  document.body.append(root)
  handle = startReplica(root, adapter(over))
  await settle()
  await handle.go('city')
  await settle()
  return handle
}

const youNodes = () => Array.from(root.querySelectorAll<SVGGElement>('#map .dist.you'))
const nodeText = () => youNodes().map((g) => ({ label: g.querySelector('.dl')!.textContent, title: g.querySelector('title')!.textContent, cand: g.classList.contains('cand') }))

function circles(selector: string) {
  return Array.from(root.querySelectorAll<SVGGElement>(selector)).map((g) => {
    const m = /translate\(([-\d.]+)[ ,]+([-\d.]+)\)/.exec(g.getAttribute('transform')!)!
    return { id: g.dataset.id!, x: +m[1], y: +m[2], r: +g.querySelector('.body')!.getAttribute('r')! }
  })
}

describe('星圖的「你」這一側', () => {
  it('draws one node per claim, with the layer captions and no demo or dashed box', async () => {
    await start({ you: SPARSE })
    expect(nodeText()).toEqual([
      { label: '資料不要外流', title: '資料不要外流', cand: false },
      { label: '年底前跑完半馬', title: '年底前跑完半馬 · 待確認', cand: true },
      { label: '住在台北', title: '住在台北', cand: false },
    ])
    expect(Array.from(root.querySelectorAll('#map .ycap')).map((c) => c.textContent)).toEqual(['自我', '目標', '其他'])
    expect(root.querySelector('#map [data-mock="你這一側"]')).toBeNull()
    expect(root.querySelector('#map .yempty')).toBeNull()
  })

  it('shows the preference-card title on an imported style image, not the stored import sentence', async () => {
    const heading = '風格參考圖 · 喜歡的貼文風格'
    const tip = `${heading} · 匯入自「喜歡的貼文風格」資料夾`
    await start({
      you: [{ id: 'ctx_s', layer: 'self', text: heading, tip, status: 'confirmed', at: '2026-11-01T00:00:00Z' }],
    })
    const shown = nodeText()[0]
    expect(shown.label).toMatch(/^風格參考圖/)
    expect(shown.label).not.toContain('style reference image')
    expect(shown.title).toBe(tip)
    expect(shown.title).toContain('匯入自「喜歡的貼文風格」資料夾')
  })

  it('shows no number on a node, so no confidence leaks onto the map', async () => {
    await start({ you: [claim('ctx_a', 'self', '喜歡安靜')] })
    expect(youNodes()[0].textContent).not.toMatch(/\d/)
  })

  it('with no claim says Sai does not know you yet, and its next step opens the first-run flow', async () => {
    const startTour = vi.fn()
    await start({ you: [], startTour })
    expect(youNodes()).toHaveLength(0)
    expect(root.querySelector('#map .yempty')?.textContent).toBe('Sai 還不認識你。')
    root.querySelector('#map [data-ystart]')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(startTour).toHaveBeenCalledOnce()
  })

  it('says so when the claims could not be read, with no next step', async () => {
    await start({ you: null })
    expect(root.querySelector('#map .yempty')?.textContent).toContain('讀不到')
    expect(root.querySelector('#map [data-ystart]')).toBeNull()
  })

  it('opens 「Sai 認識的你」 at a candidate row, with 「只看待確認」 turned off', async () => {
    const scrolled: string[] = []
    Element.prototype.scrollIntoView = function (this: Element) { scrolled.push((this as HTMLElement).dataset.claimId ?? '') }
    let pendingOff = false
    const mount = (el: HTMLElement) => {
      el.innerHTML = '<button id="about-tab-sai" aria-selected="true"></button><button data-pending-only aria-checked="true"></button>'
      el.querySelector('[data-pending-only]')!.addEventListener('click', () => { pendingOff = true })
      setTimeout(() => { el.insertAdjacentHTML('beforeend', '<li data-claim-id="ctx_g">想跑半馬</li>') }, 150)
    }
    await start({ you: SPARSE, self: { mount } })
    root.querySelector('#map .dist[data-id="y_ctx_g"] .body')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await new Promise((r) => setTimeout(r, 1200))
    expect(location.hash).toBe('#/self')
    expect(pendingOff).toBe(true)
    expect(scrolled).toEqual(['ctx_g'])
  })

  it('opens 「Sai 認識的你」 at the confirmed claim\'s row', async () => {
    const scrolled: string[] = []
    Element.prototype.scrollIntoView = function (this: Element) { scrolled.push((this as HTMLElement).dataset.claimId ?? '') }
    let tabClicked = false
    const mount = (el: HTMLElement) => {
      el.innerHTML = '<button id="about-tab-sai" aria-selected="false"></button>'
      el.querySelector('button')!.addEventListener('click', () => { tabClicked = true })
      setTimeout(() => { el.insertAdjacentHTML('beforeend', '<li data-claim-id="ctx_p">住在台北</li><li data-claim-id="ctx_v">資料不要外流</li>') }, 150)
    }
    await start({ you: SPARSE, self: { mount } })
    root.querySelector('#map .dist[data-id="y_ctx_v"] .body')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await new Promise((r) => setTimeout(r, 1200))
    expect(location.hash).toBe('#/self')
    expect(tabClicked).toBe(true)
    expect(scrolled).toEqual(['ctx_v'])
    expect(root.querySelector('[data-claim-id="ctx_v"]')?.classList.contains('v84r-claimfocus')).toBe(true)
  })

  it('a newer click cancels the older claim search, and each search clicks the tab once', async () => {
    const scrolled: string[] = []
    Element.prototype.scrollIntoView = function (this: Element) { scrolled.push((this as HTMLElement).dataset.claimId ?? '') }
    let tabClicks = 0
    const mount = (el: HTMLElement) => {
      el.innerHTML = '<button id="about-tab-sai" aria-selected="false"></button>'
      el.querySelector('button')!.addEventListener('click', () => { tabClicks++ })
      setTimeout(() => { el.insertAdjacentHTML('beforeend', '<li data-claim-id="ctx_p">住在台北</li><li data-claim-id="ctx_v">資料不要外流</li>') }, 1000)
    }
    await start({ you: SPARSE, self: { mount } })
    vi.useFakeTimers()
    root.querySelector('#map .dist[data-id="y_ctx_v"] .body')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await vi.advanceTimersByTimeAsync(700)
    root.querySelector('#map .dist[data-id="y_ctx_p"] .body')!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await vi.advanceTimersByTimeAsync(2500)
    expect(scrolled).toEqual(['ctx_p'])
    expect(tabClicks).toBe(2)
  })

  it('keeps every node apart, and every shown name off the others, with 400 claims beside 25 domains', async () => {
    const layers: YouClaim['layer'][] = ['self', 'self', 'goal', 'other', 'other']
    const many = Array.from({ length: 400 }, (_, i) => claim(`ctx_${i}`, layers[i % 5], `我在第 ${i} 件事上的個人脈絡`, i % 3 ? 'confirmed' : 'candidate'))
    const domains = Array.from({ length: 25 }, (_, i) => ({ id: `d${i}`, label: `知識區域${i}`, count: 3 + ((i * 37) % 120), concepts: [] }))
    await start({ you: many, domains })
    const you = circles('#map .dist.you')
    expect(you).toHaveLength(400)
    const all = circles('#map .dist').concat([{ id: 'hub', x: -440, y: 0, r: 24 }])
    const touching = you.flatMap((a) => all.filter((b) => b.id !== a.id && Math.hypot(a.x - b.x, a.y - b.y) < a.r + b.r).map((b) => `${a.id} × ${b.id}`))
    expect(touching).toEqual([])

    const k = +/scale\(([-\d.e]+)\)/.exec(root.querySelector('#world')!.getAttribute('transform')!)![1]
    const shown = youNodes().filter((g) => !g.classList.contains('lhide')).map((g) => {
      const m = /translate\(([-\d.]+)[ ,]+([-\d.]+)\)/.exec(g.getAttribute('transform')!)!
      const b = g.querySelector<SVGGraphicsElement>('.dl')!.getBBox()
      return { id: g.dataset.id, l: (+m[1] + b.x) * k, t: (+m[2] + b.y) * k, r: (+m[1] + b.x + b.width) * k, b: (+m[2] + b.y + b.height) * k }
    })
    const caps = Array.from(root.querySelectorAll<SVGGraphicsElement>('#map .ycap')).map((c) => {
      const b = c.getBBox()
      return { id: c.textContent, l: b.x * k, t: b.y * k, r: (b.x + b.width) * k, b: (b.y + b.height) * k }
    })
    expect(caps).toHaveLength(3)
    expect(shown.length).toBeGreaterThan(0)
    const boxes = [...caps, ...shown]
    expect(shown.flatMap((a) => boxes.filter((c) => c.id !== a.id && a.l < c.r && c.l < a.r && a.t < c.b && c.t < a.b).map((c) => `${a.id} × ${c.id}`))).toEqual([])
    const hub = { x: -440 * k, y: 0, r: 24 * k }
    expect(shown.filter((a) => Math.hypot(hub.x - Math.max(a.l, Math.min(hub.x, a.r)), hub.y - Math.max(a.t, Math.min(hub.y, a.b))) < hub.r)).toEqual([])
  }, 30_000)  // lays out 425 nodes: about 1 s idle, more than the 5 s default on a busy runner
})
