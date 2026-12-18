/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { WorldDistrict } from '../../../lib/runtimeApi'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import type { WeeklyReview } from '../../../lib/runtimeApi'
import { MARKUP } from './markup'

const DEMO = [
  'Sai 架構', '半馬', 'SPEC.yaml', 'ADR-', '測試隔離', '系統邊界', '產品設計', '個人財務', '日語', '心率', '報稅',
  '讀了 3 份', '8 個月', '1,204', 'NT$', '昨晚', '有 2 件事想問你', '示範對話', '這週常來',
  'MOCK', '這一塊還沒做', '這個回答怎麼來的', '思考軌跡', '進度弧',
]

const emptyWeek: WeeklyReview = {
  week: { start: '2026-11-02', end: '2026-11-08' },
  numbers: { changes: 0, changes_by_kind: {}, reviews: 0, plans_confirmed: 0, plan_items: 0, plan_items_done: 0, recall_answers: 0, observations: 0, empty: true },
  evidence: [],
  latest_ended_week: null,
  summary: null,
}

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
  dev: true,
  text: zhText, dateline: '11 月 8 日 星期日',
  greeting: '早安。',
  todayHTML: '<div class="v84r-real"><h3 class="sh">本週動態</h3><p class="empty">這一週還沒有紀錄。</p><p class="empty"><a class="d-link d-link-hover d-link-primary" data-go="doc:lib">到檔案庫匯入第一份來源 →</a></p></div>',
  letter: () => ({ props: '', html: '<p class="empty">Sai 還沒有記到任何變化。</p>' }),
  domains: [],
  links: [],
  unknowns: [],
  districts: null,
  setAutomation: async () => undefined,
  history: null,
  concept: () => undefined,
  newChat: () => undefined,
  openChat: () => undefined,
  send: () => undefined,
  search: () => undefined,
  startTour: () => undefined,
  onView: () => undefined,
  onTheme: () => undefined,
  weekly: { load: () => Promise.resolve(emptyWeek), write: () => Promise.reject(new Error('runtime HTTP 502')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  you: [],
  timeline: { resolve: () => [] },
  together: null,
  ...over,
})

const OFF_SCREEN = '[hidden], #help, #pal, #hint, #v84index:not(.on), #terrain:not(.on), defs'

function visibleText(root: HTMLElement, skip = OFF_SCREEN): string[] {
  const out: string[] = []
  const walk = (el: Element) => {
    const style = (el as HTMLElement).style
    if (el.matches(skip) || style?.display === 'none' || style?.opacity === '0') return
    for (const node of Array.from(el.childNodes)) {
      if (node.nodeType === 3 && node.textContent?.trim()) out.push(node.textContent.trim())
    }
    for (const child of Array.from(el.children)) walk(child)
  }
  walk(root)
  return out
}

const MARKS = '[data-mock], .v84r-todo, .v84r-mockblock, .v84r-mockchip'

let root: HTMLElement
let handle: ReplicaHandle | null = null

function start(over: Partial<ReplicaAdapter> = {}) {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
  handle = startReplica(root, adapter(over))
  return handle
}

const settle = () => new Promise((r) => setTimeout(r, 30))

beforeEach(() => { location.hash = ''; history.replaceState(null, '', '/'); localStorage.clear() })
afterEach(() => { handle?.destroy(); handle = null; root?.remove() })

