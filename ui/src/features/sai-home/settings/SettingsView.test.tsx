/**
 * @vitest-environment happy-dom
 */
import { act, StrictMode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import { driveArrival } from './driveArrival'
import { SettingsView } from './SettingsView'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Call = { method: string; url: string }

function engineCard() {
  return {
    id: 'openai',
    label: 'OpenAI',
    kind: 'cloud',
    configured: true,
    enabled: true,
    credential: { env: 'OPENAI_API_KEY', hint: null, docs_url: 'https://example.invalid' },
    model: 'gpt-test',
    model_source: 'config',
    env_var: 'OPENAI_API_KEY',
    env_model: null,
    config_model: 'gpt-test',
    env_overridden: false,
    endpoint: null,
    known_models: ['gpt-test'],
    health: 'UNKNOWN',
    route: null,
    other_routes: [],
    usage_observed: [],
    usage_provider_reported: null,
    usage_capability: '',
    model_chain: [],
    chain_next: null,
  }
}

function controlView() {
  const card = engineCard()
  return {
    active: null,
    next_route: null,
    fallback_order: ['openai'],
    unavailable_routes: 0,
    providers: [card],
  }
}

function json(body: unknown) {
  return { ok: true, status: 200, json: async () => body }
}

let root: Root | null = null

afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('SettingsView opened for Google Drive', () => {
  it('keeps the Google Drive section in view and focused while the page grows, until the person acts', async () => {
    let grow = () => {}
    vi.stubGlobal('ResizeObserver', class { constructor(cb: () => void) { grow = cb } observe() {} disconnect() { grow = () => {} } })
    vi.stubGlobal('fetch', () => new Promise(() => {}))
    const shown: (string | null)[] = []
    vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(function (this: Element) { shown.push(this.getAttribute('aria-labelledby')) })
    const open = async () => {
      root = createRoot(document.body.appendChild(document.createElement('div')))
      await act(async () => { root!.render(<StrictMode><SettingsView onReplayFirstRun={() => undefined} /></StrictMode>) })
    }
    driveArrival.open()
    await open()
    grow()
    expect(document.activeElement?.id).toBe('sn-set-drive')
    expect(new Set(shown)).toEqual(new Set(['sn-set-drive']))
    const before = shown.length
    window.dispatchEvent(new Event('wheel'))
    grow()
    expect(shown.length).toBe(before)

    act(() => root!.unmount())
    await open()
    expect(shown.length, 'any other way in opens at the top').toBe(before)
  })
})

describe('SettingsView model providers', () => {
  it('opens a provider from the chain and posts a connection check whose report is shown', async () => {
    await i18n.changeLanguage('zh-TW')
    const view = controlView()
    const calls: Call[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = (init?.method ?? 'GET').toUpperCase()
      calls.push({ method, url })
      if (url.includes('/v1/providers/openai/check')) {
        return json({
          ...view,
          check: {
            ok: true,
            provider: 'openai',
            model: 'gpt-test',
            latency_ms: 12,
            error_code: null,
            message: null,
            usage: { input_tokens: 1, output_tokens: 2, total_tokens: 3 },
          },
        })
      }
      if (url.includes('/models')) {
        return json({
          provider: 'openai',
          models: ['gpt-test'],
          source: 'config',
          current_model: 'gpt-test',
          current_listed: true,
          error: null,
        })
      }
      if (url.includes('/v1/providers')) return json(view)
      if (url.includes('gdrive')) {
        return json({ connected: false, configured: false, picker_configured: false, imports: [] })
      }
      if (url.includes('/reflex')) {
        return json({
          jev_shadow: false,
          jev_domain_shadow: false,
          key_configured: false,
          active: false,
        })
      }
      if (url.includes('read-now')) {
        return json({ youtube_model_transcript: false, source: 'default', active: false })
      }
      if (url.includes('/search')) {
        return json({
          enabled: false,
          key_configured: false,
          reading_enabled: false,
          workspace_allowed: false,
          available: false,
          standing_consent: null,
        })
      }
      return json({})
    }))

    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => {
      root!.render(<SettingsView onReplayFirstRun={() => undefined} />)
    })

    await vi.waitFor(() => {
      expect(document.querySelector('.sai-chain__row')).toBeTruthy()
    })
    expect(document.querySelector('.sai-engine-card')).toBeNull()
    expect(document.querySelector('.sai-engines .sn-set-key')).toBeNull()
    expect(document.querySelector('section[aria-labelledby="sai-engines-title"]')).toBeTruthy()

    await act(async () => { document.querySelector<HTMLButtonElement>('.sai-chain__row button')!.click() })
    const drawer = document.querySelector<HTMLElement>('[role="dialog"]')!
    expect(drawer.querySelectorAll('.sn-set-key')).toHaveLength(1)

    expect(drawer.querySelector('.sn-set-key input')).toBeNull()
    const editKey = drawer.querySelector<HTMLButtonElement>('[aria-label="編輯 OpenAI 金鑰"]')!
    expect(editKey.textContent).toBe('編輯')
    await act(async () => { editKey.click() })
    const input = drawer.querySelector<HTMLInputElement>('.sn-set-key input[type="password"]')!
    expect(input).toBeTruthy()
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'sk-not-saved')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { [...drawer.querySelectorAll('button')].find((b) => b.textContent === '取消')!.click() })
    expect(drawer.querySelector('.sn-set-key input')).toBeNull()
    expect(calls.some((c) => c.method === 'POST' && c.url.includes('/keys'))).toBe(false)

    const testButton = () => [...document.querySelectorAll('button')].find((b) => b.textContent?.includes('測試連線'))
    await vi.waitFor(() => { expect(testButton()).toBeTruthy() })
    await act(async () => { testButton()!.click() })

    await vi.waitFor(() => {
      expect(document.body.textContent).toContain('測試通過')
      expect(document.body.textContent).toContain('gpt-test')
      expect(document.body.textContent).toContain('個 token')
    })
    expect(calls.some((c) => c.method === 'POST' && c.url.includes('/v1/providers/openai/check'))).toBe(true)
  })
})
