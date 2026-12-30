/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import { ToastProvider } from '../../../components/Toast'
import { OutboundSwitches } from './OutboundSwitches'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const aboutYou = (portrait: boolean) => ({ ok: true, tenant_id: 'w', note: null, reading_enabled: true, portrait_enabled: portrait, max_chars: 20000 })

describe('OutboundSwitches: 「Sai 認識的你」', () => {
  it('shows the switch on by default and turns it off through the about-you settings', async () => {
    await i18n.changeLanguage('zh-TW')
    const puts: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/about-you/settings')) {
        puts.push(JSON.parse(String(init?.body)))
        return json(aboutYou(false))
      }
      if (url.includes('/v1/about-you')) return json(aboutYou(true))
      if (url.includes('/reflex')) return json({ jev_shadow: false, jev_domain_shadow: false, key_configured: false, active: false })
      if (url.includes('read-now')) return json({ youtube_model_transcript: false, source: 'default', active: false })
      return json({ enabled: false, key_configured: false, reading_enabled: false, workspace_allowed: false, available: false, standing_consent: null })
    }))
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root!.render(<ToastProvider><OutboundSwitches /></ToastProvider>) })
    const sw = () => document.querySelector<HTMLButtonElement>('[role="switch"][aria-label="「Sai 認識的你」"]')!
    await vi.waitFor(() => expect(sw().disabled).toBe(false))
    expect(sw().getAttribute('aria-checked')).toBe('true')
    await act(async () => { sw().click() })
    await vi.waitFor(() => expect(sw().getAttribute('aria-checked')).toBe('false'))
    expect(puts).toEqual([{ portrait_enabled: false }])
  })
})

describe('OutboundSwitches: Jev formal evidence (ADR-121)', () => {
  const reflex = (over: Record<string, boolean>) => ({ jev_shadow: false, jev_domain_shadow: false, jev_evidence_formal: false, key_configured: true, active: false, ...over })
  const mount = async (state: Record<string, boolean>, posts: unknown[]) => {
    await i18n.changeLanguage('zh-TW')
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/reflex')) {
        if (init?.method === 'POST') {
          const change = JSON.parse(String(init.body))
          posts.push(change)
          return json(reflex({ ...state, ...change }))
        }
        return json(reflex(state))
      }
      if (url.includes('/v1/about-you')) return json(aboutYou(true))
      if (url.includes('read-now')) return json({ youtube_model_transcript: false, source: 'default', active: false })
      return json({ enabled: false, key_configured: false, reading_enabled: false, workspace_allowed: false, available: false, standing_consent: null })
    }))
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root!.render(<ToastProvider><OutboundSwitches /></ToastProvider>) })
  }
  const sw = () => document.querySelector<HTMLButtonElement>(`[role="switch"][aria-label="${i18n.t('saiSetup:outbound.reflex_jev_evidence_formal')}"]`)!

  it('is off by default and needs the shadow switch first', async () => {
    await mount({}, [])
    await vi.waitFor(() => expect(sw()).not.toBeNull())
    expect(sw().getAttribute('aria-checked')).toBe('false')
    expect(sw().disabled).toBe(true)
    expect(document.body.textContent).toContain(i18n.t('saiSetup:outbound.reflexFormalNeedsShadow'))
  })

  it('turns on once the shadow switch is on', async () => {
    const posts: unknown[] = []
    await mount({ jev_shadow: true }, posts)
    await vi.waitFor(() => expect(sw().disabled).toBe(false))
    await act(async () => { sw().click() })
    await vi.waitFor(() => expect(sw().getAttribute('aria-checked')).toBe('true'))
    expect(posts).toEqual([{ jev_evidence_formal: true }])
  })
})

describe('OutboundSwitches: Tavily key', () => {
  it('saves a key, shows only that one is set, and removes it', async () => {
    await i18n.changeLanguage('zh-TW')
    let configured = false
    const posts: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/providers/keys')) {
        const body = JSON.parse(String(init?.body))
        posts.push(body)
        configured = !body.remove
        return json({ ok: true, written: body.remove ? [] : ['tavily'], skipped: [], removed: body.remove ?? [], providers: [] })
      }
      if (url.includes('/v1/about-you')) return json(aboutYou(true))
      if (url.includes('/reflex')) return json({ jev_shadow: false, jev_domain_shadow: false, key_configured: false, active: false })
      if (url.includes('read-now')) return json({ youtube_model_transcript: false, source: 'default', active: false })
      return json({ enabled: true, key_configured: configured, reading_enabled: true, workspace_allowed: false, available: false, standing_consent: null })
    }))
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root!.render(<ToastProvider><OutboundSwitches /></ToastProvider>) })

    const input = () => document.querySelector<HTMLInputElement>('input[aria-label="貼上你的 Tavily API 金鑰"]')
    await vi.waitFor(() => expect(input()).not.toBeNull())
    expect(document.body.textContent).toContain('沒有金鑰時，Sai 不會上網搜尋。')
    expect(input()!.type).toBe('password')
    await act(async () => {
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      set.call(input()!, 'tvly-test-ui-0000')
      input()!.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { input()!.form!.requestSubmit() })
    const remove = () => document.querySelector<HTMLButtonElement>('button[aria-label="移除 Tavily 金鑰"]')
    await vi.waitFor(() => expect(remove()).not.toBeNull())
    expect(document.body.textContent).not.toContain('tvly-test-ui-0000')

    await act(async () => { remove()!.click() })
    await vi.waitFor(() => expect(input()).not.toBeNull())
    expect(posts).toEqual([{ tavily: 'tvly-test-ui-0000' }, { remove: ['tavily'] }])
  })
})

describe('OutboundSwitches: external read', () => {
  it('stays off until the person turns on 讓外部工具讀取', async () => {
    await i18n.changeLanguage('zh-TW')
    const posts: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/v1/settings/mcp-read')) {
        if (init?.method === 'POST') {
          const body = JSON.parse(String(init.body))
          posts.push(body)
          return json({ ok: true, v: 1, allowed: body.allowed })
        }
        return json({ ok: true, v: 1, allowed: false })
      }
      if (url.includes('/v1/about-you')) return json(aboutYou(true))
      if (url.includes('/reflex')) return json({ jev_shadow: false, jev_domain_shadow: false, jev_evidence_formal: false, key_configured: false, active: false })
      if (url.includes('read-now')) return json({ youtube_model_transcript: false, source: 'default', active: false })
      return json({ enabled: false, key_configured: false, reading_enabled: false, workspace_allowed: false, available: false, standing_consent: null })
    }))
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root!.render(<ToastProvider><OutboundSwitches /></ToastProvider>) })
    const sw = () => document.querySelector<HTMLButtonElement>('[role="switch"][aria-label="讓外部工具讀取"]')!
    await vi.waitFor(() => expect(sw().disabled).toBe(false))
    expect(sw().getAttribute('aria-checked')).toBe('false')
    await act(async () => { sw().click() })
    await vi.waitFor(() => expect(sw().getAttribute('aria-checked')).toBe('true'))
    expect(posts).toEqual([{ allowed: true }])
  })
})

it.each([
  ['zh-TW', '雲端服務會讓文字離開這台電腦，只開本機模型時不會離開'],
  ['en', 'with a cloud service it leaves this computer, with only a local model it stays here'],
])('the switch of the portrait says whether the text leaves this computer (%s)', async (lang, said) => {
  await i18n.changeLanguage(lang)
  vi.stubGlobal('fetch', vi.fn(async () => json(aboutYou(true))))
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root!.render(<ToastProvider><OutboundSwitches /></ToastProvider>) })
  expect(host.textContent).toContain(said)
})
