/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import { ToastProvider } from '../../../components/Toast'
import { FirstRun, PREVIEW_TIMEOUT_MS } from './FirstRun'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Call = { method: string; url: string; body: unknown }
type Answer = { ok: boolean; status: number; json: () => Promise<unknown> }
const json = (body: unknown, status = 200): Answer => ({ ok: status < 400, status, json: async () => body })

let root: Root | null = null
let host: HTMLElement | null = null
let calls: Call[] = []

/** `over` may answer later (a promise) to hold one request back. */
function stub(over: (url: string, method: string) => Answer | Promise<Answer | undefined> | undefined = () => undefined) {
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url, body: typeof init?.body === 'string' ? JSON.parse(init.body) : null })
    const custom = await over(url, method)
    if (custom) return custom
    if (url.endsWith('/v1/providers')) return json({ ok: true, providers: [] })
    if (url.endsWith('/v1/first-run')) return json({ ok: true, done: true })
    if (url.endsWith('/v1/library/auto-growth')) return json({
      on: false, problem: { reason: 'off', until: null }, counts: { pending: 0, done: 0, skipped: 0, uncertain: 0, failed: 0 }, grant: null,
      preview: {
        purpose: 'library_auto_growth', provider: 'qwen', chains: { growth: ['qwen-a'], refine: ['qwen-a'] }, egress_host: 'dashscope.aliyuncs.com',
        window_chars: 3500, default_tokens: 8000000, max_ttl_hours: 720, pay_per_use: false,
        waiting: { sources: 0, calls: 0, tokens: 0, scope: 'none' }, backfill: { sources: 0, calls: 0, tokens: 0, scope: 'none' },
      },
    })
    return json({ ok: true })
  }))
}

async function draw(onDone = () => undefined) {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(<ToastProvider><FirstRun onDone={onDone} /></ToastProvider>); await new Promise((r) => setTimeout(r, 0)) })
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
const firstRunPost = (c: Call) => c.url.endsWith('/v1/first-run') && c.method === 'POST'

