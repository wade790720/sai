/**
 * @vitest-environment happy-dom
 *
 * With 「顯示 MOCK」 off the v8.4 screens draw real data only. A block with no backend is one line,
 * 「這一塊還沒做」, and carries data-mock so the switch and these tests can find it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { WorldDistrict } from '../../../lib/runtimeApi'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import type { WeeklyReview } from '../../../lib/runtimeApi'
import { MARKUP } from './markup'

const TODO = '這一塊還沒做'

// Words that only the prototype's demo data contains.
const DEMO = [
  'Sai 架構', '半馬', 'SPEC.yaml', 'ADR-', '測試隔離', '系統邊界', '產品設計', '個人財務', '日語', '心率', '報稅',
  '讀了 3 份', '8 個月', '1,204', 'NT$', '昨晚', '有 2 件事想問你', '示範對話', '待歸架', '這週常來', '10 年後', '地形',
  'MOCK · 待補',
]

const emptyWeek: WeeklyReview = {
  week: { start: '2026-11-02', end: '2026-11-08' },
  numbers: { changes: 0, changes_by_kind: {}, reviews: 0, plans_confirmed: 0, plan_items: 0, plan_items_done: 0, recall_answers: 0, observations: 0, empty: true },
  evidence: [],
  summary: null,
}

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
  mock: false,
  dateline: '11 月 8 日 星期日',
  greeting: '早安。',
  todayHTML: '<div class="v84r-real"><h3 class="sh">本週動態</h3><p class="empty">這一週還沒有紀錄。</p><p class="empty"><a class="lnk" data-go="doc:lib">到圖書館匯入第一份來源 →</a></p></div>',
  letter: () => ({ props: '', html: '<p class="empty">Sai 還沒有記到任何變化。</p>' }),
  domains: [],
  links: [],
  unknowns: [],
  districts: null,
  setAutomation: async () => undefined,
  history: null,
  concept: () => undefined,
  threads: () => [],
  openChat: () => undefined,
  send: () => undefined,
  search: () => undefined,
  startTour: () => undefined,
  openPanel: () => undefined,
  onView: () => undefined,
  onTheme: () => undefined,
  weekly: { load: () => Promise.resolve(emptyWeek), write: () => Promise.reject(new Error('runtime HTTP 502')) },
  library: { mount: () => undefined, crumbs: () => [], domainShelf: () => null, palette: () => [], staged: () => 0 },
  self: { mount: () => undefined },
  ...over,
})

const OFF_SCREEN = '[hidden], #frame, #help, #pal, #cur, #edot, #etag, #hint, #v84index:not(.on), #tour:not(.on), #terrain:not(.on), defs'

/** The text a person can read: skips what the engine hides with a class, the hidden attribute or inline style. */
function visibleText(root: HTMLElement): string[] {
  const out: string[] = []
  const walk = (el: Element) => {
    const style = (el as HTMLElement).style
    if (el.matches(OFF_SCREEN) || style?.display === 'none' || style?.opacity === '0') return
    if (el.id === 'd1' && !root.classList.contains('day1')) return
    for (const node of Array.from(el.childNodes)) {
      if (node.nodeType === 3 && node.textContent?.trim()) out.push(node.textContent.trim())
    }
    for (const child of Array.from(el.children)) walk(child)
  }
  walk(root)
  return out
}

function visibleMockBlocks(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>('[data-mock]')).filter((el) => {
    for (let e: Element | null = el; e && e !== root; e = e.parentElement) {
      const style = (e as HTMLElement).style
      if (e.matches(OFF_SCREEN) || style.display === 'none' || style.opacity === '0') return false
    }
    return !(el.id === 'd1' && !root.classList.contains('day1'))
  })
}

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

beforeEach(() => { location.hash = '' })
afterEach(() => { handle?.destroy(); handle = null; root?.remove() })

