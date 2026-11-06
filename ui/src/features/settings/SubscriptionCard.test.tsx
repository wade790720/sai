/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../i18n'
import { ProviderControl } from './ProviderControl'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Login = { state: string; in_progress: boolean } | null

function codexCard(login: Login, forcedBy: string | null = null) {
  return {
    id: 'codex_subscription',
    label: 'ChatGPT 訂閱（Codex）',
    kind: 'subscription',
    configured: login?.state === 'SIGNED_IN',
    enabled: true,
    enabled_forced_by: forcedBy,
    login,
    credential: null,
    model: '',
    model_source: 'config',
    env_var: null,
    env_model: null,
    config_model: '',
    env_overridden: false,
    endpoint: null,
    known_models: [],
    health: 'UNKNOWN',
    route: null,
    other_routes: [],
    usage_observed: [],
    usage_provider_reported: null,
    usage_tracked: null,
    usage_capability: '',
    model_chain: [],
    chain_next: null,
  }
}

const view = (card: unknown) => ({
  active: null,
  next_route: null,
  fallback_order: ['codex_subscription'],
  unavailable_routes: 0,
  providers: [card],
})

let root: Root | null = null

afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

async function mount(card: unknown, onFetch: (url: string, method: string) => unknown = () => view(card)) {
  await i18n.changeLanguage('zh-TW')
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => ({
    ok: true,
    status: 200,
    json: async () => onFetch(String(input), (init?.method ?? 'GET').toUpperCase()),
  })))
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root!.render(<ProviderControl />) })
  await vi.waitFor(() => expect(document.querySelector('.sai-engine-card')).toBeTruthy())
  return host
}

const buttons = (host: HTMLElement) => [...host.querySelectorAll('button')].map((b) => b.textContent?.trim())

describe('subscription card', () => {
  it('offers sign out when signed in', async () => {
    const host = await mount(codexCard({ state: 'SIGNED_IN', in_progress: false }))
    expect(host.textContent).toContain('已用 ChatGPT 登入')
    expect(buttons(host)).toContain('登出')
    expect(buttons(host)).not.toContain('登入')
    expect(host.textContent).toContain('只限本機個人使用')
  })

  it('offers sign in when signed out and shows that state as the status', async () => {
    const host = await mount(codexCard({ state: 'SIGNED_OUT', in_progress: false }))
    expect(buttons(host)).toContain('登入')
    expect(buttons(host)).not.toContain('登出')
    expect(host.querySelector('.sai-engines__pill')?.textContent).toBe('尚未登入')
    expect(host.textContent).not.toContain('未設定金鑰')
  })

  it('offers no sign in when Codex is missing', async () => {
    const host = await mount(codexCard({ state: 'NOT_FOUND', in_progress: false }))
    expect(host.textContent).toContain('找不到 Codex')
    expect(buttons(host)).not.toContain('登入')
  })

  it('tells the person to finish in the browser and blocks a second sign in', async () => {
    const host = await mount(codexCard({ state: 'SIGNED_OUT', in_progress: true }))
    expect(host.textContent).toContain('請在瀏覽器完成 ChatGPT 登入…')
    const signIn = [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === '登入')
    expect(signIn?.disabled).toBe(true)
  })

  it('polls until the sign in finishes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      let signedIn = false
      const host = await mount(codexCard({ state: 'SIGNED_OUT', in_progress: true }), () =>
        view(codexCard(signedIn ? { state: 'SIGNED_IN', in_progress: false } : { state: 'SIGNED_OUT', in_progress: true })),
      )
      signedIn = true
      await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
      expect(buttons(host)).toContain('登出')
      expect(host.textContent).not.toContain('請在瀏覽器完成')
    } finally {
      vi.useRealTimers()
    }
  })

  it('disables the switch when the environment fixes it', async () => {
    const host = await mount(codexCard({ state: 'SIGNED_IN', in_progress: false }, 'SAI_CODEX_SUBSCRIPTION'))
    const sw = host.querySelector<HTMLButtonElement>('[role="switch"]')
    expect(sw?.disabled).toBe(true)
    expect(host.textContent).toContain('由 .env.local 的 SAI_CODEX_SUBSCRIPTION 控制')
  })
})