const paidPreview = () => json({
  on: false, problem: null, counts: { pending: 0, done: 0, skipped: 0, uncertain: 0, failed: 0 }, grant: null,
  preview: { purpose: 'library_auto_growth', provider: 'anthropic', chains: { growth: ['m'], refine: ['m'] }, egress_host: 'api.anthropic.com', window_chars: 3500, default_tokens: 8000000, max_ttl_hours: 720, pay_per_use: true,
    waiting: { sources: 0, calls: 0, tokens: 0, scope: 'none' }, backfill: { sources: 0, calls: 0, tokens: 0, scope: 'none' } },
})
const missing = '先填每 30 天上限，或關掉這個開關，才能完成或略過。'
const typeCap = async (value: string) => {
  const cap = document.querySelector<HTMLInputElement>('input[data-testid="first-run-auto-cap"], [data-testid="first-run-auto-cap"] input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(cap, value)
    cap.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

const reason = () => document.querySelector('[data-testid="first-run-auto-cap-missing"]')
const saysWhy = (text: string) => document.getElementById(button(text)?.getAttribute('aria-describedby') ?? '')?.textContent

describe('first run: a pay-per-use service without a limit', () => {
  it('says why on the button that is disabled, in a line that stays in view, and only while the limit is empty', async () => {
    stub((url) => url.endsWith('/v1/library/auto-growth') ? paidPreview() : undefined)
    await draw()
    await settle()
    expect(reason()).toBeNull()
    expect(button('全部略過')?.hasAttribute('aria-describedby')).toBe(false)
    await typeCap('')
    expect(reason()?.textContent).toBe(missing)
    expect(reason()?.closest('.sn-set-row'), 'outside the switch row, which scrolls').toBeNull()
    expect(document.querySelectorAll('[data-testid="first-run-auto-cap-missing"]')).toHaveLength(1)
    expect(button('全部略過')?.disabled).toBe(true)
    expect(saysWhy('全部略過')).toBe(missing)
    await click('下一步')
    await click('略過')
    await click('略過')
    expect(button('略過')?.disabled).toBe(true)
    expect(saysWhy('略過')).toBe(missing)
    await typeCap('1000')
    expect(reason()).toBeNull()
    expect(button('略過')?.hasAttribute('aria-describedby')).toBe(false)
  })
})

describe('first run: the route line is the consent (ADR-134)', () => {
  it('with the switch on, nothing finishes until the route line is on screen, then it sends that route', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    stub((url) => url.endsWith('/v1/library/auto-growth') ? gate.then(() => undefined) : undefined)
    const done = vi.fn()
    await draw(done)
    expect(button('全部略過')?.disabled).toBe(true)
    await click('下一步')
    await click('略過')
    await click('略過')
    expect(button('略過')?.disabled).toBe(true)
    await act(async () => { button('略過')!.click() })
    await act(async () => { document.querySelector('.sn-set-modal')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(document.querySelector('[data-testid="first-run-auto-loading"]')?.textContent).toBe('載入中…')
    expect(document.querySelector('[data-testid="first-run-auto-route"]')).toBeNull()
    expect(calls.filter(firstRunPost)).toHaveLength(0)
    expect(done).not.toHaveBeenCalled()
    await act(async () => { release() })
    await settle()
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain('dashscope.aliyuncs.com')
    expect(calls.filter(firstRunPost)).toHaveLength(0)
    await click('略過')
    await settle()
    expect(calls.filter(firstRunPost)).toHaveLength(1)
    expect(calls.find(firstRunPost)?.body).toMatchObject({ auto_organize: true, provider: 'qwen', egress_host: 'dashscope.aliyuncs.com' })
    expect(done).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['fails', () => json({ ok: false, error: 'boom' }, 500), '讀不到這個設定。'],
    ['has no destination', () => json({
      on: false, problem: null, counts: { pending: 0, done: 0, skipped: 0, uncertain: 0, failed: 0 }, grant: null,
      preview: { purpose: 'library_auto_growth', provider: null, chains: { growth: [], refine: [] }, egress_host: null, window_chars: 0, default_tokens: 8000000, max_ttl_hours: 720, pay_per_use: false,
        waiting: { sources: 0, calls: 0, tokens: 0, scope: 'none' }, backfill: { sources: 0, calls: 0, tokens: 0, scope: 'none' } },
    }), '目前沒有可用的模型服務。'],
  ])('when the preview %s, the switch shows off with the reason and finishing writes no grant', async (_, answer, reason) => {
    stub((url) => url.endsWith('/v1/library/auto-growth') ? answer() : undefined)
    const done = vi.fn()
    await draw(done)
    await settle()
    const sw = document.querySelector<HTMLButtonElement>('[data-testid="first-run-auto"] [role="switch"]')!
    expect(sw.getAttribute('aria-checked')).toBe('false')
    expect(sw.disabled).toBe(true)
    expect(document.querySelector('[data-testid="first-run-auto"]')?.textContent).toContain(reason)
    await click('全部略過')
    await settle()
    expect(calls.filter(firstRunPost).map((c) => c.body)).toEqual([{ auto_organize: false }])
    expect(done).toHaveBeenCalledTimes(1)
  })

  it('an emptied cap of a paid service says what is missing, and a cap or the switch lets the person go on', async () => {
    stub((url) => url.endsWith('/v1/library/auto-growth') ? paidPreview() : undefined)
    const done = vi.fn()
    await draw(done)
    await settle()
    const row = document.querySelector('[data-testid="first-run-auto"]')!
    expect(reason()).toBeNull()
    await typeCap('')
    await act(async () => { document.querySelector('.sn-set-modal')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(reason()?.textContent).toBe(missing)
    expect(row.textContent).not.toContain('8,000,000')
    expect(button('全部略過')?.disabled).toBe(true)
    expect(calls.filter(firstRunPost)).toHaveLength(0)
    await typeCap('500000')
    expect(reason()).toBeNull()
    expect(button('全部略過')?.disabled).toBe(false)
    await typeCap('')
    await act(async () => { row.querySelector<HTMLButtonElement>('[role="switch"]')!.click() })
    expect(reason()).toBeNull()
    await click('全部略過')
    await settle()
    expect(calls.filter(firstRunPost).map((c) => c.body)).toEqual([{ auto_organize: false }])
    expect(done).toHaveBeenCalledTimes(1)
  })

  const paidWith = (card: object) => stub((url) => url.endsWith('/v1/library/auto-growth') ? paidPreview()
    : url.endsWith('/v1/providers') ? json({ ok: true, providers: [card] })
      : url.endsWith('/v1/context') ? json({ ok: true, item: { id: 'ctx_1' } }) : undefined)

  it('with a saved key 個人脈絡 is the last step: without a cap it saves but cannot finish', async () => {
    paidWith({ id: 'anthropic', label: 'Anthropic', enabled: true, credential: 'ANTHROPIC_API_KEY', configured: true })
    const done = vi.fn()
    await draw(done)
    await settle()
    await typeCap('')
    await click('下一步')
    expect(button('略過')?.disabled).toBe(false)
    await click('略過')
    expect(button('略過')?.disabled).toBe(true)
    expect(saysWhy('略過')).toBe(missing)
    const goal = document.querySelector<HTMLInputElement>('.sn-set-first__field input')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(goal, '寫完一本書')
      goal.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await click('寫入並繼續')
    await settle()
    expect(calls.filter((c) => c.method === 'POST' && c.url.endsWith('/v1/context'))).toHaveLength(1)
    expect(button('下一步')?.disabled).toBe(true)
    expect(reason()?.textContent).toBe(missing)
    expect(saysWhy('下一步')).toBe(missing)
    expect(calls.filter(firstRunPost)).toHaveLength(0)
    await typeCap('500000')
    await click('下一步')
    await settle()
    expect(calls.filter(firstRunPost).map((c) => c.body)).toEqual([{ auto_organize: true, max_tokens: 500000, provider: 'anthropic', egress_host: 'api.anthropic.com' }])
    expect(done).toHaveBeenCalledTimes(1)
  })

  it('without a cap the ChatGPT step, when it is last, cannot be skipped', async () => {
    paidWith({ id: 'codex_subscription', label: 'ChatGPT', enabled: false, configured: false, login: { state: 'SIGNED_OUT', in_progress: false } })
    await draw()
    await settle()
    await typeCap('')
    for (const name of ['下一步', '略過', '略過']) await click(name)
    expect(button('用 ChatGPT 登入')).toBeTruthy()
    expect(button('略過')?.disabled).toBe(true)
    await typeCap('500000')
    expect(button('略過')?.disabled).toBe(false)
  })

  it('a preview that never answers counts as failed after the timeout', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      stub((url) => url.endsWith('/v1/library/auto-growth') ? new Promise<undefined>(() => {}) : undefined)
      await draw()
      expect(button('全部略過')?.disabled).toBe(true)
      await act(async () => { vi.advanceTimersByTime(PREVIEW_TIMEOUT_MS) })
      await settle()
      expect(document.querySelector('[data-testid="first-run-auto"]')?.textContent).toContain('讀不到這個設定。')
      await click('全部略過')
      await settle()
      expect(calls.filter(firstRunPost).map((c) => c.body)).toEqual([{ auto_organize: false }])
    } finally {
      vi.useRealTimers()
    }
  })

  it('a second finish while the first is being saved sends nothing', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    stub((url, method) => url.endsWith('/v1/first-run') && method === 'POST' ? gate.then(() => undefined) : undefined)
    const done = vi.fn()
    await draw(done)
    await settle()
    await click('全部略過')
    await click('全部略過')
    await act(async () => { document.querySelector('.sn-set-modal')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    await act(async () => { release() })
    await settle()
    expect(calls.filter(firstRunPost)).toHaveLength(1)
    expect(done).toHaveBeenCalledTimes(1)
  })

  const preview = (provider: string | null, egress: string | null, chain: string[] = [], local?: boolean) => json({
    on: false, problem: null, counts: { pending: 0, done: 0, skipped: 0, uncertain: 0, failed: 0 }, grant: null,
    preview: { purpose: 'library_auto_growth', provider, chains: { growth: chain, refine: chain }, egress_host: egress, local, window_chars: 3500, default_tokens: 8000000, max_ttl_hours: 720, pay_per_use: false,
      waiting: { sources: 0, calls: 0, tokens: 0, scope: 'none' }, backfill: { sources: 0, calls: 0, tokens: 0, scope: 'none' } },
  })
  const typeKey = async (v: string) => {
    const input = document.querySelector<HTMLInputElement>('input[type="password"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, v)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
  }
  const toKeyStep = async () => { await click('下一步'); await click('略過'); await click('略過') }
  const keySaved = { on: false }
  const saving = (before: () => Answer | Promise<undefined>) => (url: string, method: string) => {
    if (url.endsWith('/v1/providers/keys') && method === 'POST') { keySaved.on = true; return json({ ok: true, written: ['anthropic'] }) }
    if (url.endsWith('/v1/library/auto-growth')) return keySaved.on ? preview('qwen', 'dashscope.aliyuncs.com') : before()
    return undefined
  }
  const expectRouteHeldThenSent = async (done: ReturnType<typeof vi.fn>) => {
    expect(calls.filter(firstRunPost)).toHaveLength(0)
    expect(done).not.toHaveBeenCalled()
    expect(document.getElementById('sn-set-first-title')?.textContent).toBe('確認自動整理')
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain('dashscope.aliyuncs.com')
    const sw = document.querySelector<HTMLButtonElement>('[data-testid="first-run-auto"] [role="switch"]')!
    expect([sw.getAttribute('aria-checked'), sw.disabled]).toEqual(['true', false])
    await click('完成')
    await settle()
    expect(calls.filter(firstRunPost).map((c) => c.body)).toEqual([
      { auto_organize: true, max_tokens: 8000000, provider: 'qwen', egress_host: 'dashscope.aliyuncs.com' },
    ])
    expect(done).toHaveBeenCalledTimes(1)
  }

  it('a key saved with no engine before shows the new route and waits for 完成', async () => {
    keySaved.on = false
    stub(saving(() => preview(null, null)))
    const done = vi.fn()
    await draw(done)
    await settle()
    await toKeyStep()
    await typeKey('sk-test')
    await click('儲存')
    await settle()
    await expectRouteHeldThenSent(done)
  })

  it('Enter in the key field while the preview loads shows the new route and waits for 完成', async () => {
    keySaved.on = false
    stub(saving(() => new Promise<undefined>(() => {})))
    const done = vi.fn()
    await draw(done)
    await toKeyStep()
    await typeKey('sk-test')
    const form = document.querySelector<HTMLInputElement>('input[type="password"]')!.form!
    await act(async () => { form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })) })
    await settle()
    await expectRouteHeldThenSent(done)
  })

  it('a key save that leaves the shown route unchanged finishes at once with it', async () => {
    keySaved.on = false
    stub(saving(() => preview('qwen', 'dashscope.aliyuncs.com')))
    const done = vi.fn()
    await draw(done)
    await settle()
    await toKeyStep()
    await typeKey('sk-test')
    await click('儲存')
    await settle()
    expect(calls.filter(firstRunPost).map((c) => c.body)).toEqual([
      { auto_organize: true, max_tokens: 8000000, provider: 'qwen', egress_host: 'dashscope.aliyuncs.com' },
    ])
    expect(done).toHaveBeenCalledTimes(1)
  })

  it('hides 全部略過 while the dialog waits for 完成', async () => {
    keySaved.on = false
    stub(saving(() => preview(null, null)))
    await draw()
    await settle()
    await toKeyStep()
    await typeKey('sk-test')
    await click('儲存')
    await settle()
    for (let i = 0; i < 3; i++) await click('上一步')
    expect(document.getElementById('sn-set-first-title')?.textContent).toBe('Sai 是什麼')
    expect(button('全部略過')).toBeUndefined()
    expect(button('下一步')).toBeTruthy()
  })

  it('sends the switch as it stands when the key save ends, not as it stood when 儲存 was pressed', async () => {
    keySaved.on = false
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    const answer = saving(() => preview('qwen', 'dashscope.aliyuncs.com'))
    stub((url, method) => keySaved.on && url.endsWith('/v1/library/auto-growth') ? gate.then(() => answer(url, method)) : answer(url, method))
    const done = vi.fn()
    await draw(done)
    await settle()
    await toKeyStep()
    await typeKey('sk-test')
    await click('儲存')
    await act(async () => { document.querySelector<HTMLButtonElement>('[data-testid="first-run-auto"] [role="switch"]')!.click() })
    await act(async () => { release() })
    await settle()
    expect(calls.filter(firstRunPost).map((c) => c.body)).toEqual([{ auto_organize: false }])
    expect(done).toHaveBeenCalledTimes(1)
  })

  it.each([[true, '要交給本機的模型', 'qwen2.5:7b（本機）（h）'], [false, '要送出這台電腦', 'qwen2.5:7b（h）'], [undefined, '要送出這台電腦', 'qwen2.5:7b（h）']])('a custom service, local %s, on the switch line', async (local, where, name) => {
    stub((url) => url.endsWith('/v1/library/auto-growth') ? preview('local_openai_compatible', 'h', ['qwen2.5:7b'], local) : undefined)
    await draw()
    await settle()
    expect(document.querySelector('[data-testid="first-run-auto-where"]')?.textContent).toBe(where)
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain(name)
  })
})
