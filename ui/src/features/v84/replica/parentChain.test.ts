/** @vitest-environment happy-dom */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { WeeklyReview } from '../../../lib/runtimeApi'
import type { LibraryRoute, ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { keepForwardEntries } from './history.testing'
import { MARKUP } from './markup'
import { zhText } from './zhText.testing'

const emptyWeek: WeeklyReview = {
  week: { start: '2026-11-02', end: '2026-11-08' },
  numbers: { changes: 0, changes_by_kind: {}, empty: true },
  evidence: [],
  latest_ended_week: null,
  summary: null,
}

const DOMAINS: ReplicaAdapter['domains'] = [
  { id: 'dom_a', label: '甲區', count: 0, sources: 1, toRefine: 0, libraryKey: 'dom_a', concepts: [{ kind: 'refined', id: 'rf1', label: '第一份', stale: false }] },
  { id: 'dom_b', label: '乙區', count: 0, sources: 2, toRefine: 2, libraryKey: 'dom_b', concepts: [] },
]
const NAMES: Record<string, string> = { dom_a: '甲區', dom_b: '乙區' }
const SOURCES: Record<string, { title: string; shelf: string; refined: string | null }> = {
  s1: { title: '第一份', shelf: 'dom_a', refined: 'rf1' },
  s2: { title: '第二份', shelf: 'dom_b', refined: null },
  s3: { title: '第三份', shelf: 'dom_b', refined: 'rf9' },
}
const FIRST: Record<string, string> = { dom_a: 's1', dom_b: 's2' }

let mapRoot: HTMLElement
let handle: ReplicaHandle | null = null
let mounted: LibraryRoute | null = null
let loaded = true
let failed = false
let sent: unknown[][] = []

const library: ReplicaAdapter['library'] = {
  mount: (_el, route) => { mounted = { ...route } },
  crumbs: (route) => {
    if (route.view === 'shelf' && route.shelf) return [{ label: NAMES[route.shelf] ?? '?', route: `shelf:${route.shelf}` }]
    if (route.view === 'src' && route.source) {
      const s = SOURCES[route.source.split('?')[0]]
      return [{ label: NAMES[s.shelf], route: `shelf:${s.shelf}` }, { label: s.title, route: `src:${route.source}` }]
    }
    if (route.view === 'refined' && route.refined) return [{ label: '筆記', route: `refined:${route.refined}` }]
    return []
  },
  around: (route) => {
    if (failed) return { shelf: null, first: null, refined: null, ready: true }
    if (route.view === 'shelf' && route.shelf) return { shelf: route.shelf, first: FIRST[route.shelf] ?? null, refined: null, ready: loaded }
    if (route.view === 'src' && route.source) {
      const s = SOURCES[route.source.split('?')[0]]
      return { shelf: s.shelf, first: null, refined: s.refined, ready: loaded }
    }
    if (route.view === 'refined' && route.refined) {
      const key = Object.keys(SOURCES).find((k) => SOURCES[k].refined === route.refined)
      return { shelf: key ? SOURCES[key].shelf : null, first: null, refined: route.refined, source: key ?? null, ready: loaded }
    }
    return { shelf: null, first: null, refined: null, ready: loaded }
  },
  proposals: () => 0,
  reorgLabel: () => '整理檔案庫',
}

const adapter = (): ReplicaAdapter => ({
  dev: false,
  text: zhText,
  dateline: '11 月 14 日',
  greeting: '早安。',
  todayHTML: '',
  letter: () => ({ props: '', html: '' }),
  domains: DOMAINS,
  links: [],
  unknowns: [],
  districts: null,
    concept: () => undefined,
  newChat: () => undefined,
  openChat: () => undefined,
  send: (...a) => { sent.push(a) },
  search: () => undefined,
  startTour: () => undefined,
  onView: () => undefined,
  onTheme: () => undefined,
  weekly: { load: () => Promise.resolve(emptyWeek), write: () => Promise.reject(new Error('no model')) },
  library,
  self: { mount: () => undefined },
  timeline: { resolve: () => [] },
  together: null,
})

const crumbs = () => [...mapRoot.querySelectorAll<HTMLElement>('#ladder .v84crumb')].map((c) => ({ label: c.textContent ?? '', route: c.dataset.v84route ?? '' }))
const here = () => mapRoot.querySelector<HTMLElement>('#ladder .v84crumb.current')?.dataset.v84route ?? ''
const labels = () => crumbs().map((c) => c.label)
const upCrumb = () => crumbs().slice(-2, -1)[0]?.route ?? null

async function until(ok: () => boolean) {
  for (let i = 0; i < 100 && !ok(); i++) await new Promise((r) => setTimeout(r, 50))
}
const settle = () => new Promise((r) => setTimeout(r, 400))
async function open(route: string, expected = route) {
  await handle?.go(route)
  await until(() => here() === expected)
  expect(here()).toBe(expected)
  await settle()
}
async function minus() {
  mapRoot.querySelector<HTMLElement>('#zout')?.click()
  await settle()
  await until(() => !document.querySelector('.v84r-busy'))
}
async function plus() {
  mapRoot.querySelector<HTMLElement>('#zin')?.click()
  await settle()
}
async function minusTo(expected: string) {
  expect(upCrumb()).toBe(expected)
  await minus()
  await until(() => here() === expected)
  expect(here()).toBe(expected)
}

beforeEach(() => {
  location.hash = ''
  history.replaceState(null, '', '/')
  localStorage.clear()
  mounted = null
  loaded = true
  failed = false
  sent = []
  void setAppLocale('zh-TW')
  mapRoot = document.createElement('div')
  document.body.append(mapRoot)
  mapRoot.innerHTML = MARKUP
  handle = startReplica(mapRoot, adapter())
})

afterEach(() => {
  handle?.destroy()
  handle = null
  vi.unstubAllGlobals()
  mapRoot?.remove()
})

describe('星圖', () => {
  it('− stays; + enters the selected region; the breadcrumb is 星圖', async () => {
    await open('city')
    expect(labels()).toEqual(['星圖'])
    await minus()
    expect(here()).toBe('city')
    await plus()
    expect(here()).toBe('city')
    mapRoot.querySelector<SVGElement>('#map .dist[data-id="r_1"] .body')?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await until(() => labels().length === 3)
    await plus()
    await until(() => here() === 'district:r_1')
    expect(here()).toBe('district:r_1')
  }, 30_000)
})

describe('星圖上的區域', () => {
  it('− opens the star map; the breadcrumb is 星圖 / 甲區', async () => {
    await open('district:r_0')
    expect(labels()).toEqual(['星圖', '甲區'])
    await minusTo('city')
  }, 30_000)

  it('+ enters the only node: the refined document', async () => {
    await open('district:r_0')
    await plus()
    await until(() => mounted?.view === 'refined')
    expect(mounted).toMatchObject({ view: 'refined', refined: 'rf1' })
  }, 30_000)

  it('+ on a region with no node opens its source page', async () => {
    await open('district:r_1')
    await plus()
    await until(() => here() === 'shelf:dom_b')
    expect(mounted).toMatchObject({ view: 'shelf', shelf: 'dom_b' })
  }, 30_000)

  it('a click on the open region node opens its source page', async () => {
    await open('district:r_1')
    const node = mapRoot.querySelector<SVGElement>('#map .dist[data-id="r_1"]')
    expect(node?.classList.contains('open')).toBe(true)
    expect(mapRoot.querySelector('#map .dist[data-id="r_0"]')?.classList.contains('open')).toBe(false)
    node?.querySelector('.body')?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await until(() => here() === 'shelf:dom_b')
    expect(mounted).toMatchObject({ view: 'shelf', shelf: 'dom_b' })
  }, 30_000)

  it('connector lines take no clicks, so a click at the region node centre reaches the region, not a refined document', () => {
    // happy-dom does no hit testing, so the CSS rule itself is the check.
    const rule = readFileSync(join(__dirname, 'replica.css'), 'utf8').match(/\.v84r \.tline\{([^}]*)\}/)
    expect(rule?.[1]).toContain('pointer-events:none')
  })
})