describe('empty SAI_ROOT', () => {
  const screens: [string, string][] = [
    ['今天', 'doc:letter'],
    ['對話', 'doc:chats'],
    ['對話內容', 'chat:c4'],
    ['週回顧', 'doc:review'],
    ['關於你', 'doc:self'],
    ['星圖', 'city'],
    ['區域頁', 'district:none'],
    ['主題頁', 'topic:none'],
    ['檔案庫', 'doc:lib'],
    ['第一天', 'day1'],
    ['第一次導覽', 'tour:first'],
  ]

  it.each(screens)('%s shows no demo content', async (_name, route) => {
    const h = start()
    await settle()
    await h.go(route)
    await settle()
    const text = visibleText(root).join('\n')
    for (const word of DEMO) expect(text, word).not.toContain(word)
    expect(root.querySelector(MARKS)).toBeNull()
  })

  it('今天 puts no 還沒做 mark beside the finished letter', async () => {
    start()
    await settle()
    const margin = root.querySelector('#margin')!
    expect(margin.hasAttribute('data-mock')).toBe(false)
    expect(margin.textContent).not.toContain('這一塊還沒做')
  })

  it('導覽 button opens the real first-run flow, and the demo tour and 第一天 never start', async () => {
    const startTour = vi.fn()
    history.replaceState(null, '', '/?day1')
    const h = start({ startTour })
    await settle()
    expect(root.classList.contains('day1')).toBe(false)
    root.querySelector<HTMLElement>('#bTour')!.click()
    expect(startTour).toHaveBeenCalledTimes(1)
    await h.go('tour:all')
    await h.go('day1')
    expect(startTour).toHaveBeenCalledTimes(2)
    expect(root.classList.contains('day1')).toBe(false)
    history.replaceState(null, '', '/')
  })

  it('所有畫面 lists one real 導覽 entry and no demo journey', async () => {
    start()
    await settle()
    ;(root.querySelector('#v84indexOpen') as HTMLElement).click()
    await settle()
    const entries = Array.from(root.querySelectorAll('#v84indexList [data-v84nav^="tour:"], #v84indexList [data-v84nav="day1"]')).map((e) => e.getAttribute('data-v84nav'))
    expect(entries).toEqual(['tour:first'])
    expect(root.querySelector('#v84indexList')?.textContent).toContain('第一次導覽')
  })

  it('a concept page links to the Library regions that hold its versions and claims, with no mock block', async () => {
    const domains = [{ id: 'd1', label: '我的領域', count: 1, concepts: [{ id: 'c1', label: '第一個概念', n: 1 }] }]
    const page = (shelves: { label: string; go: string }[] | null) => ({ label: '第一個概念', description: '', confirmed: false, sources: [], shelves })
    let h = start({ domains, concept: () => page([{ label: '邊界', go: 'shelf:11' }]) })
    await h.go('topic:rc_c1')
    await settle()
    const sec = root.querySelector('#tdoc [data-n="vers"]')
    expect(sec?.querySelector('[data-go]')?.getAttribute('data-go')).toBe('shelf:11')
    expect(sec?.textContent).toContain('邊界')
    expect(root.querySelector('#tdoc [data-mock]')).toBeNull()
    h.destroy(); root.remove()
    h = start({ domains, concept: () => page([]) })
    await h.go('topic:rc_c1')
    await settle()
    expect(root.querySelector('#tdoc [data-n="vers"]')?.textContent).toContain('還沒有區域')
  })

  it('a concept page keeps 星圖 marked in the sidebar', async () => {
    const domains = [{ id: 'd1', label: '我的領域', count: 1, concepts: [{ id: 'c1', label: '第一個概念', n: 1 }] }]
    const h = start({ domains })
    await h.go('topic:rc_c1')
    await settle()
    expect(root.querySelector('#bMap')?.classList.contains('on')).toBe(true)
  })

  it('星圖 has no districts, only 「你」 and the empty-state step', async () => {
    const h = start()
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .dist')).toHaveLength(0)
    expect(root.querySelector('#mapside')?.textContent).toContain('星圖上還沒有區域')
    expect(root.querySelector('#mapside [data-go="doc:lib"]')?.textContent).toContain('到檔案庫匯入第一份來源')
  })

  it('今天 draws the letter the adapter gives and no demo letter', async () => {
    const h = start()
    await h.go('doc:letter')
    await settle()
    const doc = root.querySelector('#doc')?.textContent ?? ''
    expect(doc).toContain('這一週還沒有紀錄')
    expect(doc).toContain('Sai 還沒有記到任何變化')
    for (const word of DEMO) expect(doc, word).not.toContain(word)
    expect(root.querySelector(MARKS)).toBeNull()
  })

  it('星圖 draws a real domain and nothing from the demo', async () => {
    const h = start({
      domains: [{ id: 'd1', label: '我的領域', count: 3, concepts: [{ id: 'c1', label: '第一個概念', n: 2 }] }],
    })
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .dist')).toHaveLength(1)
    expect(root.querySelector('#map .dist')?.textContent).toContain('我的領域')
    const text = visibleText(root).join('\n')
    for (const word of DEMO) expect(text, word).not.toContain(word)
  })

  it('星圖 draws a link only between domains that share a concept, and a ？ for an unanswered question', async () => {
    const dom = (id: string, label: string) => ({ id, label, count: 3, concepts: [] })
    const h = start({
      domains: [dom('d1', '甲'), dom('d2', '乙'), dom('d3', '丙')],
      links: [
        { a: 'd1', b: 'd2', count: 2, since: '2026-03-05', concepts: [{ id: 'k1', label: '共用概念一' }, { id: 'k2', label: '共用概念二' }] },
        { a: 'd1', b: 'gone', count: 1, since: '2026-03-05', concepts: [{ id: 'k3', label: '不該畫' }] },
      ],
      unknowns: [{ id: 'u.x', question: '兩個人能不能共用一台電腦', asked: 2, near: 'd3' }],
    })
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .bridge')).toHaveLength(1)
    expect(root.querySelectorAll('#map .neb')).toHaveLength(1)
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('甲 ↔ 乙')
    expect(side).toContain('2 個共用概念')
    expect(side).toContain('共用概念一、共用概念二')
    expect(side).toContain('還沒走到的地方')
    expect(side).toContain('問過 2 次')
    expect(side).not.toContain('不該畫')
    const text = visibleText(root).join('\n')
    for (const word of DEMO) expect(text, word).not.toContain(word)
    expect(root.querySelector(MARKS)).toBeNull()
  })

  it('星圖 with no links and no unknowns draws neither', async () => {
    const h = start({ domains: [{ id: 'd1', label: '甲', count: 1, concepts: [] }] })
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .bridge, #map .neb')).toHaveLength(0)
    expect(root.querySelector('#mapside')?.textContent).not.toContain('還沒走到的地方')
  })

  it('an unknown with no matching domain hangs from the centre and opens a real panel', async () => {
    const h = start({ unknowns: [{ id: 'u.x', question: '完全沒有的主題', asked: 3, near: '' }] })
    await h.go('city')
    await settle()
    ;(root.querySelector('#map .neb') as SVGElement).dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await settle()
    const side = root.querySelector('#mapside')!
    expect(side.textContent).toContain('你問過 3 次')
    expect(side.textContent).toContain('把相關資料匯入檔案庫')
    expect(side.textContent).toContain('一起去探索')
    expect(side.textContent).toContain('我來補資料')
    expect(side.querySelector('[data-mock]')).toBeNull()
    expect(side.querySelector('[data-testid="v84-frontier-acts"]')).not.toBeNull()
  })

  it('a domain panel whose facts could not be read says so and shows no demo block', async () => {
    const h = start({
      domains: [{ id: 'd1', label: '我的領域', count: 3, concepts: [] }],
    })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('3 個概念')
    expect(side).not.toContain('上次來')
    expect(side).toContain('細節讀不到')
    expect(side).not.toContain('Sai 在這裡可以')
    expect(root.querySelector('#mapside [data-mock]')).toBeNull()
  })
})

