/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter: ReplicaAdapter = {
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains: Array.from({ length: 4 }, (_, i) => ({ id: `d${i}`, label: `知識區域${i}`, count: 5 + i * 9, concepts: [] })),
  links: [], unknowns: [{ id: 'u0', question: '我該怎麼把設計做好？', near: 'd0', asked: 1 }], districts: null,
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  timeline: { resolve: () => [] },
  together: null,
}

let root: HTMLElement
let handle: ReplicaHandle | null = null

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  history.replaceState(null, '', '/')
  localStorage.clear()
})
afterEach(() => {
  vi.unstubAllGlobals()
  handle?.destroy()
  handle = null
  root?.remove()
})

// happy-dom has no layout, so the map gets a size for the camera to fit.
const mount = () => {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  const map = root.querySelector('#map')!
  Object.defineProperty(map, 'clientWidth', { configurable: true, get: () => 1440 })
  Object.defineProperty(map, 'clientHeight', { configurable: true, get: () => 900 })
  document.body.append(root)
  handle = startReplica(root, adapter)
  return handle
}
const later = (ms: number) => new Promise((r) => setTimeout(r, ms))
const settles = (p: Promise<unknown>) => Promise.race([p.then(() => 'settled'), later(3_000).then(() => 'pending')])
const level = () => root.querySelector('#stage')!.className
const click = (selector: string) => root.querySelector<HTMLElement>(selector)!.click()

it('keeps navigating after an unknown is picked while the map is still zooming out', async () => {
  const map = mount()
  await map.go('district:d0')
  const out = map.go('city')
  await later(200)
  click('#mapside [data-fr]')
  expect(await settles(out)).toBe('settled')
  await later(100)
  expect(root.querySelector('.neb.sel')).not.toBeNull()

  await map.go('doc:letter')
  expect(level()).toBe('lv-doc')
})

it.each([
  ['district:d0', 'city', '#bSettings', 'lv-doc', '#/settings'],
  ['district:d0', 'city', '#bLib', 'lv-doc', '#/library'],
  ['city', 'doc:self', '#bMap', 'lv-city', '#/atlas'],
  ['district:d0', 'city', '[data-go="doc:self"]', 'lv-doc', '#/self'],
])('from %s on the way to %s, a press on %s still opens its page', async (from, to, pressed, shown, address) => {
  const map = mount()
  root.querySelector('#mapside')!.insertAdjacentHTML('afterend', '<button type="button" data-go="doc:self"></button>')
  await map.go(from)
  void map.go(to)
  await later(100)
  click(pressed)
  await later(2_500)
  expect(level()).toBe(shown)
  expect(location.hash).toBe(address)
}, 10_000)

const press = (init: KeyboardEventInit) => document.body.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, ...init }))

it.each([
  { key: '-', ctrlKey: true },
  { key: '-', metaKey: true },
  { key: '-', altKey: true },
  { key: 'r', ctrlKey: true },
])('leaves the browser shortcut %o alone', async (shortcut) => {
  const map = mount()
  await map.go('district:d0')
  press(shortcut)
  await later(50)
  expect(level()).toBe('lv-district')
})

it('still goes to the parent page on a plain −', async () => {
  const map = mount()
  await map.go('district:d0')
  press({ key: '-' })
  await later(50)
  expect(level()).toBe('lv-city')
})

it.each(['#/library/source/50%', '#/atlas/d0/constructor'])('starts on a page it can draw when the address is %s', (address) => {
  history.replaceState(null, '', '/' + address)
  expect(() => mount()).not.toThrow()
  expect(['lv-doc', 'lv-city']).toContain(level())
  expect(location.hash).not.toBe(address)
})

it.each([0, 20, 60, 120])('設定 opened from 最近造訪 stays when an address that names no page is typed %i ms later', async (ms) => {
  const map = mount()
  for (const page of ['doc:settings', 'doc:lib']) {
    await map.go(page)
    await later(400)
  }
  ;[...root.querySelectorAll<HTMLElement>('#v84recent button')].find((b) => b.textContent === '設定')!.click()
  if (ms) await later(ms)
  location.hash = '#/nowhere'
  window.dispatchEvent(new PopStateEvent('popstate', { state: null }))
  await later(1_500)
  expect(location.hash).toBe('#/settings')
  click('#v84back')
  await later(1_500)
  expect(location.hash).toBe('#/library')
}, 10_000)