const sideOn = () => mapRoot.querySelector('#side .navs .nav[aria-current="page"] span')?.textContent
const composerContext = () => mapRoot.querySelector('#ctx')?.textContent

describe('區域的來源頁', () => {
  it('− opens the Library; + opens the first source; the breadcrumb is 檔案庫 / 乙區, as the sidebar says', async () => {
    await open('shelf:dom_b')
    expect(labels()).toEqual(['檔案庫', '乙區'])
    expect(sideOn()).toBe('檔案庫')
    expect(composerContext()).toBe('關於：乙區')
    await plus()
    await until(() => here() === 'src:s2')
    expect(mounted).toMatchObject({ view: 'src', source: 's2' })
    await open('shelf:dom_b')
    await minusTo('doc:lib')
  }, 30_000)

  it('entered from the star map, it still sits under the Library', async () => {
    await open('district:r_1')
    await plus()
    await until(() => here() === 'shelf:dom_b' && sideOn() === '檔案庫')
    expect(labels()).toEqual(['檔案庫', '乙區'])
    expect(sideOn()).toBe('檔案庫')
  }, 30_000)

  it('最近造訪 names the region and the source, not 區域 or 來源', async () => {
    await open('shelf:dom_b')
    await open('src:s3')
    await open('doc:lib')
    expect([...mapRoot.querySelectorAll('#v84recent .v84recent')].map((b) => b.textContent)).toEqual(['第三份', '乙區', '今天'])
  }, 30_000)
})

describe('一份來源', () => {
  it('− opens its region page; the breadcrumb is 檔案庫 / 甲區 / 第一份', async () => {
    await open('src:s1')
    expect(labels()).toEqual(['檔案庫', '甲區', '第一份'])
    expect(composerContext()).toBe('關於：第一份')
    await minusTo('shelf:dom_a')
  }, 30_000)

  it('+ opens its refined document, and does nothing when it has none', async () => {
    await open('src:s1')
    await plus()
    await until(() => here() === 'refined:rf1')
    expect(mounted).toMatchObject({ view: 'refined', refined: 'rf1' })
    await open('src:s2')
    await plus()
    expect(here()).toBe('src:s2')
  }, 30_000)
})

describe('筆記', () => {
  it('drawn on the map: − opens its source; + does nothing; the breadcrumb ends in 筆記', async () => {
    await open('refined:rf1')
    expect(labels()).toEqual(['檔案庫', '甲區', '第一份', '筆記'])
    expect(sideOn()).toBe('檔案庫')
    expect(composerContext()).toBe('關於：第一份')
    await plus()
    expect(here()).toBe('refined:rf1')
    await minusTo('src:s1')
  }, 30_000)

  it('drawn on the map: 最近造訪 names it as the map does', async () => {
    await open('refined:rf1')
    await open('doc:lib')
    expect(mapRoot.querySelector('#v84recent .v84recent')?.textContent).toBe('第一份')
  }, 30_000)

  it('a refined document not drawn on the map: the composer names its source, not 今天', async () => {
    await open('refined:rf9')
    expect(labels()).toEqual(['檔案庫', '乙區', '第三份', '筆記'])
    expect(composerContext()).toBe('關於：第三份')
    await minusTo('src:s3')
  }, 30_000)
})

