/**
 * @vitest-environment happy-dom
 *
 * The sidebar line 「我們一起走了…」 shows what the adapter gives it, or stays hidden. The MOCK switch changes nothing.
 */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter = (over: Partial<ReplicaAdapter>): ReplicaAdapter => ({
  mock: false, dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains: [], links: [], unknowns: [], districts: null, setAutomation: async () => undefined, history: null,
  concept: () => undefined, threads: () => [], openChat: () => undefined, send: () => undefined, search: () => undefined,
  openPanel: () => undefined, startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null }) },
  self: { mount: () => undefined },
  you: [],
  together: null,
  timeline: { load: () => Promise.resolve([]), resolve: () => [], text: (key) => key, lang: () => 'zh-TW' },
  ...over,
})

let root: HTMLElement
let handle: ReplicaHandle | null = null
const since = () => root.querySelector<HTMLElement>('.since')!

beforeEach(() => {
  location.hash = ''; history.replaceState(null, '', '/'); localStorage.clear()
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
})
afterEach(() => { handle?.destroy(); handle = null; root.remove() })

describe('側欄的相處時間', () => {
  it.each([false, true])('is hidden with no record or a failed read (mock %s)', (mock) => {
    handle = startReplica(root, adapter({ mock, together: null }))
    expect(since().hidden).toBe(true)
    expect(since().textContent).toBe('')
    expect(root.textContent).not.toContain('8 個月')
  })

  it.each([false, true])('shows the real line and tooltip with no mark (mock %s)', (mock) => {
    handle = startReplica(root, adapter({ mock, together: { label: '我們一起走了 2 年 2 個月', title: '37 則對話' } }))
    expect(since().hidden).toBe(false)
    expect(since().textContent).toBe('我們一起走了 2 年 2 個月')
    expect(since().title).toBe('37 則對話')
    expect(since().hasAttribute('data-mock')).toBe(false)
    expect(since().querySelector('em')).toBeNull()
  })
})
