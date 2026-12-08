/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import type { AutoGrowth } from '../../../lib/runtimeApi'
import { AutoGrowthSwitch } from './AutoGrowthSwitch'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const preview: AutoGrowth['preview'] = {
  purpose: 'library_auto_growth', provider: 'codex_subscription', chains: { growth: [''], refine: [''] }, egress_host: 'chatgpt.com',
  window_chars: 120000, default_tokens: 3000000, max_ttl_hours: 720,
  waiting: { sources: 0, calls: 0, tokens: 0, scope: 'none' }, backfill: { sources: 7, calls: 20, tokens: 4000000, scope: 'scope-1' },
}
const off: AutoGrowth = { on: false, problem: { reason: 'off', until: null }, counts: { pending: 0, done: 0, skipped: 0, uncertain: 0, failed: 0 }, grant: null, preview }
const on: AutoGrowth = {
  ...off, on: true, problem: null, counts: { pending: 2, done: 5, skipped: 1, uncertain: 1, failed: 1 },
  grant: {
    id: 'grant_1', provider: 'codex_subscription', chains: { growth: [''], refine: [''] }, egress_host: 'chatgpt.com',
    max_tokens: 3000000, used_tokens: 40000, max_cost_usd: null, expires_at: '2027-01-01T00:00:00Z',
  },
}

let root: Root | null = null
let sent: { url: string; body: Record<string, unknown> | null }[] = []
const at = (id: string) => document.querySelector<HTMLElement>(`[data-testid="${id}"]`)
const toggle = () => document.querySelector<HTMLButtonElement>('[role="switch"]')!
const click = (el: HTMLElement | null) => act(async () => { el!.click(); await new Promise((r) => setTimeout(r, 0)) })
const type = (id: string, value: string) => act(async () => {
  const input = document.querySelector<HTMLInputElement>(`input[data-testid="${id}"], [data-testid="${id}"] input`)!
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
})

/** Answers with each state in turn, then keeps the last one. */
async function mount(states: AutoGrowth[], grantStatus = 201) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === 'POST') {
      sent.push({ url: String(input), body: init.body ? JSON.parse(String(init.body)) : null })
      return { ok: grantStatus < 400, status: grantStatus, json: async () => (grantStatus < 400 ? { grant: {} } : { ok: false, error: 'consent_mismatch' }) }
    }
    return { ok: true, status: 200, json: async () => (states.length > 1 ? states.shift() : states[0]) }
  }))
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => { root!.render(<AutoGrowthSwitch />); await new Promise((r) => setTimeout(r, 0)) })
}

