/**
 * @vitest-environment happy-dom
 */
import { act, type ChangeEvent } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import { AboutYouNote, DRAFT_PAUSE_MS, SAVE_PAUSE_MS } from './AboutYouNote'

vi.mock('./MarkdownEditor', () => ({
  MarkdownEditor: ({ value, onChange }: { value: string; onChange: (md: string) => void }) => (
    <textarea aria-label="note" value={value} onChange={(e: ChangeEvent<HTMLTextAreaElement>) => onChange(e.target.value)} />
  ),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const TENANT = 'workspace.local-default'
const DRAFT = `sai.aboutYou.draft.${TENANT}`

type Put = { path: string; body: Record<string, unknown>; keepalive?: boolean }

function runtime(start: { markdown: string; version_id: string } | null, putReply?: (n: number) => { status: number; body: unknown }) {
  const puts: Put[] = []
  let note = start
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace(/^https?:\/\/[^/]+/, '')
    const reply = (status: number, body: unknown) => ({ ok: status < 300, status, json: async () => body })
    if (init?.method === 'PUT') {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>
      puts.push({ path, body, keepalive: init.keepalive })
      if (path === '/v1/about-you/settings') return reply(200, { ok: true, tenant_id: TENANT, note, reading_enabled: body.reading_enabled, max_chars: 20000 })
      const custom = putReply?.(puts.length)
      if (custom) return reply(custom.status, custom.body)
      note = { markdown: String(body.markdown), version_id: `v${puts.length}` }
      return reply(200, { ok: true, written: true, note: { ...note, updated_at: 'now' } })
    }
    return reply(200, { ok: true, tenant_id: TENANT, note: note && { ...note, updated_at: 'now' }, reading_enabled: true, max_chars: 20000 })
  })
  vi.stubGlobal('fetch', fetch)
  return { puts, setServer: (n: typeof note) => { note = n } }
}

let root: Root | null = null
let host: HTMLElement | null = null
const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

async function draw() {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(<AboutYouNote />) })
  await flush()
}

const area = () => document.querySelector('textarea') as HTMLTextAreaElement
const text = () => document.body.textContent ?? ''
const button = (label: string) => [...document.querySelectorAll('button')].find((b) => b.textContent?.includes(label)) as HTMLButtonElement | undefined

async function leaveAndReturn() {
  await act(async () => { root?.unmount() })
  host?.remove()
  await flush()
  await draw()
}

async function type(value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!
  await act(async () => {
    setter.call(area(), value)
    area().dispatchEvent(new Event('input', { bubbles: true }))
  })
}

beforeEach(() => { vi.useFakeTimers(); sessionStorage.clear() })
afterEach(async () => {
  await act(async () => { root?.unmount() })
  vi.unstubAllGlobals()
  vi.useRealTimers()
  host?.remove()
  root = null; host = null
})