describe('「顯示 MOCK」 off, empty SAI_ROOT', () => {
  const screens: [string, string][] = [
    ['今天', 'doc:letter'],
    ['對話', 'doc:chats'],
    ['對話內容', 'chat:c4'],
    ['週回顧', 'doc:review'],
    ['Sai 眼中的你', 'doc:self'],
    ['星圖', 'city'],
    ['區域頁', 'district:none'],
    ['主題頁', 'topic:none'],
    ['圖書館', 'doc:lib'],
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
    for (const block of visibleMockBlocks(root)) expect(block.textContent?.trim()).toBe(TODO)
  })

  it('導覽 button opens the real first-run flow, and the demo tour and 第一天 never start', async () => {
    const startTour = vi.fn()
    history.replaceState(null, '', '/?day1')
    const h = start({ startTour })
    await settle()
    expect(root.classList.contains('day1')).toBe(false)
    root.querySelector<HTMLElement>('#bTour')!.click()
    expect(startTour).toHaveBeenCalledTimes(1)
    expect(root.querySelector('#tour')?.classList.contains('on')).toBe(false)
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

  it('a concept page links to the library topics that hold its versions and claims, with no mock block', async () => {
    const domains = [{ id: 'd1', label: '我的領域', count: 1, unit: '個概念', concepts: [{ id: 'c1', label: '第一個概念', n: 1 }] }]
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
    expect(root.querySelector('#tdoc [data-n="vers"]')?.textContent).toContain('不在任何圖書館主題上')
  })

  it('星圖 has no districts, only 「你」 and the empty-state step', async () => {
    const h = start()
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .dist')).toHaveLength(0)
    expect(root.querySelector('#mapside')?.textContent).toContain('星圖上還沒有區域')
    expect(root.querySelector('#mapside [data-go="doc:lib"]')?.textContent).toContain('到圖書館匯入第一份來源')
  })

  it('今天 draws the letter the adapter gives and no demo letter', async () => {
    const h = start()
    await h.go('doc:letter')
    await settle()
    const doc = root.querySelector('#doc')?.textContent ?? ''
    expect(doc).toContain('這一週還沒有紀錄')
    expect(doc).toContain('Sai 還沒有記到任何變化')
    for (const word of DEMO) expect(doc, word).not.toContain(word)
    expect(visibleMockBlocks(root).some((el) => el.dataset.mock?.startsWith('今天的信'))).toBe(false)
  })

  it('星圖 draws a real domain and nothing from the demo', async () => {
    const h = start({
      domains: [{ id: 'd1', label: '我的領域', count: 3, unit: '個概念', concepts: [{ id: 'c1', label: '第一個概念', n: 2 }] }],
    })
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .dist')).toHaveLength(1)
    expect(root.querySelector('#map .dist')?.textContent).toContain('我的領域')
    const text = visibleText(root).join('\n')
    for (const word of DEMO) expect(text, word).not.toContain(word)
  })

  it('星圖 draws a link only between domains that share a concept, and a ？ for an unanswered question', async () => {
    const dom = (id: string, label: string) => ({ id, label, count: 3, unit: '個概念', concepts: [] })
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
    for (const block of visibleMockBlocks(root)) expect(block.textContent?.trim()).toBe(TODO)
  })

  it('星圖 with no links and no unknowns draws neither', async () => {
    const h = start({ domains: [{ id: 'd1', label: '甲', count: 1, unit: '個概念', concepts: [] }] })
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
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('你問過 3 次')
    expect(side).toContain('把相關資料匯入圖書館')
    expect(side).not.toContain('一起去探索')
  })

  it('a domain panel whose facts could not be read says so and shows no demo block', async () => {
    const h = start({
      domains: [{ id: 'd1', label: '我的領域', count: 3, unit: '個概念', concepts: [] }],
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
const one = { domains: [{ id: 'd1', label: '我的領域', count: 3, unit: '個概念', concepts: [{ id: 'c1', label: '第一個概念', n: 2 }] }] }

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
        opens: [{ k: 'red', title: '第一個概念', n: 2, ref: 'c1' }, { k: 'ask', title: '一個沒答案的問題', n: 3 }, { k: 'pen', title: '另一個主張', ref: 'gone' }],
        opens_more: 4,
      }) },
    })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('一個目標')
    expect(side).toContain('「第一個概念」被挑戰過 2 次')
    expect(side).toContain('問過 3 次，沒有找到來源：一個沒答案的問題')
    expect(side).toContain('主張「另一個主張」還沒確認')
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

describe('「顯示 MOCK」 on', () => {
  it('brings the demo content back with its MOCK marks', async () => {
    const h = start({ mock: true })
    await settle()
    const text = visibleText(root).join('\n')
    expect(text).toContain('今天的信') // sidebar entry and demo letter
    expect(root.querySelector('#doc')?.textContent).toContain('SPEC.yaml')
    expect(root.querySelectorAll('[data-mock]').length).toBeGreaterThan(3)
    expect(root.querySelector('#dayseg')?.hasAttribute('hidden')).toBe(false)
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .dist').length).toBeGreaterThan(5)
    expect(root.querySelector('#map')?.textContent).toContain('這週常來')
    // The same check that passes with the switch off finds the demo here, so it can fail.
    expect(DEMO.filter((word) => visibleText(root).join('\n').includes(word)).length).toBeGreaterThan(5)
  })
})

describe('週回顧 reads the runtime', () => {
  const week: WeeklyReview = {
    week: { start: '2026-11-02', end: '2026-11-08' },
    numbers: { ...emptyWeek.numbers, changes: 2, changes_by_kind: { source_imported: 2 }, reviews: 1, empty: false },
    evidence: [
      { id: 'chg_1', kind: 'change', at: '2026-11-03T10:00:00+00:00', text: 'Imported: 睡眠筆記' },
      { id: 'review:2026-11-03', kind: 'review', at: '2026-11-03', text: '2026-11-03 的每日回顧：完成 2 件' },
    ],
    summary: { sentences: [{ text: '這週匯入了兩份來源。', cites: ['chg_1', 'review:2026-11-03'] }], at: null, route: 'fake/m1', stale: false },
  }
  const never = () => Promise.reject(new Error('unused'))

  it('shows one sentence and one next step for a quiet week, and steps back a week', async () => {
    const loaded: (string | undefined)[] = []
    const h = start({ weekly: { load: (w) => { loaded.push(w); return Promise.resolve(emptyWeek) }, write: never } })
    await h.go('doc:review')
    await settle()
    const doc = root.querySelector('#doc')!
    expect(doc.textContent).toContain('這一週沒有紀錄')
    expect(doc.querySelector('[data-go="doc:lib"]')).not.toBeNull()
    expect(doc.textContent).not.toContain('其餘照 Sai 的建議')
    expect(root.querySelector<HTMLButtonElement>('[data-wk="1"]')!.disabled).toBe(true)
    root.querySelector<HTMLElement>('[data-wk="-1"]')!.click()
    await settle()
    expect(loaded).toEqual([undefined, '2026-10-26'])
  })

  it('draws the numbers, the cited summary and its evidence beside the sentence', async () => {
    const h = start({ weekly: { load: () => Promise.resolve(week), write: never } })
    await h.go('doc:review')
    await settle()
    const doc = root.querySelector('#doc')!
    expect(doc.textContent).toContain('知識有 2 項變動')
    expect(doc.textContent).toContain('匯入來源 2')
    expect(doc.textContent).toContain('這週匯入了兩份來源。')
    const note = root.querySelector('#margin .note[data-for="w0"]')!
    expect(note.textContent).toContain('Imported: 睡眠筆記')
    expect(note.textContent).toContain('每日回顧：完成 2 件')
  })

  it('filters the change counts by what Sai proposed and what the Owner decided', async () => {
    const mixed: WeeklyReview = {
      ...week,
      numbers: { ...week.numbers, changes: 6, changes_by_kind: { source_imported: 1, concept_created: 3, concept_accepted: 1, domain_rejected: 1 } },
    }
    const h = start({ weekly: { load: () => Promise.resolve(mixed), write: never } })
    await h.go('doc:review')
    await settle()
    const doc = () => root.querySelector('#doc')!.textContent
    expect(doc()).toContain('知識有 6 項變動')
    root.querySelector<HTMLElement>('[data-wkf="made"]')!.click()
    expect(doc()).toContain('知識有 3 項變動')
    expect(doc()).toContain('提出概念 3')
    expect(doc()).not.toContain('匯入來源')
    root.querySelector<HTMLElement>('[data-wkf="yes"]')!.click()
    expect(doc()).toContain('採納概念 1')
    expect(doc()).not.toContain('提出概念')
    root.querySelector<HTMLElement>('[data-wkf="no"]')!.click()
    expect(doc()).toContain('拒絕區域 1')
    root.querySelector<HTMLElement>('[data-wkf="all"]')!.click()
    expect(doc()).toContain('知識有 6 項變動')
  })

  it('says so when the chosen event type has no change this week', async () => {
    const h = start({ weekly: { load: () => Promise.resolve(week), write: never } })
    await h.go('doc:review')
    await settle()
    root.querySelector<HTMLElement>('[data-wkf="yes"]')!.click()
    expect(root.querySelector('#doc')!.textContent).toContain('這一類這週沒有變動')
  })

  it('keeps the numbers and says so when the summary cannot be written', async () => {
    const h = start({ weekly: { load: () => Promise.resolve({ ...week, summary: null }), write: () => Promise.reject(new Error('runtime HTTP 502 model_failed')) } })
    await h.go('doc:review')
    await settle()
    root.querySelector<HTMLElement>('#wkwrite')!.click()
    await settle()
    const doc = root.querySelector('#doc')!
    expect(doc.textContent).toContain('這次沒有寫成')
    expect(doc.textContent).toContain('知識有 2 項變動')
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