beforeEach(async () => { sent = []; await i18n.changeLanguage('zh-TW') })
afterEach(() => {
  act(() => root?.unmount())
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('新來源自動成長', () => {
  it('is off, and opening the dialog sends nothing until the person agrees', async () => {
    await mount([off, on])
    expect(toggle().getAttribute('aria-checked')).toBe('false')
    await click(toggle())
    expect(sent).toEqual([])
    expect(at('auto-growth-sent')?.textContent).toBe('來源全文會送給 codex_subscription（chatgpt.com），使用的模型：方案預設模型。')
    expect(at('auto-growth-ask')?.textContent).toContain('也處理現有的 7 份來源（最多 20 次呼叫，估計最多 4,000,000 token）')
    expect(at('auto-growth-ask')?.textContent).toContain('有效 30 天')
    await click(at('auto-growth-send'))
    expect(sent).toEqual([{ url: expect.stringContaining('/v1/library/grants'), body: {
      consent: { purpose: 'library_auto_growth', provider: 'codex_subscription', chains: { growth: [''], refine: [''] }, egress_host: 'chatgpt.com', window_chars: 120000, include: 'new', scope: 'none' },
      max_tokens: 3000000,
    } }])
    expect(toggle().getAttribute('aria-checked')).toBe('true')
    expect(at('auto-growth-grant')?.textContent).toContain('已用 40,000 / 3,000,000 token')
    expect(at('auto-growth-counts')?.textContent).toBe('排隊中 2 · 完成 5 · 略過 1 · 沒有完成 2')
  })

  it('sends the backfill choice and both limits, and needs a price with a money limit', async () => {
    await mount([off, on])
    await click(toggle())
    await click(document.querySelector<HTMLInputElement>('input[data-testid="auto-growth-backfill"], [data-testid="auto-growth-backfill"] input'))
    expect(at('auto-growth-short')).not.toBeNull()
    await type('auto-growth-limit', '5000000')
    expect(at('auto-growth-short')).toBeNull()
    await type('auto-growth-money', '2')
    expect((at('auto-growth-send') as HTMLButtonElement).disabled).toBe(true)
    await type('auto-growth-price', '0.5')
    await click(at('auto-growth-send'))
    expect(sent[0].body).toMatchObject({ consent: { include: 'all', scope: 'scope-1' }, max_tokens: 5000000, max_cost_usd: 2, price_per_mtok_usd: 0.5 })
  })

  it('goes on with what waits in the queue unless the person leaves it out', async () => {
    const state: AutoGrowth = {
      ...on, problem: { reason: 'token_budget', until: null }, preview: { ...preview, waiting: { sources: 3, calls: 5, tokens: 90000, scope: 'queued' } },
    }
    await mount([state])
    expect(at('auto-growth-problem')?.textContent).toContain('到設定重新開啟就會繼續')
    await click(at('auto-growth-renew'))
    expect(at('auto-growth-ask')?.textContent).toContain('繼續排隊中的 3 份來源，也處理之後啟用的（最多 5 次呼叫，估計最多 90,000 token）')
    await click(at('auto-growth-send'))
    await click(at('auto-growth-renew'))
    await click(document.querySelector<HTMLInputElement>('input[data-testid="auto-growth-new"], [data-testid="auto-growth-new"] input'))
    await click(at('auto-growth-send'))
    expect(sent.map((s) => s.body)).toMatchObject([{ consent: { include: 'waiting', scope: 'queued' } }, { consent: { include: 'new', scope: 'queued' } }])
  })

  it('stays off and shows the new numbers when the preview changed', async () => {
    await mount([off, { ...off, preview: { ...preview, backfill: { ...preview.backfill, sources: 8, scope: 'scope-2' } } }], 409)
    await click(toggle())
    await click(at('auto-growth-send'))
    expect(document.querySelector('[role="alert"]')?.textContent).toContain('預覽之後內容變了')
    expect(at('auto-growth-ask')?.textContent).toContain('8 份來源')
    expect(toggle().getAttribute('aria-checked')).toBe('false')
  })

  it('turns off by revoking the grant', async () => {
    await mount([on, off])
    await click(toggle())
    expect(sent.map((s) => s.url)).toEqual([expect.stringContaining('/v1/library/grants/grant_1/revoke')])
    expect(toggle().getAttribute('aria-checked')).toBe('false')
  })

  it('cannot be turned on with no model', async () => {
    await mount([{ ...off, preview: { ...preview, provider: null, chains: null, egress_host: null } }])
    expect(toggle().disabled).toBe(true)
    expect(at('auto-growth')?.textContent).toContain('目前沒有可用的模型服務。')
  })

  it.each([
    ['token_budget', true, 'token 上限用完了'], ['grant_expired', true, '同意已到期'], ['window_smaller', true, '呼叫次數會比你同意的多'], ['QUOTA_EXHAUSTED', false, '額度用完了'],
  ])('says why nothing is sent: %s', async (reason, renew, text) => {
    await mount([{ ...on, problem: { reason, until: null } }])
    expect(at('auto-growth-problem')?.textContent).toContain(text)
    expect(at('auto-growth-renew') !== null).toBe(renew)
  })
})
