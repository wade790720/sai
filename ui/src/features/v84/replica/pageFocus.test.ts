/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, describe, expect, it } from 'vitest'
import type { WeeklyReview } from '../../../lib/runtimeApi'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const emptyWeek: WeeklyReview = {
  week: { start: '2026-11-02', end: '2026-11-08' },
  numbers: { changes: 0, changes_by_kind: {}, empty: true },
  evidence: [],
  latest_ended_week: null,
  summary: null,
}

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
  dev: true,
  text: zhText, dateline: '11 月 8 日 星期日',
  greeting: '早安。',
  todayHTML: '<div class="v84r-real"><h3 class="sh">本週動態</h3><p class="empty">這一週還沒有紀錄。</p><p class="empty"><button type="button" class="d-link d-link-hover d-link-primary" data-go="doc:lib">到檔案庫匯入第一份來源 →</button></p></div>',
  letter: () => ({ props: '', html: '<p class="empty">Sai 還沒有記到任何變化。</p>' }),
  domains: [],
  links: [],
  unknowns: [],
  districts: null,
    concept: () => undefined,
  newChat: () => undefined,
  openChat: () => undefined,
  send: () => undefined,
  search: () => undefined,
  startTour: () => undefined,
  onView: () => undefined,
  onTheme: () => undefined,
  weekly: { load: () => Promise.resolve(emptyWeek), write: () => Promise.reject(new Error('runtime HTTP 502')) },
  library: { mount: () => undefined, crumbs: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  you: [],
  timeline: { resolve: () => [] },
  together: null,
  ...over,
})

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

afterEach(() => {
  handle?.destroy()
  root.remove()
  localStorage.clear()
  history.replaceState(null, '', '#')
})

describe('page focus and names', () => {
  it('keeps the focus in 所有畫面 and the help panel, and gives it back', () => {
    start()
    const opener = root.querySelector<HTMLElement>('#v84indexOpen')!
    const app = root.querySelector<HTMLElement>('#app')!
    opener.focus()
    opener.click()
    expect(document.activeElement?.id).toBe('v84close')
    expect(app.inert).toBe(true)
    root.querySelector<HTMLElement>('#v84close')!.click()
    expect(app.inert).toBe(false)
    expect(document.activeElement).toBe(opener)
    const help = root.querySelector<HTMLElement>('#bHelp')!
    help.focus()
    help.click()
    expect(document.activeElement?.closest('#help')).not.toBeNull()
    document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    expect(document.activeElement).toBe(help)
  })

  it('names the page in the tab and moves a lost focus to its heading', async () => {
    const h = start()
    await h.go('doc:letter')
    await new Promise((r) => setTimeout(r, 400))
    expect(document.title).toBe('今天 · Sai')
    ;(document.activeElement as HTMLElement | null)?.blur()
    await h.go('doc:review')
    await new Promise((r) => setTimeout(r, 700))
    expect(document.title).toBe('週回顧 · Sai')
    expect(document.activeElement?.tagName).toBe('H1')
  })

  it('reads the week again from a failed 週回顧', async () => {
    let down = true
    const h = start({ weekly: { load: () => (down ? Promise.reject(new Error('offline')) : Promise.resolve(emptyWeek)), write: () => Promise.reject(new Error('x')) } })
    await h.go('doc:review')
    await settle()
    down = false
    root.querySelector<HTMLElement>('[data-wkretry]')!.click()
    await settle()
    expect(root.querySelector('[data-wkretry]')).toBeNull()
    expect(root.querySelector('[data-wk="-1"]')).not.toBeNull()
  })

  it('remembers 減少動態 after a reload', () => {
    start()
    const box = () => root.querySelector<HTMLInputElement>('#rmTg')!
    box().checked = true
    box().dispatchEvent(new Event('change', { bubbles: true }))
    handle?.destroy()
    root.remove()
    start()
    expect(box().checked).toBe(true)
    expect(root.classList.contains('rm')).toBe(true)
  })
})