const month = (offset: number) => {
  const d = new Date()
  d.setMonth(d.getMonth() - offset, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}
const iso = (daysAgo: number) => new Date(Date.now() - daysAgo * 864e5).toISOString()
const district = (over: Partial<WorldDistrict> = {}): WorldDistrict => ({
  sources: 5, since: iso(70), last_seen: iso(0), months: [{ month: month(2), sources: 1 }, { month: month(1), sources: 3 }, { month: month(0), sources: 5 }],
  month: { sources_added: 2, concepts_new: 4 }, tidy: 0, goals: [], opens: [], opens_more: 0, automation: 'suggest', ...over,
})
const one = { domains: [{ id: 'd1', label: '我的區域', count: 3, sources: 5, concepts: [{ id: 'c1', label: '第一個概念', n: 2 }] }] }

describe('區域頁 with stored facts', () => {
  it('draws growth from the months, the header from the dates, and no MOCK mark', async () => {
    const h = start({ ...one, districts: { d1: district() } })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('5 份來源')
    expect(side).toContain('已 2 個月')
    expect(side).toContain('上次有新內容：今天')
    expect(side).toContain('這個月多了 2 份來源，提出 4 個概念。')
    expect(side).toContain('目前還沒有任何功能照它動作')
    expect(side).not.toContain('我直接整理')
    expect(root.querySelectorAll('#mapside .spark rect')).toHaveLength(3)
    expect(side).not.toContain('MOCK')
    expect(root.querySelector('#mapside [data-mock]')).toBeNull()
    const text = visibleText(root).join('\n')
    for (const word of DEMO) expect(text, word).not.toContain(word)
  })

  it('leaves out goals and open items when none are stored, and says growth needs time with one month', async () => {
    const h = start({ ...one, districts: { d1: district({ months: [{ month: month(0), sources: 5 }], month: { sources_added: null, concepts_new: 0 } }) } })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).not.toContain('它在幫你')
    expect(side).not.toContain('還沒解決')
    expect(root.querySelector('#mapside .spark')).toBeNull()
    expect(side).toContain('過一個月就看得到它長大的樣子')
    expect(side).toContain('這個月還沒有新增概念。')
    expect(side).toContain('Sai 在這裡可以')
  })

  it('lists goals and open items, and links an item to its concept only when the concept has a page', async () => {
    const h = start({
      ...one,
      districts: { d1: district({
        goals: ['一個目標'],
        opens: [{ k: 'red', title: '第一個概念', n: 2, ref: 'c1' }, { k: 'ask', title: '一個沒答案的問題', n: 3 }],
        opens_more: 4,
      }) },
    })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('一個目標')
    expect(side).toContain('「第一個概念」被挑戰過 2 次')
    expect(side).toContain('問過 3 次，沒有找到來源：一個沒答案的問題')
    expect(side).toContain('還有 4 件')
    expect(Array.from(root.querySelectorAll('#mapside .opens [data-go]')).map((e) => e.getAttribute('data-go'))).toEqual(['topic:rc_c1'])
  })

  it('saves the automation level and keeps it; a failed save puts the old level back and says so', async () => {
    const saved: string[] = []
    const facts = district({ automation: 'tell' })
    let fail = false
    const h = start({ ...one, districts: { d1: facts }, setAutomation: async (id, level) => { if (fail) throw new Error('x'); saved.push(`${id}:${level}`) } })
    await h.go('district:r_0')
    await settle()
    const pressed = () => Array.from(root.querySelectorAll('#auto button')).map((b) => b.getAttribute('aria-pressed'))
    expect(pressed()).toEqual(['false', 'true', 'false'])
    ;(root.querySelectorAll('#auto button')[2] as HTMLElement).click()
    await settle()
    expect(saved).toEqual(['d1:do'])
    expect(pressed()).toEqual(['false', 'false', 'true'])
    fail = true
    ;(root.querySelectorAll('#auto button')[0] as HTMLElement).click()
    await settle()
    expect(pressed()).toEqual(['false', 'false', 'true'])
    expect(root.querySelector('#mapside')?.textContent).toContain('沒有存成')
  })

  it('a late failure of an older save does not undo a newer choice', async () => {
    const rejects: Array<() => void> = []
    const h = start({ ...one, districts: { d1: district({ automation: 'suggest' }) }, setAutomation: () => new Promise<void>((_, rej) => { rejects.push(() => rej(new Error('x'))) }) })
    await h.go('district:r_0')
    await settle()
    const pressed = () => Array.from(root.querySelectorAll('#auto button')).map((b) => b.getAttribute('aria-pressed'))
    ;(root.querySelectorAll('#auto button')[2] as HTMLElement).click()
    ;(root.querySelectorAll('#auto button')[1] as HTMLElement).click()
    rejects[0]()
    await settle()
    expect(pressed()).toEqual(['false', 'true', 'false'])
    expect(root.querySelector('#mapside')?.textContent).not.toContain('沒有存成')
  })

  it('asks about 做了再告訴我 only with a real number, and the answer saves the level', async () => {
    const saved: string[] = []
    const none = start({ ...one, districts: { d1: district({ tidy: 0 }) } })
    await none.go('district:r_0')
    await settle()
    expect(root.querySelector('#mapside .nudge')).toBeNull()
    none.destroy()
    root.remove()
    const h = start({ ...one, districts: { d1: district({ tidy: 3 }) }, setAutomation: async (id, level) => { saved.push(`${id}:${level}`) } })
    await h.go('district:r_0')
    await settle()
    expect(root.querySelector('#mapside .nudge')?.textContent).toContain('3 次整理')
    ;(root.querySelector('[data-nd="yes"]') as HTMLElement).click()
    await settle()
    expect(saved).toEqual(['d1:tell'])
    expect(root.querySelector('#mapside .nudge')).toBeNull()
  })
})

