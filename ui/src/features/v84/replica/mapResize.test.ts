/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter: ReplicaAdapter = {
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains: Array.from({ length: 6 }, (_, i) => ({ id: `d${i}`, label: `知識區域${i}`, count: 5 + i * 9, concepts: [] })),
  links: [], unknowns: [{ id: 'u0', question: '我該怎麼把設計做好？', near: 'd0', asked: 1 }], districts: null,
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  timeline: { resolve: () => [] },
  together: null,
}

// happy-dom has no layout and its ResizeObserver never fires, so the test sets the map width and fires it.
let width = 1440
let resized: (() => void)[] = []
let root: HTMLElement
let handle: ReplicaHandle | null = null

beforeEach(() => {
  width = 1440
  resized = []
  vi.stubGlobal('ResizeObserver', class {
    constructor(cb: () => void) { resized.push(cb) }
    observe() {}
    disconnect() {}
  })
  history.replaceState(null, '', '/')
  localStorage.clear()
})
afterEach(() => {
  vi.unstubAllGlobals()
  handle?.destroy()
  handle = null
  root?.remove()
})

const camera = () => {
  const [, half, , k] = /translate\(([-\d.e]+)[ ,]+([-\d.e]+)\) scale\(([-\d.e]+)\)/.exec(root.querySelector('#world')!.getAttribute('transform')!)!
  return { half: +half, k: +k }
}
const resize = (w: number) => { width = w; for (const cb of resized) cb() }

const transform = () => root.querySelector('#world')!.getAttribute('transform')
const mount = () => {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  Object.defineProperty(root.querySelector('#map')!, 'clientWidth', { configurable: true, get: () => width })
  document.body.append(root)
  handle = startReplica(root, adapter)
  resize(1440)
  return handle
}
const later = (ms: number) => new Promise((r) => setTimeout(r, ms))
// The camera a settled map fits at width w: widen the window, then narrow it again.
const fitted = (w: number) => { resize(1440); resize(w); return transform() }

it('fits the star map again when the window gets narrower', async () => {
  await mount().go('city')
  const wide = camera()
  expect(wide.half).toBe(720)

  resize(310)
  const narrow = camera()
  expect(narrow.half).toBe(155)
  expect(narrow.k).toBeLessThan(wide.k)
  const shift = +/translate\(([-\d.e]+)[ ,]+[-\d.e]+\)$/.exec(transform()!)![1]
  const discs = Array.from(root.querySelectorAll('#map .dist')).map((g) => ({
    x: +/translate\(([-\d.]+)/.exec(g.getAttribute('transform')!)![1], r: +g.querySelector('.body')!.getAttribute('r')!,
  }))
  expect(discs).toHaveLength(6)
  const sai = { x: 0, r: +root.querySelector('#map .oring')!.getAttribute('r')! }
  for (const { x, r } of [sai, ...discs]) {
    expect(155 + (x + shift - r) * narrow.k).toBeGreaterThanOrEqual(0)
    expect(155 + (x + shift + r) * narrow.k).toBeLessThanOrEqual(310)
  }

  resize(1440)
  expect(camera()).toEqual(wide)
})

it('fits the map after a transition when the window was resized during it', async () => {
  const going = mount().go('district:d0')
  await later(60)
  resize(310)
  await going
  const after = transform()
  expect(after).toBe(fitted(310))
})

it('settles a camera move the window was resized during, and fits the map after it', async () => {
  const map = mount()
  await map.go('district:d0')
  const moving = map.go('district:d3')
  await later(60)
  resize(310)
  expect(await Promise.race([moving.then(() => 'settled'), later(3_000).then(() => 'pending')])).toBe('settled')
  const after = transform()
  expect(after).toBe(fitted(310))
})