describe('a question typed in the composer', () => {
  const ask = (q: string) => {
    const cin = mapRoot.querySelector<HTMLInputElement>('#cin')!
    cin.value = q
    cin.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    return sent.at(-1)
  }

  it('carries the object its 關於 chip names: a source, its refined document\'s source, a region', async () => {
    const cases: [string, unknown][] = [
      ['src:s1', { route: 'src:s1', label: '第一份' }],
      ['refined:rf9', { route: 'src:s3', label: '第三份' }],
      ['shelf:dom_b', { route: 'shelf:dom_b', label: '乙區' }],
      ['district:r_1', { route: 'shelf:dom_b', label: '乙區' }],
    ]
    for (const [route, subject] of cases) {
      await open(route)
      expect(ask('最重要的三個結論是什麼？')).toEqual(['最重要的三個結論是什麼？', subject])
    }
  }, 30_000)

  it('carries no object from a page-level page', async () => {
    for (const route of ['doc:letter', 'doc:lib', 'city']) {
      await open(route)
      expect(ask('今天要做什麼？')).toEqual(['今天要做什麼？', null])
    }
  }, 30_000)
})

describe('檔案庫 and other pages', () => {
  it('the Library home is a top page: 檔案庫, − and + do nothing', async () => {
    await open('doc:lib')
    expect(labels()).toEqual(['檔案庫'])
    await plus()
    expect(here()).toBe('doc:lib')
    expect(mapRoot.querySelector('#zout')?.getAttribute('aria-disabled')).toBe('true')
    await minus()
    expect(here()).toBe('doc:lib')
  }, 30_000)
})

/** happy-dom moves no focus on Tab, so this presses Tab until focus comes round again and moves it as a browser does: to the next control the CSS shows. */
function tabStops() {
  const shown = (el: Element | null): boolean => !el || (getComputedStyle(el).display !== 'none' && shown(el.parentElement))
  const stops = [...mapRoot.querySelectorAll<HTMLElement>('a[href], button, input, textarea, select, [tabindex]')]
    .filter((el) => el.tabIndex >= 0 && !el.matches(':disabled, [inert] *') && getComputedStyle(el).visibility !== 'hidden' && shown(el))
  stops[0].focus()
  for (const next of [...stops.slice(1), stops[0]]) {
    const free = document.activeElement?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }))
    if (free) next.focus()
    expect(document.activeElement, `Tab reaches ${next.outerHTML.slice(0, 80)}`).toBe(next)
  }
  return stops.map((el) => el.id)
}