describe('real data on every screen', () => {
  const dom = (id: string, label: string) => ({ id, label, count: 3, concepts: [{ id: `c-${id}`, label: `${label}的概念`, n: 2 }] })
  const real: Partial<ReplicaAdapter> = {
    domains: [dom('d1', '我的領域'), dom('d2', '另一個領域')],
    links: [{ a: 'd1', b: 'd2', count: 2, since: '2026-03-05', concepts: [{ id: 'k1', label: '共用概念' }] }],
    unknowns: [{ id: 'u.x', question: '還答不好的問題', asked: 2, near: 'd2' }],
    districts: { d1: district(), d2: district() },
    concept: () => ({ label: '我的領域的概念', description: '真的描述', confirmed: true, sources: [{ label: '真的來源' }], shelves: [{ label: '邊界', go: 'shelf:11' }] }),
    letter: () => ({ props: '<div class="props"><span>讀了 1 份新來源</span></div>', html: '<p class="para">真的一句信。</p>' }),
  }
  const finished: [string, string][] = [
    ['今天', 'doc:letter'],
    ['對話', 'doc:chats'],
    ['週回顧', 'doc:review'],
    ['關於你', 'doc:self'],
    ['星圖', 'city'],
    ['區域頁', 'district:r_0'],
    ['主題頁', 'topic:rc_c-d1'],
    ['檔案庫', 'doc:lib'],
    ['第一次導覽', 'tour:first'],
  ]

  it.each(finished)('%s shows real data with no demo and no mark', async (_name, route) => {
    const h = start(real)
    await settle()
    await h.go(route)
    await settle()
    for (const word of DEMO) expect(visibleText(root).join('\n'), word).not.toContain(word)
    expect(root.querySelector(MARKS)).toBeNull()
  })

  it.each([
    ['#doc', 'doc:letter'], ['#doc', 'doc:review'], ['#doc', 'doc:self'], ['#tdoc', 'topic:rc_c-d1'], ['#margin', 'doc:letter'], ['#tmargin', 'topic:rc_c-d1'],
  ])('%s on %s has no dashed box', async (selector, route) => {
    const h = start(real)
    await settle()
    await h.go(route)
    await settle()
    expect(root.querySelector(`${selector}[data-mock]`)).toBeNull()
    expect(root.querySelector(`${selector} [data-mock]`)).toBeNull()
  })

  it('星圖 draws only real knowledge-side domains, links and unknowns, each with no box', async () => {
    const h = start(real)
    await settle()
    await h.go('city')
    await settle()
    expect(Array.from(root.querySelectorAll('#map .dist:not(.you)')).map((d) => d.querySelector('.dl')?.textContent)).toEqual(['我的領域', '另一個領域'])
    expect(root.querySelectorAll('#map .bridge')).toHaveLength(1)
    expect(root.querySelectorAll('#map .neb')).toHaveLength(1)
    expect(root.querySelectorAll('#map .serve')).toHaveLength(0)
  })

  it('an empty workspace still says so', async () => {
    const h = start()
    await settle()
    await h.go('city')
    await settle()
    expect(root.querySelector('#mapside')?.textContent).toContain('星圖上還沒有區域')
    expect(root.querySelector('#map')?.textContent).toContain('近 · 關係深')
    expect(root.querySelector('#map g[data-mock="軌道距離"]')).toBeNull()
  })

  it('draws the map and terrain with no box, the sidebar has no timeline, and 對話 has no answer diagram', async () => {
    const h = start(real)
    await settle()
    await h.go('city')
    await settle()
    expect(root.querySelector('#map g[data-mock="軌道距離"]')).toBeNull()
    expect(root.querySelector('#map')?.textContent).toContain('近 · 關係深')
    expect(root.querySelector('#map')?.textContent).not.toContain('這週常來')
    expect(root.querySelector('#mapside')?.textContent).toContain('畫法')
    expect(root.querySelector('#mapside .v84r-mockblock[data-mock="星圖的軌道距離、畫法"]')).toBeNull()
    expect(root.querySelector('#tl')).toBeNull()
    expect(root.querySelector('#side')?.textContent ?? '').not.toContain('我們的時間線')
    expect(root.querySelector('#side')?.textContent ?? '').not.toContain('載入更早')
    expect(root.querySelector('#side')?.textContent ?? '').not.toContain('還開著的')
    expect(root.querySelector('#terrain')?.hasAttribute('data-mock')).toBe(false)
    ;(root.querySelector('#vmode [data-vm="terrain"]') as HTMLElement).click()
    await settle()
    expect(root.querySelector('#terrain')?.classList.contains('on')).toBe(true)
    expect(root.querySelector('#terrain')?.hasAttribute('data-mock')).toBe(false)
    expect(root.querySelector('#mapside #vmode')?.closest('[data-mock]')).toBeNull()
    expect(root.querySelector('#mapside')?.textContent).toContain('地形：山體面積是知識存量')
    await h.go('doc:chats')
    await settle()
    expect(root.querySelector('#composer')?.hasAttribute('hidden')).toBe(true)
    expect(root.querySelector('#doc')?.textContent).not.toContain('這個回答怎麼來的')
    expect(root.querySelector('#doc .agraph, #doc .steps, #doc svg.ag')).toBeNull()
    expect(root.querySelector(MARKS)).toBeNull()
  })

  it('區域頁 keeps the automation choice and shows no demo of what it would do', async () => {
    const h = start(real)
    await settle()
    await h.go('district:r_0')
    await settle()
    expect(root.querySelectorAll('#auto button')).toHaveLength(3)
    expect(root.querySelector('#mapside')?.textContent).not.toContain('每件事都先問你')
    expect(root.querySelector(MARKS)).toBeNull()
  })

  it('未知的邊界 shows the real question and real explore buttons with no mock box', async () => {
    const h = start(real)
    await settle()
    await h.go('city')
    await settle()
    ;(root.querySelector('#map .neb') as SVGElement).dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await settle()
    const side = root.querySelector('#mapside')!
    expect(side.textContent).toContain('你問過 2 次')
    expect(side.textContent).toContain('一起去探索')
    expect(side.textContent).toContain('我來補資料')
    expect(side.textContent).not.toContain('不重要')
    expect(side.textContent).not.toContain('NT$1.2')
    expect(side.querySelector('[data-mock]')).toBeNull()
    expect(side.querySelector('[data-testid="v84-frontier-acts"] [data-fx="go"]')).not.toBeNull()
  })

  it('一起去探索 opens a research chat and hides the frontier after reload', async () => {
    const send = vi.fn()
    const h = start({ ...real, send })
    await settle()
    await h.go('city')
    await settle()
    ;(root.querySelector('#map .neb') as SVGElement).dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await settle()
    root.querySelector<HTMLElement>('[data-fx="go"]')!.click()
    await settle()
    expect(send).toHaveBeenCalledWith('幫我研究：還答不好的問題')
    expect(root.querySelectorAll('#map .neb:not(.hidden)')).toHaveLength(0)
    expect(JSON.parse(localStorage.getItem('sai.frontier.done.v1') || '{}')).toEqual({ 'u.x': 'explored' })
    handle?.destroy(); handle = null; root.remove()
    const again = start({ ...real, send })
    await settle()
    await again.go('city')
    await settle()
    expect(root.querySelectorAll('#map .neb:not(.hidden)')).toHaveLength(0)
    expect(root.querySelector('#mapside')?.textContent).not.toContain('還沒走到的地方')
  })

  it('我來補資料 opens the library and does not call send', async () => {
    const send = vi.fn()
    const h = start({ ...real, send })
    await settle()
    await h.go('city')
    await settle()
    ;(root.querySelector('#map .neb') as SVGElement).dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await settle()
    root.querySelector<HTMLElement>('[data-fx="add"]')!.click()
    await settle()
    expect(send).not.toHaveBeenCalled()
    expect(JSON.parse(localStorage.getItem('sai.frontier.done.v1') || '{}')).toEqual({ 'u.x': 'importing' })
    expect(root.classList.contains('doc') || root.dataset.view === 'doc' || !!root.querySelector('#v85lib, #doc .lib, [data-n="lib"]')).toBe(true)
  })

  it('the screen index lists each page without a data-status tag', async () => {
    start(real)
    await settle()
    ;(root.querySelector('#v84indexOpen') as HTMLElement).click()
    await settle()
    const row = (route: string) => root.querySelector(`#v84indexList [data-v84nav="${route}"]`)?.textContent ?? ''
    expect(row('doc:letter')).toContain('今天')
    expect(row('doc:chats')).toContain('對話')
    expect(row('doc:settings')).toContain('設定')
    expect(row('panel:review')).toBe('')
    expect(root.querySelector('#v84indexList [data-v84nav="panel:knowledge"]')).toBeNull()
    expect(root.querySelector('#v84indexList')?.textContent).not.toContain('知識地圖')
    expect(row('panel:settings')).toBe('')
    expect(root.querySelector('#v84indexList')?.textContent).not.toContain('真資料')
    expect(root.querySelector('#v84index')?.textContent).not.toContain('MOCK')
    expect(row('topic:r_0')).toBe('')
    expect(root.querySelector('#v84indexList [data-v84nav="day1"]')).toBeNull()
    expect(root.querySelector('#v84indexList [data-v84nav^="chat:"]')).toBeNull()
  })
})

