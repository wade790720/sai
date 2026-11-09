/**
 * @vitest-environment happy-dom
 *
 * 「你認識的你」 saves after a 5-second pause, on blur and when the page goes away; it never overwrites
 * another window's save, keeps the text when a save fails, and does not write unchanged text.
 */
import { act, type ChangeEvent } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import { AboutYouNote, SAVE_PAUSE_MS } from './AboutYouNote'

// The real editor is Tiptap (MarkdownEditor.test.tsx). Here a textarea stands in: same value / onChange contract.
vi.mock('./MarkdownEditor', () => ({
  MarkdownEditor: ({ value, onChange }: { value: string; onChange: (md: string) => void }) => (
    <textarea aria-label="note" value={value} onChange={(e: ChangeEvent<HTMLTextAreaElement>) => onChange(e.target.value)} />
  ),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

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
      if (path === '/v1/about-you/settings') return reply(200, { ok: true, note, reading_enabled: body.reading_enabled, max_chars: 20000 })
      const custom = putReply?.(puts.length)
      if (custom) return reply(custom.status, custom.body)
      note = { markdown: String(body.markdown), version_id: `v${puts.length}` }
      return reply(200, { ok: true, written: true, note: { ...note, updated_at: 'now' } })
    }
    return reply(200, { ok: true, note: note && { ...note, updated_at: 'now' }, reading_enabled: true, max_chars: 20000 })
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

async function type(value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!
  await act(async () => {
    setter.call(area(), value)
    area().dispatchEvent(new Event('input', { bubbles: true }))
  })
}

beforeEach(() => { vi.useFakeTimers() })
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
    const big = '字'.repeat(19990) // 3 bytes each: the JSON body passes 60,000 bytes while under 20,000 characters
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
    // A save in flight: the text is not saved until the runtime answers.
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
    await act(async () => { sw.click() })
    await flush()
    expect(puts.map((p) => [p.path, p.body])).toEqual([['/v1/about-you/settings', { reading_enabled: false }]])
    expect(sw.getAttribute('aria-checked')).toBe('false')
    expect(text()).toContain('Sai 完全不讀這一頁')
  })
})
