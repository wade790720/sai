/**
 * @vitest-environment happy-dom
 *
 * With 「顯示 MOCK」 off the v8.4 screens draw real data only. A block with no backend is one line,
 * 「這一塊還沒做」, and carries data-mock so the switch and these tests can find it.
 */
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const TODO = '這一塊還沒做'

// Words that only the prototype's demo data contains.
const DEMO = [
  'Sai 架構', '半馬', 'SPEC.yaml', 'ADR-', '測試隔離', '系統邊界', '產品設計', '個人財務', '日語', '心率', '報稅',
  '讀了 3 份', '8 個月', '1,204', 'NT$', '昨晚', '有 2 件事想問你', '示範對話', '待歸架', '這週常來', '10 年後', '地形',
  'MOCK · 待補',
]

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
  mock: false,
  dateline: '11 月 8 日 星期日',
  greeting: '早安。',
  todayHTML: '<div class="v84r-real"><h3 class="sh">本週動態</h3><p class="empty">這一週還沒有紀錄。</p><p class="empty"><a class="lnk" data-go="doc:lib">到圖書館匯入第一份來源 →</a></p></div>',
  domains: [],
  concept: () => undefined,
  threads: () => [],
  openChat: () => undefined,
  send: () => undefined,
  search: () => undefined,
  openPanel: () => undefined,
  onView: () => undefined,
  onTheme: () => undefined,
  library: { mount: () => undefined, crumbs: () => [], domainShelf: () => null, palette: () => [], staged: () => 0 },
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

  it('星圖 has no districts, only 「你」 and the empty-state step', async () => {
    const h = start()
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .dist')).toHaveLength(0)
    expect(root.querySelector('#mapside')?.textContent).toContain('星圖上還沒有區域')
    expect(root.querySelector('#mapside [data-go="doc:lib"]')?.textContent).toContain('到圖書館匯入第一份來源')
  })

  it('今天 keeps the real sections and shows 這一塊還沒做 for the letter', async () => {
    const h = start()
    await h.go('doc:letter')
    await settle()
    expect(root.querySelector('#doc')?.textContent).toContain('這一週還沒有紀錄')
    const blocks = visibleMockBlocks(root).map((el) => el.dataset.mock)
    expect(blocks.some((label) => label?.startsWith('今天的信'))).toBe(true)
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

  it('a click on the domain panel shows only real header facts', async () => {
    const h = start({
      domains: [{ id: 'd1', label: '我的領域', count: 3, unit: '個概念', concepts: [] }],
    })
    await h.go('district:r_0')
    await settle()
    const side = root.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('3 個概念')
    expect(side).not.toContain('上次來')
    expect(side).not.toContain('個月')
    expect(side).toContain(TODO)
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
    await h.go('city')
    await settle()
    expect(root.querySelectorAll('#map .dist').length).toBeGreaterThan(5)
    expect(root.querySelector('#map')?.textContent).toContain('這週常來')
    // The same check that passes with the switch off finds the demo here, so it can fail.
    expect(DEMO.filter((word) => visibleText(root).join('\n').includes(word)).length).toBeGreaterThan(5)
  })
})