describe('週回顧 reads the runtime', () => {
  const week: WeeklyReview = {
    week: { start: '2026-11-02', end: '2026-11-08' },
    numbers: { ...emptyWeek.numbers, changes: 2, changes_by_kind: { source_imported: 2 }, reviews: 1, empty: false },
    latest_ended_week: null,
    evidence: [
      { id: 'chg_1', kind: 'change', change_kind: 'source_imported', subject_id: 's1', subject_kind: 'source', refs: [], at: '2026-11-03T10:00:00+00:00', text: 'Imported: 睡眠筆記' },
      { id: 'review:2026-11-03', kind: 'review', at: '2026-11-03', text: '2026-11-03 的每日回顧：完成 2 件' },
    ],
    summary: { sentences: [{ text: '這週匯入了兩份來源。', cites: ['chg_1', 'review:2026-11-03'] }], at: null, route: 'fake/m1', stale: false },
  }
  const never = () => Promise.reject(new Error('unused'))
  const opens = {
    ...adapter().timeline,
    resolve: (rows: readonly { id: string; kind: string }[]) => rows.map((r) => ({
      id: r.id, at: '', kind: r.kind,
      name: r.kind === 'source_imported' ? '睡眠筆記' : r.kind === 'concept_created' ? '概念 c' : r.kind === 'library_restructured' ? '檔案庫' : null,
      go: r.kind === 'domain_rejected' ? null : `go:${r.id}`,
    })),
  }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 18, 12, 0, 0))
  })
  afterEach(() => { vi.useRealTimers() })

  it('shows one sentence and one next step for a quiet week, and steps back a week', async () => {
    const loaded: (string | undefined)[] = []
    const h = start({ weekly: { load: (w) => { loaded.push(w); return Promise.resolve(emptyWeek) }, write: never } })
    await h.go('doc:review')
    await settle()
    const doc = root.querySelector('#doc')!
    expect(doc.textContent).toContain('11/2–11/8')
    expect(doc.textContent).toContain('沒有紀錄')
    expect(doc.textContent).not.toContain('這一週')
    expect(doc.querySelector('[data-go="doc:lib"]')).not.toBeNull()
    expect(doc.textContent).not.toContain('其餘照 Sai 的建議')
    expect(root.querySelector<HTMLButtonElement>('[data-wk="1"]')!.disabled).toBe(true)
    root.querySelector<HTMLElement>('[data-wk="-1"]')!.click()
    await settle()
    expect(loaded).toEqual([undefined, undefined, '2026-10-26'])
  })

  it('calls the current week 這一週 and the previous week 上一週 with its dates', async () => {
    const shown = async (startDay: string, endDay: string) => {
      handle?.destroy()
      root?.remove()
      const h = start({ weekly: { load: () => Promise.resolve({ ...emptyWeek, week: { start: startDay, end: endDay } }), write: never } })
      await h.go('doc:review')
      await settle()
      return root.querySelector('#doc')!
    }
    const heading = async (startDay: string, endDay: string) => (await shown(startDay, endDay)).querySelector('h1')!.textContent
    expect(await heading('2026-12-14', '2026-12-20')).toBe('這一週')
    expect(await heading('2026-12-07', '2026-12-13')).toBe('上一週')
    expect((await shown('2026-12-07', '2026-12-13')).textContent).toContain('12/7–12/13')
    vi.setSystemTime(new Date(2026, 11, 14, 12, 0, 0))
    expect(await heading('2026-12-14', '2026-12-20')).toBe('這一週')
    expect(await heading('2026-12-07', '2026-12-13')).toBe('上一週')
    vi.setSystemTime(new Date(2026, 11, 13, 12, 0, 0))
    expect(await heading('2026-12-07', '2026-12-13')).toBe('這一週')
    expect(await heading('2026-11-30', '2026-12-06')).toBe('上一週')
    vi.setSystemTime(new Date(2026, 0, 4, 12, 0, 0))
    const crossing = await shown('2025-12-29', '2026-01-04')
    expect(crossing.querySelector('h1')!.textContent).toBe('這一週')
    expect(crossing.textContent).toContain('2025/12/29–2026/1/4')
    expect(await heading('2025-12-22', '2025-12-28')).toBe('上一週')
  })

  it('lists the source you can open, and not a tally of changes', async () => {
    const h = start({ weekly: { load: () => Promise.resolve(week), write: never }, timeline: opens })
    await h.go('doc:review')
    await settle()
    const doc = root.querySelector('#doc')!
    expect(doc.textContent).toContain('匯入來源')
    expect(doc.textContent).toContain('睡眠筆記')
    expect(doc.querySelector('[data-go="go:chg_1"]')).not.toBeNull()
    expect(doc.textContent).not.toContain('知識有')
    expect(doc.textContent).not.toContain('項變動')
    expect(doc.textContent).toContain('這週匯入了兩份來源。')
    const note = root.querySelector('#margin .note[data-for="w0"]')!
    expect(note.textContent).toContain('Imported: 睡眠筆記')
    expect(note.textContent).toContain('每日回顧：完成 2 件')
  })

  it('opens proposed concepts and a finished library job, and drops a change that does not open', async () => {
    const mixed: WeeklyReview = {
      ...week,
      numbers: { ...week.numbers, changes: 6, changes_by_kind: { source_imported: 1, concept_created: 1, library_restructured: 1, domain_rejected: 1 }, reviews: 0 },
      evidence: [
        { id: 's', kind: 'change', change_kind: 'source_imported', subject_id: 's1', at: '2026-11-03T10:00:00+00:00', text: 'Imported' },
        { id: 'c', kind: 'change', change_kind: 'concept_created', subject_id: 'c1', at: '2026-11-04T10:00:00+00:00', text: 'Concept' },
        { id: 'j', kind: 'change', change_kind: 'library_restructured', subject_id: 's1', at: '2026-11-05T10:00:00+00:00', text: 'Reorg' },
        { id: 'n', kind: 'change', change_kind: 'domain_rejected', subject_id: 'd1', at: '2026-11-06T10:00:00+00:00', text: 'Rejected' },
      ],
    }
    const h = start({ weekly: { load: () => Promise.resolve(mixed), write: never }, timeline: opens })
    await h.go('doc:review')
    await settle()
    const doc = root.querySelector('#doc')!
    expect(doc.textContent).toContain('提出概念')
    expect(doc.textContent).toContain('整理檔案庫')
    expect(doc.querySelector('[data-go="go:n"]')).toBeNull()
    expect(doc.textContent).not.toContain('知識有')
    expect(doc.querySelector('[data-wkf]')).toBeNull()
  })

  it('keeps the openable row and says so when the summary cannot be written', async () => {
    const h = start({ weekly: { load: () => Promise.resolve({ ...week, summary: null }), write: () => Promise.reject(new Error('runtime HTTP 502 model_failed')) }, timeline: opens })
    await h.go('doc:review')
    await settle()
    root.querySelector<HTMLElement>('#wkwrite')!.click()
    await settle()
    const doc = root.querySelector('#doc')!
    expect(doc.textContent).toContain('這次沒有寫成')
    expect(doc.querySelector('[data-go="go:chg_1"]')).not.toBeNull()
    expect(doc.textContent).not.toContain('知識有')
  })
})