describe('sidebar pages', () => {
  const zoomShown = () => !mapRoot.querySelector('#zoom')?.hasAttribute('hidden')
  const PAGES: [string, string, string, boolean][] = [
    ['#bToday', '今天', 'doc:letter', false],
    ['#bChats', '對話', 'doc:chats', false],
    ['#bLib', '檔案庫', 'doc:lib', false],
    ['#bSelf', '關於你', 'doc:self', false],
    ['#bMap', '星圖', 'city', true],
    ['#bSettings', '設定', 'doc:settings', false],
  ]

  it.each(PAGES)('%s: the breadcrumb is %s; the zoom control only on the star map', async (button, label, route, zoom) => {
    if (route !== 'doc:letter') await open('city')
    mapRoot.querySelector<HTMLElement>(button)?.click()
    await until(() => here() === route)
    await settle()
    expect(here()).toBe(route)
    expect(labels()).toEqual([label])
    expect(zoomShown()).toBe(zoom)
    expect(mapRoot.querySelector('#ladder .v84label')).toBeNull()
    expect(mapRoot.querySelector('#ladder')?.textContent).not.toContain('縮放層級')
    expect(mapRoot.querySelector('#ladder .v84crumb.current svg')?.outerHTML).toBe(mapRoot.querySelector(`${button} svg`)?.outerHTML)
  }, 30_000)

  it('Library, source and refined pages hide + and −, and Tab cannot land on them', async () => {
    const style = document.createElement('style')
    style.textContent = ['replica.css', '../workspace.css'].map((f) => readFileSync(join(__dirname, f), 'utf8')).join('\n')
    mapRoot.className = 'v84r'
    mapRoot.append(style)
    await open('city')
    expect(tabStops()).toEqual(expect.arrayContaining(['zin', 'zout']))
    for (const route of ['doc:lib', 'src:s1', 'refined:rf1']) {
      await open(route)
      expect(mapRoot.querySelector('#stage')?.classList.contains('lv-doc')).toBe(true)
      expect(zoomShown()).toBe(false)
      const stops = tabStops()
      expect(stops).toContain('bLib')
      expect(stops).not.toContain('zin')
      expect(stops).not.toContain('zout')
    }
  }, 30_000)

  it('the star map, a region and a concept page still show + and −', async () => {
    await open('city')
    expect(zoomShown()).toBe(true)
    await open('district:r_0')
    expect(zoomShown()).toBe(true)
    handle?.destroy()
    mapRoot.innerHTML = MARKUP
    handle = startReplica(mapRoot, { ...adapter(), domains: [{ ...DOMAINS[0], concepts: [{ kind: 'concept', id: 'c_a', label: '概念', n: 1 }] }] })
    await open('district:r_0')
    await plus()
    await until(() => here() === 'topic:rc_c_a')
    expect(here()).toBe('topic:rc_c_a')
    expect(zoomShown()).toBe(true)
  }, 30_000)

  it('the sidebar shows no R or G letter, and G still opens 所有畫面', async () => {
    expect(mapRoot.querySelector('#bReview kbd')).toBeNull()
    expect(mapRoot.querySelector('#v84indexOpen kbd')).toBeNull()
    expect(mapRoot.querySelector('#bFind kbd')?.textContent).toBe('⌘ K')
    expect(mapRoot.querySelector('#bReview')?.textContent).not.toMatch(/\bR\b/)
    expect(mapRoot.querySelector('#v84indexOpen')?.textContent).not.toMatch(/\bG\b/)
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'g', bubbles: true }))
    await until(() => mapRoot.querySelector('#v84index')?.classList.contains('on') === true)
    expect(mapRoot.querySelector('#v84index')?.classList.contains('on')).toBe(true)
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await until(() => mapRoot.querySelector('#v84index')?.classList.contains('on') !== true)
    expect(mapRoot.querySelector('#v84index')?.classList.contains('on')).toBe(false)
  }, 30_000)

  it('the − and + keys do nothing on a page without levels', async () => {
    await open('doc:chats')
    for (const key of ['-', '+']) document.body.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
    await settle()
    expect(here()).toBe('doc:chats')
    await open('district:dom_b', 'district:r_1')
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: '-', bubbles: true }))
    await until(() => here() === 'city')
    expect(here()).toBe('city')
  }, 30_000)

  it('the sidebar has no 真資料 group, settings is its last entry, and 所有畫面 and 最近造訪 use the page icons', async () => {
    expect(mapRoot.querySelector('.v84r-realnav')).toBeNull()
    expect(mapRoot.querySelector('#side')?.textContent).not.toContain('真資料')
    expect([...mapRoot.querySelectorAll('#side .navs .nav')].at(-1)?.id).toBe('bSettings')
    const icon = (sel: string) => mapRoot.querySelector(`${sel} svg`)?.outerHTML
    await open('doc:chats')
    await open('doc:settings')
    expect(icon('#v84recent .v84recent')).toBe(icon('#bChats'))
    await handle?.go('city')
    mapRoot.querySelector<HTMLElement>('#bSelf')?.click()
    const recent = () => [...mapRoot.querySelectorAll('#v84recent .v84recent')].map((b) => b.textContent)
    await until(() => recent()[0] === '星圖')
    expect(recent()).toEqual(['星圖', '設定', '對話'])
    mapRoot.querySelector<HTMLElement>('#v84indexOpen')?.click()
    for (const [route, button] of [['doc:letter', '#bToday'], ['doc:chats', '#bChats'], ['doc:lib', '#bLib'], ['doc:self', '#bSelf'], ['city', '#bMap'], ['doc:settings', '#bSettings']]) {
      expect(icon(`#v84indexList [data-v84nav="${route}"]`), route).toBe(icon(button))
    }
  }, 30_000)

  const recentButtons = () => [...mapRoot.querySelectorAll<HTMLElement>('#v84recent button.v84recent')]
  const routeOf: Record<string, string> = { 今天: 'doc:letter', 對話: 'doc:chats', 關於你: 'doc:self', 設定: 'doc:settings', 星圖: 'city' }

  it('最近造訪 lists a source once, however many of its passages were opened, and never the source showing', async () => {
    await open('src:s1?segment.0004')
    await open('doc:chats')
    await open('src:s1?segment.0057')
    expect(recentButtons().map((b) => b.textContent)).toEqual(['對話', '今天'])
    await open('doc:self')
    expect(recentButtons().map((b) => b.textContent)).toEqual(['第一份', '對話', '今天'])
    recentButtons()[0].click()
    await until(() => here() === 'src:s1?segment.0057')
    expect(here()).toBe('src:s1?segment.0057')
  }, 30_000)

  it('a 最近造訪 button clicked within the sync delay opens the page it names', async () => {
    await open('doc:chats')
    await open('doc:settings')
    mapRoot.querySelector<HTMLElement>('#bSelf')?.click()
    await until(() => here() === 'doc:self')
    const b = recentButtons()[0]
    const label = b.textContent ?? ''
    b.click()
    await until(() => here() === routeOf[label])
    expect(here()).toBe(routeOf[label])
  }, 30_000)

  it('Enter on a focused 最近造訪 button within the sync delay opens the page it names', async () => {
    await open('doc:chats')
    await open('doc:settings')
    mapRoot.querySelector<HTMLElement>('#bSelf')?.click()
    await until(() => here() === 'doc:self')
    const b = recentButtons()[0]
    const label = b.textContent ?? ''
    b.focus()
    b.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    // A browser turns Enter into a click on the focused element; happy-dom does not.
    ;(document.activeElement as HTMLElement).click()
    await until(() => here() === routeOf[label])
    expect(here()).toBe(routeOf[label])
  }, 30_000)

  it('after ←, the current page is in the history, and the second 最近造訪 button opens the page it names (SAI-495)', async () => {
    await open('doc:chats')
    await open('doc:settings')
    await open('doc:self')
    await settle()
    mapRoot.querySelector<HTMLElement>('#v84back')?.click()
    await until(() => here() === 'doc:settings')
    await settle()
    const b = recentButtons()[1]
    const label = b.textContent ?? ''
    b.click()
    await until(() => here() === routeOf[label])
    expect(here()).toBe(routeOf[label])
  }, 30_000)
})

