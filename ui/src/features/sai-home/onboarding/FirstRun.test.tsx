/**
 * @vitest-environment happy-dom
 *
 * The first-run flow: tour → 連結社群 → 個人脈絡 → model key. Fetch is stubbed; nothing leaves the test.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import { ToastProvider } from '../shell/Toast'
import { FirstRun } from './FirstRun'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Call = { method: string; url: string; body: unknown; headers: Record<string, string> }
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })

const inventoried = { id: 'col_1', name: '', status: 'INVENTORIED', file_count: 3, items: [], summary: { readable: 3, personal: [] } }
const confirmed = { ...inventoried, status: 'CONFIRMED', summary: { readable: 3, personal: ['a', 'b', 'c'] } }

let root: Root | null = null
let host: HTMLElement | null = null
let calls: Call[] = []

function stub(over: (url: string, method: string) => ReturnType<typeof json> | undefined = () => undefined) {
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body ?? null
    calls.push({ method, url, body, headers: (init?.headers ?? {}) as Record<string, string> })
    const custom = over(url, method)
    if (custom) return custom
    if (url.endsWith('/v1/providers')) return json({ ok: true, providers: [] })
    if (url.endsWith('/v1/collections')) return json({ ok: true, collection: { ...inventoried, status: 'OPEN' } }, 201)
    if (url.endsWith('/v1/attachments')) return json({ ok: true }, 201)
    if (url.endsWith('/inventory')) return json({ ok: true, collection: inventoried })
    if (url.endsWith('/release')) return json({ ok: true, collection: inventoried, failed: [], growth: [] })
    if (url.endsWith('/confirm')) return json({ ok: true, collection: confirmed })
    if (url.endsWith('/v1/context')) return json({ ok: true, item: { id: 'ctx_1' } })
    if (url.endsWith('/v1/first-run')) return json({ ok: true, done: true })
    return json({ ok: true })
  }))
}

async function draw(onDone = () => undefined) {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(<ToastProvider><FirstRun onDone={onDone} /></ToastProvider>); await new Promise((r) => setTimeout(r, 0)) })
  return host
}

afterEach(async () => {
  await act(async () => { root?.unmount() })
  host?.remove()
  root = null; host = null
  vi.unstubAllGlobals()
})

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)) })
const button = (text: string) => [...document.querySelectorAll('button')].find((b) => b.textContent === text)
const click = async (text: string) => {
  const b = button(text)
  expect(b, text).toBeTruthy()
  await act(async () => { b!.click(); await new Promise((r) => setTimeout(r, 0)) })
}
const heading = () => document.getElementById('sn-set-first-title')?.textContent

async function type(input: HTMLInputElement, value: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function pickZip() {
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  const file = new File(['PK'], 'instagram-someone.zip', { type: 'application/zip' })
  Object.defineProperty(input, 'files', { value: [file], configurable: true })
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })) })
  await settle()
}

describe('first run', () => {
  it('walks tour → 連結社群 → 個人脈絡 → key, and every step has a way past it', async () => {
    stub()
    await draw()
    expect(heading()).toBe('Sai 是什麼')
    expect(document.body.textContent).toContain('圖書館')
    await click('下一步')
    expect(heading()).toBe('連結社群')
    await click('略過')
    expect(heading()).toBe('個人脈絡')
    await click('略過')
    expect(heading()).toBe('加入一把模型金鑰')
    expect(calls.some((c) => c.url.endsWith('/v1/context') || c.url.endsWith('/v1/collections'))).toBe(false)
  })

  it('skipping 連結社群 uploads nothing; finishing marks the flow done once', async () => {
    stub()
    const done = vi.fn()
    await draw(done)
    await click('下一步')
    await click('略過')
    await click('略過')
    await click('略過')
    expect(done).toHaveBeenCalledTimes(1)
    expect(calls.filter((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')).toHaveLength(1)
    expect(calls.some((c) => c.url.endsWith('/v1/attachments'))).toBe(false)
  })

  it('Escape skips the whole flow and marks it done', async () => {
    stub()
    const done = vi.fn()
    await draw(done)
    await act(async () => { document.querySelector('.sn-set-modal')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(done).toHaveBeenCalledTimes(1)
    expect(calls.some((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')).toBe(true)
  })

  it('writes the typed lines as Personal Context, one item per filled line', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    expect(button('寫入並繼續')?.hasAttribute('disabled')).toBe(true)
    const inputs = [...document.querySelectorAll<HTMLInputElement>('.sn-set-first__field input')]
    await type(inputs[1], '我在做一個個人知識工具')
    await type(inputs[2], '年底前跑完第一場半馬')
    await click('寫入並繼續')
    await settle()
    const posts = calls.filter((c) => c.url.endsWith('/v1/context') && c.method === 'POST')
    expect(posts.map((c) => (c.body as { category: string }).category)).toEqual(['PROJECT', 'GOAL'])
    expect((posts[1].body as { content: string }).content).toBe('年底前跑完第一場半馬')
    expect(heading()).toBe('加入一把模型金鑰')
  })

  it('a line that did not save stays, and a retry writes only that line', async () => {
    let fail = true
    stub((url, method) => (url.endsWith('/v1/context') && method === 'POST' && fail ? json({ ok: false, error: 'x' }, 500) : undefined))
    await draw()
    await click('下一步')
    await click('略過')
    const inputs = [...document.querySelectorAll<HTMLInputElement>('.sn-set-first__field input')]
    await type(inputs[0], '我是設計師')
    await click('寫入並繼續')
    await settle()
    expect(heading()).toBe('個人脈絡')
    expect(document.body.textContent).toContain('有 1 條沒有存成功')
    fail = false
    await click('寫入並繼續')
    await settle()
    expect(heading()).toBe('加入一把模型金鑰')
  })
})

describe('model key step', () => {
  it('is skipped when a key is already configured: the last step finishes the flow', async () => {
    stub((url) => (url.endsWith('/v1/providers') ? json({ ok: true, providers: [{ id: 'anthropic', label: 'Claude', credential: true, configured: true }] }) : undefined))
    const done = vi.fn()
    await draw(done)
    await click('下一步')
    await click('略過')
    await click('略過')
    expect(heading()).not.toBe('加入一把模型金鑰')
    expect(done).toHaveBeenCalledTimes(1)
  })
})

describe('連結社群', () => {
  it('keeps 「放進個人脈絡候選」 for a retry when confirming failed', async () => {
    let fail = true
    stub((url) => (url.endsWith('/release') && fail ? json({ ok: false, error: 'x' }, 500) : undefined))
    await draw()
    await click('下一步')
    await pickZip()
    await click('放進個人脈絡候選')
    await settle()
    expect(button('放進個人脈絡候選')).toBeTruthy()
    expect(button('選擇匯出檔')).toBeUndefined()
    fail = false
    await click('放進個人脈絡候選')
    await settle()
    expect(document.querySelector('[data-testid="first-social-done"]')).toBeTruthy()
  })

  it('sends the zip as an Instagram export, shows the count, and adds candidates only after the button', async () => {
    stub()
    await draw()
    await click('下一步')
    await pickZip()
    const upload = calls.find((c) => c.url.endsWith('/v1/attachments'))!
    expect(upload.headers['X-Sai-Source']).toBe('instagram')
    expect(upload.headers['X-Sai-Collection']).toBe('col_1')
    expect(document.body.textContent).toContain('找到 3 個月份的貼文')
    expect(calls.some((c) => c.url.endsWith('/confirm'))).toBe(false)
    await click('放進個人脈絡候選')
    await settle()
    expect(calls.some((c) => c.url.endsWith('/confirm'))).toBe(true)
    expect(document.querySelector('[data-testid="first-social-done"]')?.textContent).toContain('已放進 3 個候選')
    expect(document.body.textContent).toContain('不會用到')
    await click('下一步')
    expect(heading()).toBe('個人脈絡')
  })

  it('ends by pointing at the candidate list after an import, and not after a skip', async () => {
    stub()
    const done = vi.fn()
    await draw(done)
    await click('下一步')
    await pickZip()
    await click('放進個人脈絡候選')
    await settle()
    await click('下一步')
    await click('略過')
    await click('略過')
    expect(done).toHaveBeenCalledWith(true)

    const skipped = vi.fn()
    await act(async () => { root?.unmount() })
    host?.remove()
    await draw(skipped)
    await click('全部略過')
    expect(skipped).toHaveBeenCalledWith(false)
  })

  it('says clearly when the zip is not an Instagram export, and can still be skipped', async () => {
    stub((url) => (url.endsWith('/v1/attachments') ? json({ ok: false, error: 'not_instagram_export' }, 400) : undefined))
    await draw()
    await click('下一步')
    await pickZip()
    expect(document.querySelector('[data-testid="first-social-error"]')?.textContent).toContain('找不到 Instagram 的貼文')
    expect(button('放進個人脈絡候選')).toBeUndefined()
    await click('略過')
    expect(heading()).toBe('個人脈絡')
  })
})

describe('initial focus', () => {
  it('never starts on a skip button, where a stray Enter would end the flow', async () => {
    stub()
    await draw()
    expect(document.activeElement?.textContent).not.toBe('全部略過')
    await click('下一步')
    expect(document.activeElement?.textContent).not.toBe('略過')
  })
})

describe('going back', () => {
  const fields = () => [...document.querySelectorAll<HTMLInputElement>('.sn-set-first__field input')]
  const posts = (method: string) => calls.filter((c) => c.url.includes('/v1/context') && c.method === method)

  it('has no 上一步 on the first step, and goes back one step with one less bar lit', async () => {
    stub()
    await draw()
    expect(button('上一步')).toBeUndefined()
    expect(document.querySelector('.sn-set-orb')).toBeNull()
    await click('下一步')
    expect(document.querySelectorAll('.sn-set-steps i.is-on')).toHaveLength(2)
    await click('上一步')
    expect(heading()).toBe('Sai 是什麼')
    expect(document.querySelectorAll('.sn-set-steps i.is-on')).toHaveLength(1)
  })

  it('keeps typed text when going back and forth, without writing it', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await type(fields()[0], '我是設計師')
    await click('上一步')
    await click('略過')
    expect(fields()[0].value).toBe('我是設計師')
    expect(posts('POST')).toHaveLength(0)
  })

  it('does not write an unchanged line twice after going back', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await type(fields()[0], '我是設計師')
    await click('寫入並繼續')
    await settle()
    await click('上一步')
    expect(fields()[0].value).toBe('我是設計師')
    await click('下一步')
    expect(heading()).toBe('加入一把模型金鑰')
    expect(posts('POST')).toHaveLength(1)
    expect(posts('PATCH')).toHaveLength(0)
  })

  it('edits the same item for a changed line, then remembers the new id', async () => {
    stub((url, method) => (url.endsWith('/v1/context/ctx_1') && method === 'PATCH' ? json({ ok: true, item: { id: 'ctx_2' } }) : undefined))
    await draw()
    await click('下一步')
    await click('略過')
    await type(fields()[0], '我是設計師')
    await click('寫入並繼續')
    await settle()
    await click('上一步')
    await type(fields()[0], '我是工程師')
    await click('寫入並繼續')
    await settle()
    expect(posts('PATCH').map((c) => [c.url.split('/').pop(), c.body])).toEqual([['ctx_1', { title: '我是工程師', content: '我是工程師' }]])
    await click('上一步')
    await type(fields()[0], '')
    await click('寫入並繼續')
    await settle()
    expect(posts('DELETE').map((c) => c.url.split('/').pop())).toEqual(['ctx_2'])
    expect(posts('POST')).toHaveLength(1)
  })

  it('deletes a cleared line', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await type(fields()[1], '做個人知識工具')
    await click('寫入並繼續')
    await settle()
    await click('上一步')
    await type(fields()[1], '')
    await click('寫入並繼續')
    await settle()
    expect(posts('DELETE')).toHaveLength(1)
    expect(heading()).toBe('加入一把模型金鑰')
  })

  it('shows an import as done after going back, and asks for no second import', async () => {
    stub()
    await draw()
    await click('下一步')
    await pickZip()
    await click('放進個人脈絡候選')
    await settle()
    await click('下一步')
    await click('上一步')
    expect(heading()).toBe('連結社群')
    expect(document.querySelector('[data-testid="first-social-done"]')?.textContent).toContain('已放進 3 個候選')
    expect(button('選擇匯出檔')).toBeUndefined()
    expect(button('放進個人脈絡候選')).toBeUndefined()
    expect(calls.filter((c) => c.url.endsWith('/v1/collections') && c.method === 'POST')).toHaveLength(1)
  })

  it('disables 上一步 while the lines are being written', async () => {
    let release: () => void = () => undefined
    const gate = new Promise<void>((r) => { release = r })
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/v1/context')) { await gate; return json({ ok: true, item: { id: 'ctx_1' } }) }
      if (url.endsWith('/v1/providers')) return json({ ok: true, providers: [] })
      return json({ ok: true })
    }))
    await draw()
    await click('下一步')
    await click('略過')
    await type(fields()[0], '我是設計師')
    await click('寫入並繼續')
    expect(button('上一步')?.hasAttribute('disabled')).toBe(true)
    release()
    await settle()
  })

  it('disables 上一步 while a social export uploads', async () => {
    let release: () => void = () => undefined
    const gate = new Promise<void>((r) => { release = r })
    stub((url) => (url.endsWith('/v1/attachments') ? (gate.then(() => json({ ok: true }, 201)) as unknown as ReturnType<typeof json>) : undefined))
    await draw()
    await click('下一步')
    await pickZip()
    expect(button('上一步')?.hasAttribute('disabled')).toBe(true)
    release()
    await settle()
  })

  it('clears the key box when leaving the key step', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await click('略過')
    const key = document.querySelector<HTMLInputElement>('input[type="password"]')!
    await type(key, 'sk-secret')
    await click('上一步')
    await click('略過')
    expect(document.querySelector<HTMLInputElement>('input[type="password"]')!.value).toBe('')
  })
})