describe('global shortcuts', () => {
  const press = (target: Element, key: string) => target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))

  it('ignore keys typed in a textarea, and still fire elsewhere', async () => {
    const onTheme = vi.fn()
    const load = vi.fn(() => Promise.resolve(emptyWeek))
    start({ onTheme, weekly: { load, write: () => Promise.reject(new Error('x')) } })
    await settle()
    onTheme.mockClear(); load.mockClear()
    const area = document.createElement('textarea')
    root.append(area)
    for (const k of ['t', 'r', '/']) press(area, k)
    await settle()
    expect(onTheme).not.toHaveBeenCalled()
    expect(load).not.toHaveBeenCalled()
    expect(root.querySelector('#pal')?.classList.contains('on')).toBe(false)
    press(document.body, 't')
    expect(onTheme).toHaveBeenCalledTimes(1)
  })
})

describe('週回顧 appears after a finished week', () => {
  const ended = { ...emptyWeek, latest_ended_week: '2026-11-02' }
  const loads = (data: WeeklyReview) => ({ load: () => Promise.resolve(data), write: () => Promise.reject(new Error('x')) })
  const entries = () => ({
    side: root.querySelector<HTMLElement>('#bReview')!,
    hint: root.querySelector<HTMLElement>('#composer .hint')!,
    keys: Array.from(root.querySelectorAll<HTMLElement>('#help .keys')).at(-1)!,
  })
  const press = (key: string) => document.body.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
  const hasReview = async () => {
    root.querySelector<HTMLElement>('#bFind')!.click()
    const input = root.querySelector<HTMLInputElement>('#palIn')!
    input.value = '週回顧'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await settle()
    return Array.from(root.querySelectorAll('#palList li')).some((li) => li.textContent?.startsWith('週回顧'))
  }

  it('hides every entry in a production build until the runtime reports a finished week', async () => {
    start({ dev: false, weekly: loads(emptyWeek) })
    await settle()
    const { side, hint, keys } = entries()
    expect(side.hidden).toBe(true)
    expect(hint.querySelector<HTMLElement>('[data-weekly]')!.hidden).toBe(true)
    expect(keys.querySelector<HTMLElement>('[data-weekly]')!.hidden).toBe(true)
    expect(Array.from(root.querySelectorAll<HTMLElement>('#help li[data-weekly]')).every((li) => li.hidden)).toBe(true)
    press('r')
    await settle()
    expect(root.querySelector('#doc')!.textContent).not.toContain('週回顧 ·')
    expect(await hasReview()).toBe(false)
    expect(root.querySelector('#v84indexList')!.textContent).not.toContain('週回顧')
  })

  it('opens the finished week and drops NEW once the person has looked', async () => {
    const loaded: (string | undefined)[] = []
    start({ dev: false, weekly: { load: (w) => { loaded.push(w); return Promise.resolve(ended) }, write: () => Promise.reject(new Error('x')) } })
    await settle()
    const { side } = entries()
    expect(side.hidden).toBe(false)
    expect(side.querySelector<HTMLElement>('.v84r-newchip')!.hidden).toBe(false)
    expect(side.classList.contains('v84r-reveal')).toBe(true)
    side.click()
    await new Promise((r) => setTimeout(r, 400))
    expect(loaded.at(-1)).toBe('2026-11-02')
    expect(side.querySelector<HTMLElement>('.v84r-newchip')!.hidden).toBe(true)
    expect(await hasReview()).toBe(true)
  })

  it('shows 週回顧 in the sidebar when the first read fails and a later one answers', async () => {
    history.replaceState(null, '', '#/review')
    const loaded: (string | undefined)[] = []
    const load = (w?: string) => {
      loaded.push(w)
      return loaded.length === 1 ? Promise.reject(new Error('offline')) : Promise.resolve(ended)
    }
    start({ dev: false, weekly: { load, write: () => Promise.reject(new Error('x')) } })
    await new Promise((r) => setTimeout(r, 400))
    const { side } = entries()
    expect(side.hidden).toBe(false)
    expect(loaded).toEqual([undefined, undefined, '2026-11-02'])
    expect(side.querySelector<HTMLElement>('.v84r-newchip')!.hidden).toBe(true)
    expect(root.querySelector('#doc')!.textContent).toContain('週回顧 · 11/2–11/8')
  })

  it('opens 今天 when the first read fails and a later one says no week has ended', async () => {
    history.replaceState(null, '', '#/review')
    let n = 0
    start({ dev: false, weekly: { load: () => (n++ ? Promise.resolve(emptyWeek) : Promise.reject(new Error('offline'))), write: () => Promise.reject(new Error('x')) } })
    await new Promise((r) => setTimeout(r, 400))
    expect(entries().side.hidden).toBe(true)
    expect(location.hash).toBe('#/today')
  })

  it('plays the entrance once per new week and keeps NEW after a reload', async () => {
    start({ dev: false, weekly: loads(ended) })
    await settle()
    handle!.destroy(); root.remove()
    start({ dev: false, weekly: loads(ended) })
    await settle()
    const { side } = entries()
    expect(side.querySelector<HTMLElement>('.v84r-newchip')!.hidden).toBe(false)
    expect(side.classList.contains('v84r-reveal')).toBe(false)
  })

  it('keeps 週回顧 once a week has ended, and shows NEW again for a newer week', async () => {
    localStorage.setItem('sai-weekly-seen', '2026-11-02')
    start({ dev: false, weekly: loads(ended) })
    await settle()
    expect(entries().side.hidden).toBe(false)
    expect(entries().side.querySelector<HTMLElement>('.v84r-newchip')!.hidden).toBe(true)
    handle!.destroy(); root.remove()
    start({ dev: false, weekly: loads({ ...ended, latest_ended_week: '2026-11-09' }) })
    await settle()
    expect(entries().side.querySelector<HTMLElement>('.v84r-newchip')!.hidden).toBe(false)
  })

  it('leaves the page alone when R or the map intake is used while the week is hidden', async () => {
    history.replaceState(null, '', '/?weekly=locked')
    start({ dev: true, weekly: loads(ended) })
    await settle()
    root.querySelector<HTMLElement>('#bLib')!.click()
    await new Promise((r) => setTimeout(r, 400))
    const doc = () => root.querySelector('#doc')!.innerHTML
    const before = doc()
    press('r')
    await new Promise((r) => setTimeout(r, 400))
    expect(doc()).toBe(before)
  })

  it('lets 下一週 reach the current week from NEW and stops there', async () => {
    const loaded: (string | undefined)[] = []
    const load = (w?: string) => {
      loaded.push(w)
      const start = w ?? '2026-11-09'
      return Promise.resolve({ ...ended, week: { start, end: start === '2026-11-09' ? '2026-11-15' : '2026-11-08' } })
    }
    start({ dev: false, weekly: { load, write: () => Promise.reject(new Error('x')) } })
    await settle()
    entries().side.click()
    await new Promise((r) => setTimeout(r, 400))
    const next = () => root.querySelector<HTMLButtonElement>('[data-wk="1"]')!
    expect(root.querySelector('#doc')!.textContent).toContain('週回顧 · 11/2–11/8')
    expect(next().disabled).toBe(false)
    next().click()
    await new Promise((r) => setTimeout(r, 400))
    expect(root.querySelector('#doc')!.textContent).toContain('週回顧 · 11/9–11/15')
    expect(next().disabled).toBe(true)
    next().click()
    await new Promise((r) => setTimeout(r, 400))
    expect(loaded.at(-1)).toBe('2026-11-09')
  })

  it.each([
    ['fails', () => Promise.reject(new Error('down'))],
    ['has no week', () => Promise.resolve({} as WeeklyReview)],
  ])('keeps 下一週 out of the future when the start-up response %s', async (_, boot) => {
    history.replaceState(null, '', '/?weekly=new')
    let first = true
    const load = (w?: string) => {
      if (first) { first = false; return boot() }
      return Promise.resolve({ ...emptyWeek, week: { start: w!, end: w! } })
    }
    start({ dev: true, weekly: { load, write: () => Promise.reject(new Error('x')) } })
    await settle()
    entries().side.click()
    await new Promise((r) => setTimeout(r, 400))
    expect(root.querySelector('#doc')!.textContent).toContain('週回顧 ·')
    expect(root.querySelector<HTMLButtonElement>('[data-wk="1"]')!.disabled).toBe(true)
  })

  it('opens #/review on today while the week is hidden', async () => {
    location.hash = '#/review'
    start({ dev: false, weekly: loads(emptyWeek) })
    await settle()
    await settle()
    expect(location.hash).toBe('#/today')
  })

  it('always shows in development and simulates the two states with ?weekly', async () => {
    start({ dev: true, weekly: loads(emptyWeek) })
    await settle()
    expect(entries().side.hidden).toBe(false)
    expect(entries().side.querySelector<HTMLElement>('.v84r-newchip')!.hidden).toBe(true)
    handle!.destroy(); root.remove()
    history.replaceState(null, '', '/?weekly=locked')
    start({ dev: true, weekly: loads(ended) })
    await settle()
    expect(entries().side.hidden).toBe(true)
    handle!.destroy(); root.remove()
    history.replaceState(null, '', '/?weekly=new')
    start({ dev: true, weekly: loads(emptyWeek) })
    await settle()
    expect(entries().side.hidden).toBe(false)
    expect(entries().side.querySelector<HTMLElement>('.v84r-newchip')!.hidden).toBe(false)
  })

  it('ignores ?weekly in a production build', async () => {
    history.replaceState(null, '', '/?weekly=locked')
    start({ dev: false, weekly: loads(ended) })
    await settle()
    expect(entries().side.hidden).toBe(false)
    handle!.destroy(); root.remove()
    history.replaceState(null, '', '/?weekly=new')
    start({ dev: false, weekly: loads(emptyWeek) })
    await settle()
    expect(entries().side.hidden).toBe(true)
  })
})