describe('a restart with other regions and sources', () => {
  const recent = () => [...mapRoot.querySelectorAll('#v84recent button')].map((b) => b.textContent)
  let kept: ReturnType<typeof keepForwardEntries>
  beforeEach(() => { kept = keepForwardEntries() })
  afterEach(() => kept.mockRestore())
  const press = async (button: '#v84back' | '#v84forward', expected: string) => {
    await until(() => disabled(button) === false)
    mapRoot.querySelector<HTMLElement>(button)?.click()
    await until(() => here() === expected)
    expect(here()).toBe(expected)
    await settle()
  }
  const disabled = (button: string) => mapRoot.querySelector<HTMLButtonElement>(button)?.disabled
  function restart(domains: ReplicaAdapter['domains'], goneSource = '', over: Partial<ReplicaAdapter> = {}) {
    const trail = handle?.destroy()
    mapRoot.innerHTML = MARKUP
    handle = startReplica(mapRoot, { ...adapter(), domains, library: { ...library, gone: (r) => r.view === 'src' && r.source === goneSource }, ...over }, trail)
  }
  function slowWeek(week: WeeklyReview) {
    let answer = () => {}
    const gate = new Promise<void>((r) => { answer = r })
    return { answer, over: { weekly: { ...adapter().weekly, load: () => gate.then(() => week) } } }
  }
  const endedWeek = { ...emptyWeek, latest_ended_week: '2026-11-02' }
  async function openReview() {
    restart(DOMAINS, '', { weekly: { ...adapter().weekly, load: () => Promise.resolve(endedWeek) } })
    await settle()
    await open('doc:chats')
    await open('doc:review')
  }

  it('drops the pages that are gone, and ← and → step over them from the same place', async () => {
    await open('district:dom_a', 'district:r_0')
    await open('district:dom_b', 'district:r_1')
    await open('src:s1')
    await open('src:s2')
    await open('doc:chats')
    await open('doc:self')
    await press('#v84back', 'doc:chats')

    restart([DOMAINS[1]], 's1')
    await settle()
    expect(here()).toBe('doc:chats')
    expect(recent()).not.toContain('甲區')
    await press('#v84back', 'src:s2')
    await press('#v84back', 'district:r_0')
    expect(labels()).toEqual(['星圖', '乙區'])
    await press('#v84back', 'doc:letter')
    expect(disabled('#v84back')).toBe(true)
    await press('#v84forward', 'district:r_0')
    await press('#v84forward', 'src:s2')
    await press('#v84forward', 'doc:chats')
    await press('#v84forward', 'doc:self')
    expect(disabled('#v84forward')).toBe(true)
  }, 30_000)

  it.each([['src:s1', 'src:s1'], ['district:dom_a', 'district:r_0']])('what a page kept on its history entry is there after a restart and a reload, and not on the next page (%s)', async (route, expected) => {
    // The stand-in above merges the new state into the old one, which is the behaviour under test here.
    kept.mockRestore()
    await open(route, expected)
    const saiKept = { 'claim:1': true }
    history.replaceState({ ...history.state, saiKept }, '', location.hash)
    restart(DOMAINS)
    await settle()
    expect(history.state).toMatchObject({ saiV84: true, saiKept })
    handle?.destroy()
    mapRoot.innerHTML = MARKUP
    handle = startReplica(mapRoot, adapter())
    await until(() => here() === expected)
    await settle()
    expect(here()).toBe(expected)
    expect(history.state).toMatchObject({ saiV84: true, saiKept })
    await open('doc:chats')
    expect(history.state).not.toHaveProperty('saiKept')
  }, 30_000)

  /** A page load. The browser keeps the history and this tab's storage, and the engine gets no trail. */
  async function reload(expected: string, stored: 'kept' | 'lost' | Record<string, unknown> = 'kept') {
    window.dispatchEvent(new Event('pagehide'))
    if (stored === 'lost') sessionStorage.clear()
    if (typeof stored === 'object') sessionStorage.setItem('sai.trail', JSON.stringify({ ...JSON.parse(sessionStorage.getItem('sai.trail')!), ...stored }))
    handle?.destroy()
    mapRoot.innerHTML = MARKUP
    handle = startReplica(mapRoot, adapter())
    await until(() => here() === expected)
    await settle()
    expect(here()).toBe(expected)
  }
  async function browserBack(expected: string) {
    history.back()
    await until(() => here() === expected)
    expect(here()).toBe(expected)
    await settle()
  }

  /** happy-dom has no Navigation API. `hashes` are the addresses the browser holds, `index` the one showing. */
  const browserHolds = (hashes: string[], index: number) =>
    vi.stubGlobal('navigation', { currentEntry: { index }, entries: () => hashes.map((hash) => ({ url: new URL(hash, location.href).href })) })
  const TODAY = '#/today', S1 = '#/library/source/s1', REGION_B = '#/atlas/dom_b', CHATS = '#/conversations'
  /** Today, a source, a region, 對話, then ← twice: the source shows with two pages ahead. */
  async function twoAhead() {
    await open('src:s1')
    await open('district:dom_b', 'district:r_1')
    await open('doc:chats')
    await press('#v84back', 'district:r_1')
    await press('#v84back', 'src:s1')
  }

  it.each<[string, string[]]>([
    ['dropped both', [TODAY, S1]],
    ['has another page in their place', [TODAY, S1, 'http://127.0.0.1:1/other']],
  ])('pages ahead that the browser %s are gone after a page load', async (_, hashes) => {
    await twoAhead()
    browserHolds(hashes, 1)
    await reload('src:s1')
    expect(disabled('#v84forward')).toBe(true)
    await press('#v84back', 'doc:letter')
  }, 30_000)

  it('pages ahead that the browser still holds stay after a page load', async () => {
    await twoAhead()
    browserHolds(['http://127.0.0.1:1/before', TODAY, S1, REGION_B, CHATS], 2)
    await reload('src:s1')
    expect(disabled('#v84forward')).toBe(false)
  }, 30_000)

  it('a browser history that cannot be read leaves the page working, with no page ahead', async () => {
    await twoAhead()
    vi.stubGlobal('navigation', { currentEntry: { index: 1 }, entries: () => { throw new Error('blocked') } })
    await reload('src:s1')
    expect(disabled('#v84forward')).toBe(true)
    await press('#v84back', 'doc:letter')
  }, 30_000)

  it('a typed address that names no page goes back to the page showing, and the next ← leaves it', async () => {
    await open('src:s1')
    await open('src:s2')
    await press('#v84back', 'src:s1')
    location.hash = '#/nowhere'
    window.dispatchEvent(new PopStateEvent('popstate', { state: null }))
    await until(() => location.hash === S1)
    await settle()
    expect(location.hash).toBe(S1)
    expect(here()).toBe('src:s1')
    expect(disabled('#v84forward')).toBe(true)
    await press('#v84back', 'doc:letter')
    expect(location.hash).toBe(TODAY)
  }, 30_000)

  it.each<[string, string]>([['doc:lib', '#/library'], ['city', '#/atlas']])('an address that names no page, typed just after 設定 opened from %s, comes back to 設定', async (from, hash) => {
    await open(from)
    mapRoot.querySelector<HTMLElement>('#bSettings')?.click()
    location.hash = '#/nowhere'
    window.dispatchEvent(new PopStateEvent('popstate', { state: null }))
    // A click writes the page showing into the history at once. An entry after the wrong address would leave → on that address.
    const added = vi.spyOn(history, 'pushState'), clicks = setInterval(() => document.body.click(), 1)
    await until(() => location.hash === '#/settings')
    await settle()
    clearInterval(clicks)
    expect(added).not.toHaveBeenCalled()
    added.mockRestore()
    expect(here()).toBe('doc:settings')
    expect(location.hash).toBe('#/settings')
    await press('#v84back', from)
    expect(location.hash).toBe(hash)
  }, 30_000)

  it('pages ahead that the browser dropped are gone when it shows the page again without a load', async () => {
    await twoAhead()
    browserHolds([TODAY, S1], 1)
    window.dispatchEvent(new Event('pagehide'))
    window.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: true }))
    expect(disabled('#v84forward')).toBe(true)
    expect(sessionStorage.getItem('sai.trail')).toBeNull()
    await press('#v84back', 'doc:letter')
  }, 30_000)

  it.each<[Record<string, unknown>]>([
    [{ items: undefined, recent: undefined }], [{ items: {} }], [{ items: [null] }], [{ items: [{ at: 0 }] }], [{ items: [{ at: '0', s: { kind: 'city' } }] }],
    [{ items: [{ at: 0, s: { kind: 'doc', doc: 'src', ls: 1 } }] }], [{ recent: [null] }], [{ recent: [{ kind: 'other' }] }],
  ])('a stored trail of another shape is dropped: %j', async (wrong) => {
    await open('src:s1')
    await open('src:s2')
    await reload('src:s2', wrong)
    expect(sessionStorage.getItem('sai.trail')).toBeNull()
    expect(disabled('#v84back')).toBe(true)
    await browserBack('src:s1')
    await reload('src:s1')
  }, 30_000)

  it.each<['kept' | 'lost' | Record<string, unknown>, string, string]>([
    ['kept', 'src:s1', 'src:s1'], ['lost', 'src:s1', 'src:s1'], [{ version: 0 }, 'src:s1', 'src:s1'],
    ['kept', 'district:dom_a', 'district:r_0'], ['lost', 'district:dom_a', 'district:r_0'],
  ])('a page opened again after a reload and Back adds one entry, and one Back leaves it (trail %j, from %s)', async (stored, route, from) => {
    await open(route, from)
    const address = location.hash
    await open('src:s2')
    await reload('src:s2', stored)
    await browserBack(from)
    const entries = history.length
    await open('src:s2')
    expect(location.hash).toBe('#/library/source/s2')
    // happy-dom, like a browser, drops the reloaded page ahead before it adds this one.
    expect(history.length).toBe(entries)
    await browserBack(from)
    expect(location.hash).toBe(address)
  }, 30_000)

  it('after a reload ← and → go through the pages from before it, in order', async () => {
    await open('src:s1')
    await open('district:dom_b', 'district:r_1')
    await open('doc:chats')
    await reload('doc:chats')
    expect(disabled('#v84forward')).toBe(true)
    await press('#v84back', 'district:r_1')
    await press('#v84back', 'src:s1')
    await press('#v84back', 'doc:letter')
    expect(disabled('#v84back')).toBe(true)
    await press('#v84forward', 'src:s1')
    await press('#v84forward', 'district:r_1')
    await open('doc:self')
    expect(disabled('#v84forward')).toBe(true)
    await press('#v84back', 'district:r_1')
  }, 30_000)

  it('Back to an entry of another trail goes on from that entry', async () => {
    await open('src:s1')
    await open('src:s2')
    history.replaceState(null, '', location.hash)
    await reload('src:s2')
    await browserBack('src:s1')
    await open('src:s2')
    expect(location.hash).toBe('#/library/source/s2')
    await press('#v84back', 'src:s1')
  }, 30_000)

  it('an address the person types is the next page of the history', async () => {
    await open('src:s1')
    await open('doc:chats')
    history.pushState(null, '', '#/library/source/s1')
    window.dispatchEvent(new PopStateEvent('popstate', { state: null }))
    await until(() => here() === 'src:s1')
    await settle()
    await press('#v84back', 'doc:chats')
    await press('#v84back', 'src:s1')
    await press('#v84back', 'doc:letter')
  }, 30_000)

  it('the page showing goes away: the star map takes its place once', async () => {
    await open('city')
    await open('district:dom_a', 'district:r_0')
    restart([DOMAINS[1]])
    await settle()
    expect(here()).toBe('city')
    expect(recent()).toEqual(['今天'])
    await press('#v84back', 'doc:letter')
    await press('#v84forward', 'city')
    await until(() => disabled('#v84forward') === true)
    expect(disabled('#v84forward')).toBe(true)
  }, 30_000)

  it('the browser back button on a dropped page opens the star map, and ← and → go on from there', async () => {
    await open('district:dom_a', 'district:r_0')
    await open('doc:chats')
    restart([DOMAINS[1]])
    history.back()
    await until(() => here() === 'city')
    expect(here()).toBe('city')
    await settle()
    await press('#v84forward', 'doc:chats')
    await press('#v84back', 'city')
    await press('#v84back', 'doc:letter')
  }, 30_000)

  it('a source page reached again with the browser back button is not added twice by the next restart', async () => {
    await open('src:s1')
    await open('doc:chats')
    restart(DOMAINS, 's1')
    history.back()
    await until(() => here() === 'src:s1')
    await settle()
    restart(DOMAINS)
    await settle()
    await press('#v84forward', 'doc:chats')
  }, 30_000)

  it('週回顧 stays when the map restarts twice before the weekly read answers', async () => {
    await openReview()
    const slow = slowWeek(endedWeek)
    restart(DOMAINS, '', slow.over)
    await settle()
    restart(DOMAINS, '', slow.over)
    await settle()
    slow.answer()
    await settle()
    expect(here()).toBe('doc:review')
    expect(recent()).toEqual(['對話', '今天'])
    await press('#v84back', 'doc:chats')
    await press('#v84forward', 'doc:review')
  }, 30_000)

  it('a person who leaves 週回顧 during a slow weekly read stays where they went, and ← opens 週回顧', async () => {
    await openReview()
    const slow = slowWeek(endedWeek)
    restart(DOMAINS, '', slow.over)
    await settle()
    await open('doc:self')
    await press('#v84back', 'doc:review')
    await press('#v84forward', 'doc:self')
    slow.answer()
    await settle()
    expect(here()).toBe('doc:self')
    expect(recent()).toEqual(['週回顧', '對話', '今天'])
    await press('#v84back', 'doc:review')
    await press('#v84back', 'doc:chats')
    await press('#v84forward', 'doc:review')
    await press('#v84forward', 'doc:self')
  }, 30_000)

  it('a page load on #/review before any week has ended: 今天 takes its place and → stays on after a restart', async () => {
    handle?.destroy()
    handle = null
    history.replaceState(null, '', '#/review')
    const slow = slowWeek(emptyWeek)
    restart(DOMAINS, '', slow.over)
    await settle()
    await open('doc:self')
    slow.answer()
    await settle()
    expect(here()).toBe('doc:self')
    await press('#v84back', 'doc:letter')
    restart(DOMAINS)
    await settle()
    expect(here()).toBe('doc:letter')
    expect(disabled('#v84forward')).toBe(false)
  }, 30_000)

  describe('a page load on #/review before any week has ended', () => {
    let slow: ReturnType<typeof slowWeek>
    beforeEach(async () => {
      handle?.destroy()
      handle = null
      history.replaceState(null, '', '#/review')
      slow = slowWeek(emptyWeek)
      restart(DOMAINS, '', slow.over)
      await settle()
    })

    it('a person who left for 關於你 sees 今天, not 週回顧, in 最近造訪', async () => {
      await open('doc:self')
      expect(recent()).toEqual(['週回顧'])
      slow.answer()
      await settle()
      expect(recent()).toEqual(['今天'])
    }, 30_000)

    it('a person who left for 今天 has 今天 once in the history', async () => {
      await open('doc:letter')
      slow.answer()
      await settle()
      expect(here()).toBe('doc:letter')
      expect(disabled('#v84back')).toBe(true)
      await open('doc:self')
      await press('#v84back', 'doc:letter')
      expect(disabled('#v84back')).toBe(true)
    }, 30_000)

    it('an answer that lands before 關於你 is in the history keeps both pages', async () => {
      await handle?.go('doc:self')
      slow.answer()
      await settle()
      expect(here()).toBe('doc:self')
      await press('#v84back', 'doc:letter')
      await press('#v84forward', 'doc:self')
    }, 30_000)
  })

  it('a region opened from 最近造訪 while the map moves to the Library opens on the redrawn map', async () => {
    await open('district:dom_b', 'district:r_1')
    let stale = false
    restart(DOMAINS, '', { stale: () => stale, restart: () => { setTimeout(() => restart(DOMAINS)) } })
    await open('city')
    mapRoot.querySelector<HTMLElement>('#bLib')?.click()
    stale = true
    await new Promise((r) => setTimeout(r, 150))
    ;[...mapRoot.querySelectorAll<HTMLElement>('#v84recent button')].find((b) => b.textContent === '乙區')?.click()
    const before = mapRoot.querySelector('#map')
    await until(() => mapRoot.querySelector('#map') !== before)
    await settle()
    expect(here()).toBe('district:r_1')
    await press('#v84back', 'city')
  }, 30_000)
})

