/**
 * @vitest-environment happy-dom
 *
 * LIB-ACTIVATE-GROWTH-GRANT-001 (Owner follow-up): the consent card states the budget the grant will get,
 * the grant carries it, and the library source page is the later-consent entry for a skipped Activate.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import { LibraryView } from '../knowledge/library/LibraryView'
import { ActivateConsent } from './ActivateConsent'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const RUN = 'ing_run_1'
const SOURCE = `source.ingest.${RUN}`

const preview = {
  ok: true, error: null, purpose: 'library_activate_growth', provider: 'qwen', model: 'qwen-a', chain: ['qwen-a', 'qwen-b'],
  sources: [{ id: RUN, content_hash: 'h1' }], run_ids: [RUN], count: 1, max_calls: 1, max_tokens: 30000, tokens_per_source: 30000, money: 'free_quota', scope: 's1',
}
const preview2 = {
  ...preview, sources: [{ id: RUN, content_hash: 'h1' }, { id: 'ing_run_2', content_hash: 'h2' }], run_ids: [RUN, 'ing_run_2'],
  count: 2, max_calls: 2, max_tokens: 60000,
}

type Call = { method: string; url: string; body: Record<string, unknown> | null }

const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })

function stubRuntime(calls: Call[], opts: { previewStatus?: number; preview?: typeof preview } = {}) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null })
    if (url.includes('/v1/library/activate-growth/preview')) {
      return opts.previewStatus ? json({ ok: false, error: 'staging_run_not_found' }, opts.previewStatus) : json(opts.preview ?? preview)
    }
    if (url.endsWith('/v1/library/grants')) return json({ grant: { id: 'grant_1' } }, 201)
    if (url.includes('/activate')) return json({ ok: true, growth: { ran: true } })
    if (url.includes('/v1/library/sources/')) {
      return json({
        source: {
          id: SOURCE, title: 'T', source_kind: 'FILE', summary: '', original: { uri: null, location: null }, concepts: [], candidates: [],
          citation_count: 0, figures: [], domain: null, topic: null, by: null, active: true, imported_at: null,
        },
      })
    }
    if (url.includes('/v1/library/sources')) {
      return json({ sources: [{ id: SOURCE, title: 'T', source_kind: 'FILE', imported_at: null, active: true, citation_count: 0, domain: '未分類', topic: '' }] })
    }
    if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
    if (url.endsWith('/v1/library')) return json({ domains: [] })
    if (url.includes('/v1/essence')) return json({ essence: null })
    return json({})
  }))
}

let root: Root | null = null
const host = () => {
  const el = document.createElement('div')
  document.body.appendChild(el)
  root = createRoot(el)
  return root
}

afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

const q = (id: string) => document.querySelector<HTMLElement>(`[data-testid="${id}"]`)

describe('ActivateConsent budget', () => {
  it('shows count, calls, token cap, provider chain and 24h, and the grant carries the same numbers', async () => {
    await i18n.changeLanguage('zh-TW')
    const calls: Call[] = []
    stubRuntime(calls)
    const confirmed: (string | undefined)[] = []
    await act(async () => { host().render(<ActivateConsent runIds={[RUN]} busy={false} onConfirm={(g) => confirmed.push(g)} onCancel={() => undefined} />) })
    await vi.waitFor(() => expect(q('activate-consent-disclosure')).toBeTruthy())

    const text = q('activate-consent-disclosure')!.textContent ?? ''
    expect(text).toContain('1 份')
    expect(text).toContain('1 次')
    expect(text).toContain('1 份 × 約 3 萬')
    expect(text).toContain('30,000')
    expect(text).toContain('免費額度')
    expect(text).toContain('qwen')
    expect(text).toContain('qwen-a → qwen-b')
    expect(text).toContain('24 小時')

    await act(async () => { q('activate-consent-agree')!.click() })
    await act(async () => { q('activate-consent-go')!.click() })
    await vi.waitFor(() => expect(confirmed).toEqual(['grant_1']))
    const grant = calls.find((c) => c.url.endsWith('/v1/library/grants'))!
    expect(grant.body).toMatchObject({ max_calls: 1, max_tokens: 30000, ttl_hours: 24 })
  })

  it('in English the disclosure carries the token cap too', async () => {
    await i18n.changeLanguage('en')
    stubRuntime([])
    await act(async () => { host().render(<ActivateConsent runIds={[RUN]} busy={false} onConfirm={() => undefined} onCancel={() => undefined} />) })
    await vi.waitFor(() => expect(q('activate-consent-disclosure')).toBeTruthy())
    expect(q('activate-consent-disclosure')!.textContent).toContain('30,000 tokens')
    expect(q('activate-consent-disclosure')!.textContent).toContain('Free quota')
    await i18n.changeLanguage('zh-TW')
  })

  it('two sources: 2 份 × 約 3 萬 = 60,000, and the token input starts at and is capped by that default', async () => {
    await i18n.changeLanguage('zh-TW')
    stubRuntime([], { preview: preview2 })
    await act(async () => { host().render(<ActivateConsent runIds={[RUN, 'ing_run_2']} busy={false} onConfirm={() => undefined} onCancel={() => undefined} />) })
    await vi.waitFor(() => expect(q('activate-consent-disclosure')).toBeTruthy())
    const text = q('activate-consent-disclosure')!.textContent ?? ''
    expect(text).toContain('2 份 × 約 3 萬')
    expect(text).toContain('60,000')
    const input = q('activate-consent-tokens') as HTMLInputElement
    expect(input.value).toBe('60000')
    expect(input.min).toBe('1')
    expect(input.max).toBe('60000')
  })

  it('lowering the token input changes the grant body; raising it is held at the default', async () => {
    await i18n.changeLanguage('zh-TW')
    const setValue = (value: string) => {
      const input = q('activate-consent-tokens') as HTMLInputElement
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    }
    for (const [typed, sent] of [['20000', 20000], ['999999', 60000]] as const) {
      const calls: Call[] = []
      stubRuntime(calls, { preview: preview2 })
      await act(async () => { host().render(<ActivateConsent runIds={[RUN, 'ing_run_2']} busy={false} onConfirm={() => undefined} onCancel={() => undefined} />) })
      await vi.waitFor(() => expect(q('activate-consent-tokens')).toBeTruthy())
      await act(async () => { setValue(typed) })
      await act(async () => { q('activate-consent-agree')!.click() })
      await act(async () => { q('activate-consent-go')!.click() })
      await vi.waitFor(() => expect(calls.some((c) => c.url.endsWith('/v1/library/grants'))).toBe(true))
      const grant = calls.find((c) => c.url.endsWith('/v1/library/grants'))!
      expect(grant.body).toMatchObject({ max_calls: 2, max_tokens: sent })
      expect(grant.body).not.toHaveProperty('max_cost_usd')
      expect(grant.body).not.toHaveProperty('price_per_mtok_usd')
      act(() => { root?.unmount() }); root = null; document.body.innerHTML = ''; vi.unstubAllGlobals()
    }
  })

  it('growOnly has no plain path: grow needs the tick', async () => {
    await i18n.changeLanguage('zh-TW')
    stubRuntime([])
    await act(async () => { host().render(<ActivateConsent runIds={[RUN]} busy={false} growOnly onConfirm={() => undefined} onCancel={() => undefined} />) })
    await vi.waitFor(() => expect(q('activate-consent-disclosure')).toBeTruthy())
    expect((q('activate-consent-go') as HTMLButtonElement).disabled).toBe(true)
    await act(async () => { q('activate-consent-agree')!.click() })
    expect((q('activate-consent-go') as HTMLButtonElement).disabled).toBe(false)
  })

  it('says so when the staging run is gone', async () => {
    await i18n.changeLanguage('zh-TW')
    stubRuntime([], { previewStatus: 404 })
    await act(async () => { host().render(<ActivateConsent runIds={[RUN]} busy={false} growOnly onConfirm={() => undefined} onCancel={() => undefined} />) })
    await vi.waitFor(() => expect(q('activate-consent-gone')).toBeTruthy())
    expect((q('activate-consent-go') as HTMLButtonElement).disabled).toBe(true)
  })
})

describe('LibraryView later consent', () => {
  it('a source page has a 成長 button that grants, then re-activates the run with the grant id', async () => {
    await i18n.changeLanguage('zh-TW')
    const calls: Call[] = []
    stubRuntime(calls)
    await act(async () => { host().render(<LibraryView closeToken={0} onDrawer={() => undefined} />) })
    await vi.waitFor(() => expect(q('lib-source')).toBeTruthy())
    expect(q('lib-grow-source')).toBeNull() // no source open yet
    await act(async () => { q('lib-source')!.click() })
    await vi.waitFor(() => expect(q('lib-grow-source')).toBeTruthy())
    expect(q('lib-grow-source')!.textContent).toBe('成長')

    await act(async () => { q('lib-grow-source')!.click() })
    await vi.waitFor(() => expect(q('activate-consent-disclosure')).toBeTruthy())
    expect(calls.some((c) => c.url.includes('/activate-growth/preview') && JSON.stringify(c.body) === JSON.stringify({ run_ids: [RUN] }))).toBe(true)
    await act(async () => { q('activate-consent-agree')!.click() })
    await act(async () => { q('activate-consent-go')!.click() })

    await vi.waitFor(() => expect(q('lib-grow-note')).toBeTruthy())
    const activate = calls.find((c) => c.url.endsWith(`/v1/knowledge/${RUN}/activate`))!
    expect(activate.method).toBe('POST')
    expect(activate.body).toEqual({ grant_id: 'grant_1' })
  })
})