describe('週回顧 is a sidebar page', () => {
  it('its breadcrumb is Sai / 週回顧 and it has no zoom control', async () => {
    const h = start()
    await settle()
    await h.go('doc:review')
    for (let i = 0; i < 40 && root.querySelector('#ladder .v84crumb.current')?.getAttribute('data-v84route') !== 'doc:review'; i++) await new Promise((r) => setTimeout(r, 50))
    expect([...root.querySelectorAll('#ladder .v84crumb')].map((c) => c.textContent)).toEqual(['Sai', '週回顧'])
    expect(root.querySelector('#zoom')?.hasAttribute('hidden')).toBe(true)
    expect(root.querySelector('#ladder .v84crumb.current svg')?.outerHTML).toBe(root.querySelector('#bReview svg')?.outerHTML)
  })
})

describe('developer information', () => {
  const userText = () => visibleText(root, OFF_SCREEN).join('\n')

  it.each([['production', false], ['developer', true]])('%s mode: no 真資料 tag or version anywhere; status notes only in developer mode', async (_mode, dev) => {
    const h = start({ dev })
    await settle()
    for (const route of ['doc:letter', 'doc:chats', 'city', 'district:none', 'topic:none', 'doc:lib']) {
      await h.go(route)
      await settle()
      expect(userText(), route).not.toContain('真資料')
      expect(root.querySelector('.v84r-realchip, .v84r-partchip'), route).toBeNull()
    }
    await h.go('city')
    await settle()
    expect(root.querySelector('#mapside .v84r-status, #stage .v84r-status') !== null).toBe(dev)

    root.querySelector<HTMLElement>('#v84indexOpen')?.click()
    await settle()
    const drawer = root.querySelector('#v84index')?.textContent ?? ''
    expect(drawer).not.toMatch(/v8\.|V8\.4|SAI INTELLIGENCE|真資料/)
    expect(root.querySelectorAll('#v84index .v84r-status')).toHaveLength(dev ? 1 : 0)
    expect(root.querySelector('#v84index [data-v84nav="doc:settings"]')?.textContent).toContain('設定')
  })
})