describe('AboutYouNote', () => {
  it('suggests the six headings on an empty page and writes nothing until one is picked', async () => {
    const { puts } = runtime(null)
    await draw()
    for (const h of ['個性', '信仰', '信念', '目標', '想顯化的事', '最喜歡的電影']) expect(button(h), h).toBeDefined()
    await wait(SAVE_PAUSE_MS * 2)
    expect(puts).toEqual([])
    await act(async () => { button('最喜歡的電影')!.click() })
    expect(area().value).toBe('## 最喜歡的電影')
    expect(button('個性')).toBeUndefined()
    await wait(SAVE_PAUSE_MS - 1)
    expect(puts).toEqual([])
    await wait(1)
    expect(puts.map((p) => p.body)).toEqual([{ markdown: '## 最喜歡的電影', base_version_id: null }])
    expect(text()).toContain('已儲存')
  })

  it('saves on blur with the base version, and does not write unchanged text', async () => {
    const { puts } = runtime({ markdown: '# 目標', version_id: 'v0' })
    await draw()
    await type('# 目標\n\n跑半馬')
    expect(text()).toContain('有變更')
    await act(async () => { area().dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
    await flush()
    expect(puts.map((p) => p.body)).toEqual([{ markdown: '# 目標\n\n跑半馬', base_version_id: 'v0' }])
    await type('# 目標\n\n跑半馬')
    await act(async () => { area().dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
    await wait(SAVE_PAUSE_MS)
    expect(puts).toHaveLength(1)
  })

  it('waits for the open save before it sends what was typed meanwhile, on the new version', async () => {
    const { puts } = runtime({ markdown: 'a', version_id: 'v0' })
    const answer = globalThis.fetch
    let release!: () => void
    const held = new Promise<void>((resolve) => { release = resolve })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const reply = await answer(url, init)
      if (init?.method === 'PUT' && puts.length === 1) await held
      return reply
    }))
    const blur = () => act(async () => { area().dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
    await draw()
    await type('ab')
    await blur()
    await type('abc')
    await blur()
    expect(puts.map((p) => p.body)).toEqual([{ markdown: 'ab', base_version_id: 'v0' }])
    await act(async () => { release() })
    await wait(SAVE_PAUSE_MS)
    expect(puts.map((p) => p.body)).toEqual([{ markdown: 'ab', base_version_id: 'v0' }, { markdown: 'abc', base_version_id: 'v1' }])
    expect(text()).toContain('已儲存')
  })

  it('on 409 keeps my text, tells me, stops saving, and can load the other version', async () => {
    const { puts, setServer } = runtime({ markdown: 'old', version_id: 'v0' },
      () => ({ status: 409, body: { ok: false, error: 'version_conflict', current_version_id: 'v9' } }))
    await draw()
    setServer({ markdown: 'from the other window', version_id: 'v9' })
    await type('mine')
    await wait(SAVE_PAUSE_MS)
    expect(text()).toContain('另一個視窗已經改過這一頁')
    expect(area().value).toBe('mine')
    await type('mine, more')
    await wait(SAVE_PAUSE_MS * 2)
    expect(puts).toHaveLength(1)
    await act(async () => { button('載入另一個視窗的版本')!.click() })
    await flush()
    expect(area().value).toBe('from the other window')
    expect(text()).toContain('已儲存')
  })

  it('over the limit shows a hint, keeps the text and does not save', async () => {
    const { puts } = runtime({ markdown: '', version_id: 'v0' })
    await draw()
    const long = '字'.repeat(20001)
    await type(long)
    await wait(SAVE_PAUSE_MS)
    expect(puts).toEqual([])
    expect(area().value).toBe(long)
    expect(text()).toContain('超過 20,000 字')
  })

  it('a failed save keeps the text and can be retried', async () => {
    const { puts } = runtime({ markdown: '', version_id: 'v0' }, (n) => (n === 1 ? { status: 500, body: { ok: false } } : undefined)!)
    await draw()
    await type('# 信念')
    await wait(SAVE_PAUSE_MS)
    expect(text()).toContain('儲存失敗')
    expect(area().value).toBe('# 信念')
    await act(async () => { button('重試')!.click() })
    await flush()
    expect(puts).toHaveLength(2)
    expect(text()).toContain('已儲存')
  })

  it('saves what is unsaved when the page goes away', async () => {
    const { puts } = runtime({ markdown: '', version_id: 'v0' })
    await draw()
    await type('# 個性')
    await act(async () => { window.dispatchEvent(new Event('pagehide')) })
    await flush()
    expect(puts).toEqual([{ path: '/v1/about-you/note', body: { markdown: '# 個性', base_version_id: 'v0' }, keepalive: true }])
  })

  it('sends a leave-save too large for keepalive as a plain request', async () => {
    const { puts } = runtime({ markdown: '', version_id: 'v0' })
    await draw()
    const big = '字'.repeat(19990)
    await type(big)
    await act(async () => { window.dispatchEvent(new Event('pagehide')) })
    await flush()
    expect(puts.map((p) => [p.body.markdown, p.keepalive])).toEqual([[big, false]])
  })

  it('asks before the tab closes while the text is not saved', async () => {
    const leave = () => {
      const e = new Event('beforeunload', { cancelable: true })
      window.dispatchEvent(e)
      return e.defaultPrevented
    }
    let release = () => {}
    const { setServer } = runtime({ markdown: 'old', version_id: 'v0' }, (n) => {
      if (n === 1) return { status: 409, body: { ok: false, error: 'version_conflict', current_version_id: 'v9' } }
      return undefined!
    })
    await draw()
    expect(leave(), 'saved').toBe(false)
    await type('mine')
    expect(leave(), 'dirty').toBe(true)
    setServer({ markdown: 'theirs', version_id: 'v9' })
    await wait(SAVE_PAUSE_MS)
    expect(text()).toContain('另一個視窗已經改過這一頁')
    expect(leave(), 'conflict').toBe(true)
    await act(async () => { button('載入另一個視窗的版本')!.click() })
    await flush()
    expect(leave(), 'other version loaded').toBe(false)
    await type('字'.repeat(20001))
    expect(leave(), 'too long').toBe(true)
    vi.stubGlobal('fetch', vi.fn(() => new Promise((resolve) => {
      release = () => resolve({ ok: true, status: 200, json: async () => ({ ok: true, written: true, note: { markdown: 'short', version_id: 'v10', updated_at: 'now' } }) })
    })))
    await type('short')
    await wait(SAVE_PAUSE_MS)
    expect(text()).toContain('正在儲存')
    expect(leave(), 'saving').toBe(true)
    await act(async () => { release() })
    await flush()
    expect(leave(), 'saved again').toBe(false)
  })

  it('the reading switch is on by default and turns off', async () => {
    const { puts } = runtime(null)
    await draw()
    const sw = document.querySelector('[role="switch"]') as HTMLButtonElement
    expect(sw.getAttribute('aria-checked')).toBe('true')
    expect(sw.className).toContain('d-toggle')
    expect(sw.closest('label')?.textContent).toBe('回答時參考這一頁')
    await act(async () => { sw.click() })
    await flush()
    expect(puts.map((p) => [p.path, p.body])).toEqual([['/v1/about-you/settings', { reading_enabled: false }]])
    expect(sw.getAttribute('aria-checked')).toBe('false')
    expect(text()).toContain('Sai 完全不讀這一頁')
  })

  it('keeps a refused text across in-app navigation and restores it into the conflict choices', async () => {
    const { puts, setServer } = runtime({ markdown: 'old', version_id: 'v0' },
      () => ({ status: 409, body: { ok: false, error: 'version_conflict', current_version_id: 'v9' } }))
    await draw()
    setServer({ markdown: 'theirs', version_id: 'v9' })
    await type('mine')
    await wait(SAVE_PAUSE_MS)
    expect(text()).toContain('另一個視窗已經改過這一頁')
    await leaveAndReturn()
    expect(area().value).toBe('theirs')
    expect(text()).toContain('上次離開時有一段沒有儲存的內容')
    await wait(SAVE_PAUSE_MS * 2)
    expect(puts).toHaveLength(1)
    await act(async () => { button('恢復未儲存的內容')!.click() })
    expect(area().value).toBe('mine')
    expect(text()).not.toContain('上次離開時有一段沒有儲存的內容')
    expect(text()).toContain('另一個視窗已經改過這一頁')
    await wait(SAVE_PAUSE_MS * 2)
    expect(puts).toHaveLength(1)
  })

  it('restores a draft that started from the saved version and saves it on that version', async () => {
    const { puts } = runtime({ markdown: 'old', version_id: 'v0' })
    sessionStorage.setItem(DRAFT, JSON.stringify({ markdown: 'mine', base_version_id: 'v0' }))
    await draw()
    await act(async () => { button('恢復未儲存的內容')!.click() })
    expect(area().value).toBe('mine')
    expect(text()).toContain('有變更')
    await wait(SAVE_PAUSE_MS)
    expect(puts.map((p) => p.body)).toEqual([{ markdown: 'mine', base_version_id: 'v0' }])
    expect(text()).toContain('已儲存')
  })

  it('restoring a draft after another window saved opens the conflict choices and keeps my text on request', async () => {
    const { puts } = runtime({ markdown: 'theirs', version_id: 'v9' })
    sessionStorage.setItem(DRAFT, JSON.stringify({ markdown: 'mine', base_version_id: 'v0' }))
    await draw()
    await act(async () => { button('恢復未儲存的內容')!.click() })
    expect(area().value).toBe('mine')
    expect(text()).toContain('另一個視窗已經改過這一頁')
    await wait(SAVE_PAUSE_MS * 2)
    await act(async () => { window.dispatchEvent(new Event('pagehide')) })
    await flush()
    expect(puts).toEqual([])
    expect(JSON.parse(sessionStorage.getItem(DRAFT)!)).toEqual({ v: 1, markdown: 'mine', base_version_id: 'v0' })
    await act(async () => { button('保留我的版本')!.click() })
    await flush()
    expect(puts.map((p) => p.body)).toEqual([{ markdown: 'mine', base_version_id: 'v9' }])
    expect(text()).toContain('已儲存')
  })

  it('treats a draft in the old plain-text format as of unknown version', async () => {
    const { puts } = runtime({ markdown: 'old', version_id: 'v0' })
    sessionStorage.setItem(DRAFT, 'mine')
    await draw()
    await act(async () => { button('恢復未儲存的內容')!.click() })
    expect(area().value).toBe('mine')
    expect(text()).toContain('另一個視窗已經改過這一頁')
    expect(JSON.parse(sessionStorage.getItem(DRAFT)!)).toEqual({ v: 1, markdown: 'mine' })
    await wait(SAVE_PAUSE_MS * 2)
    expect(puts).toEqual([])
  })

  it('typing while the offer is open saves the typing and keeps the older draft on offer', async () => {
    const { puts } = runtime({ markdown: 'old', version_id: 'v0' })
    sessionStorage.setItem(DRAFT, JSON.stringify({ markdown: 'earlier', base_version_id: 'v0' }))
    await draw()
    await type('old, and new typing')
    expect(text()).toContain('上次離開時有一段沒有儲存的內容')
    expect(button('恢復未儲存的內容')!.disabled).toBe(true)
    await wait(DRAFT_PAUSE_MS)
    expect(JSON.parse(sessionStorage.getItem(`${DRAFT}.offered`)!).drafts).toEqual([{ markdown: 'earlier', base_version_id: 'v0' }])
    expect(JSON.parse(sessionStorage.getItem(DRAFT)!)).toEqual({ v: 1, markdown: 'old, and new typing', base_version_id: 'v0' })
    await wait(SAVE_PAUSE_MS)
    expect(puts.map((p) => p.body)).toEqual([{ markdown: 'old, and new typing', base_version_id: 'v0' }])
    expect(button('恢復未儲存的內容')!.disabled).toBe(false)
    await act(async () => { button('恢復未儲存的內容')!.click() })
    expect(text()).toContain('另一個視窗已經改過這一頁')
    expect(area().value).toBe('earlier')
  })

  it('keeps typing refused while an offer is open, and keeps the offer across loading the other version', async () => {
    runtime({ markdown: 'old', version_id: 'v0' }, (n) =>
      (n === 1 ? { status: 409, body: { ok: false, error: 'version_conflict', current_version_id: 'v9' } } : undefined)!)
    sessionStorage.setItem(DRAFT, JSON.stringify({ markdown: 'earlier', base_version_id: 'v0' }))
    await draw()
    await type('typed while offered')
    await wait(SAVE_PAUSE_MS)
    expect(text()).toContain('另一個視窗已經改過這一頁')
    expect(JSON.parse(sessionStorage.getItem(DRAFT)!).markdown).toBe('typed while offered')
    await act(async () => { button('載入另一個視窗的版本')!.click() })
    expect(text()).toContain('上次離開時有一段沒有儲存的內容')
    expect(JSON.parse(sessionStorage.getItem(`${DRAFT}.offered`)!).drafts.map((d: { markdown: string }) => d.markdown)).toEqual(['earlier'])
    await act(async () => { button('捨棄')!.click() })
    expect(sessionStorage.getItem(`${DRAFT}.offered`)).toBeNull()
  })

  it('offers typing left unsaved while an older offer was open, after that offer is answered', async () => {
    runtime({ markdown: 'old', version_id: 'v0' }, (n) =>
      (n === 1 ? { status: 409, body: { ok: false, error: 'version_conflict', current_version_id: 'v9' } } : undefined)!)
    sessionStorage.setItem(DRAFT, JSON.stringify({ markdown: 'earlier', base_version_id: 'v0' }))
    await draw()
    await type('typed while offered')
    await wait(SAVE_PAUSE_MS)
    await leaveAndReturn()
    expect(area().value).not.toBe('typed while offered')
    expect(JSON.parse(sessionStorage.getItem(`${DRAFT}.offered`)!).drafts.map((d: { markdown: string }) => d.markdown))
      .toEqual(['earlier', 'typed while offered'])
    await act(async () => { button('捨棄')!.click() })
    expect(text()).toContain('上次離開時有一段沒有儲存的內容')
    expect(JSON.parse(sessionStorage.getItem(`${DRAFT}.offered`)!).drafts.map((d: { markdown: string }) => d.markdown)).toEqual(['earlier'])
  })

  it('writes the draft after a pause, and at once when the page unmounts', async () => {
    runtime({ markdown: 'old', version_id: 'v0' }, () => ({ status: 500, body: { ok: false } }))
    await draw()
    await type('o')
    await type('ol, typed')
    expect(sessionStorage.getItem(DRAFT)).toBeNull()
    await act(async () => { root?.unmount() })
    root = null
    expect(JSON.parse(sessionStorage.getItem(DRAFT)!)).toEqual({ v: 1, markdown: 'ol, typed', base_version_id: 'v0' })
  })

  it('keeps an over-the-limit text across in-app navigation until it is discarded', async () => {
    runtime({ markdown: 'old', version_id: 'v0' })
    await draw()
    const long = '字'.repeat(20001)
    await type(long)
    await leaveAndReturn()
    expect(area().value).toBe('old')
    await act(async () => { button('捨棄')!.click() })
    expect(area().value).toBe('old')
    expect(sessionStorage.getItem(DRAFT)).toBeNull()
    await leaveAndReturn()
    expect(text()).not.toContain('上次離開時有一段沒有儲存的內容')
  })

  it('drops the draft after a save lands and after loading the other version', async () => {
    const { setServer } = runtime({ markdown: 'old', version_id: 'v0' }, (n) =>
      (n === 2 ? { status: 409, body: { ok: false, error: 'version_conflict', current_version_id: 'v9' } } : undefined)!)
    await draw()
    await type('first')
    await wait(DRAFT_PAUSE_MS)
    expect(JSON.parse(sessionStorage.getItem(DRAFT)!)).toEqual({ v: 1, markdown: 'first', base_version_id: 'v0' })
    await wait(SAVE_PAUSE_MS)
    expect(text()).toContain('已儲存')
    expect(sessionStorage.getItem(DRAFT)).toBeNull()
    setServer({ markdown: 'theirs', version_id: 'v9' })
    await type('second')
    await wait(SAVE_PAUSE_MS)
    expect(JSON.parse(sessionStorage.getItem(DRAFT)!)).toEqual({ v: 1, markdown: 'second', base_version_id: 'v1' })
    await act(async () => { button('載入另一個視窗的版本')!.click() })
    await flush()
    expect(sessionStorage.getItem(DRAFT)).toBeNull()
  })

  it('does not offer a draft that matches the saved page', async () => {
    sessionStorage.setItem(DRAFT, 'old')
    runtime({ markdown: 'old', version_id: 'v0' })
    await draw()
    expect(text()).not.toContain('上次離開時有一段沒有儲存的內容')
    expect(sessionStorage.getItem(DRAFT)).toBeNull()
  })

  it('works when the browser blocks storage', async () => {
    const blocked = () => { throw new DOMException('blocked', 'SecurityError') }
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked)
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked)
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(blocked)
    const { puts } = runtime({ markdown: '', version_id: 'v0' })
    await draw()
    await type('# 目標')
    await wait(SAVE_PAUSE_MS)
    expect(puts).toHaveLength(1)
    expect(text()).toContain('已儲存')
    vi.restoreAllMocks()
  })
})