describe('from a concept to the page of another region', () => {
  const regions: ReplicaAdapter['domains'] = ['a', 'b'].map((k) => ({ id: `dom_${k}`, label: NAMES[`dom_${k}`], count: 1, concepts: [{ kind: 'concept', id: `c_${k}`, label: `概念 ${k}`, n: 1 }] }))
  const onMap = () => mapRoot.querySelector<HTMLElement>('#topicView')?.style.opacity === '0'
  let kept: ReturnType<typeof keepForwardEntries>
  beforeEach(async () => {
    kept = keepForwardEntries()
    handle?.destroy()
    mapRoot.innerHTML = MARKUP
    handle = startReplica(mapRoot, { ...adapter(), domains: regions })
    await open('district:dom_a', 'district:r_0')
  })
  afterEach(() => kept.mockRestore())
  async function regionA() {
    await until(() => here() === 'district:r_0')
    expect(here()).toBe('district:r_0')
    expect(labels()).toEqual(['星圖', '甲區'])
    expect(onMap()).toBe(true)
  }

  it('最近造訪 opens the region', async () => {
    await open('city')
    await open('topic:rc_c_b')
    ;[...mapRoot.querySelectorAll<HTMLElement>('#v84recent button')].find((b) => b.textContent === '甲區')?.click()
    await regionA()
  }, 30_000)

  it('← and → open the region once the concept between the two pages is gone', async () => {
    const press = async (button: string, expected: string) => {
      await until(() => mapRoot.querySelector<HTMLButtonElement>(button)?.disabled === false)
      mapRoot.querySelector<HTMLElement>(button)?.click()
      await until(() => here() === expected)
      expect(here()).toBe(expected)
      await settle()
    }
    for (const route of ['topic:rc_c_a', 'topic:rc_c_b', 'topic:rc_c_a', 'district:r_0']) await open(route)
    await press('#v84back', 'topic:rc_c_a')
    await press('#v84back', 'topic:rc_c_b')
    const trail = handle?.destroy()
    mapRoot.innerHTML = MARKUP
    handle = startReplica(mapRoot, { ...adapter(), domains: [{ ...regions[0], concepts: [] }, regions[1]] }, trail)
    await settle()
    await press('#v84back', 'district:r_0')
    await regionA()
    await press('#v84forward', 'topic:rc_c_b')
    await press('#v84forward', 'district:r_0')
    await regionA()
  }, 30_000)
})

describe('a level button that would do nothing', () => {
  const zin = () => mapRoot.querySelector<HTMLElement>('#zin')!
  const zout = () => mapRoot.querySelector<HTMLElement>('#zout')!

  it('+ on the star map with no region picked is greyed and says to pick one', async () => {
    await open('city')
    expect(zin().getAttribute('aria-disabled')).toBe('true')
    expect(zin().title).toBe('先點一個區域')
    expect(zout().getAttribute('aria-disabled')).toBe('true')
    await open('district:dom_a', 'district:r_0')
    expect(zin().getAttribute('aria-disabled')).toBe('false')
    expect(zin().title).toBe('往內（+）')
    expect(zout().getAttribute('aria-disabled')).toBe('false')
  }, 30_000)

  it('− waits while the Library loads, then walks to the region page', async () => {
    loaded = false
    await open('src:s3')
    expect(zout().getAttribute('aria-disabled')).toBe('true')
    await minus()
    expect(here()).toBe('src:s3')
    loaded = true
    handle?.libraryDrawn()
    expect(zout().getAttribute('aria-disabled')).toBe('false')
    await minusTo('shelf:dom_b')
  }, 30_000)

  it('− falls back to the Library home when the Library load failed', async () => {
    failed = true
    await open('src:s3')
    expect(zout().getAttribute('aria-disabled')).toBe('false')
    await minusTo('doc:lib')
  }, 30_000)
})

describe('the chain as a whole', () => {
  it('repeated − from a refined document walks up one level at a time to the Library home', async () => {
    await open('refined:rf9')
    const seen = [here()]
    for (let i = 0; i < 4; i++) {
      await minus()
      await until(() => here() !== seen[seen.length - 1])
      seen.push(here())
    }
    expect(seen).toEqual(['refined:rf9', 'src:s3', 'shelf:dom_b', 'doc:lib', 'doc:lib'])
  }, 40_000)

  it('← and → are history: back returns to the page viewed before, not the parent', async () => {
    await open('src:s1')
    await open('district:r_1')
    await settle()
    mapRoot.querySelector<HTMLElement>('#v84back')?.click()
    await until(() => here() === 'src:s1')
    expect(here()).toBe('src:s1')
    await until(() => mapRoot.querySelector<HTMLButtonElement>('#v84forward')?.disabled === false)
    mapRoot.querySelector<HTMLElement>('#v84forward')?.click()
    await until(() => here() === 'district:r_1')
    expect(here()).toBe('district:r_1')
  }, 30_000)
})
