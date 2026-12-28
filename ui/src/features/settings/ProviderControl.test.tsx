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
    billing: 'subscription',
    fallback: true,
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
    usage_capability: '',
    model_chain: [{ capability: 'GENERAL', models: [] }],
    chain_next: null,
  }
}

const keyCard = (id = 'openai', label = 'OpenAI') => ({
  ...codexCard(null), id, label, kind: 'cloud', billing: 'paid', configured: true, model: 'gpt-x',
  credential: { hint: '···abcd', docs_url: 'https://example.invalid' }, known_models: ['gpt-x'],
})

const view = (...cards: unknown[]) => ({
  active: null,
  next_route: null,
  fallback_order: cards.map((c) => (c as { id: string }).id),
  unavailable_routes: 0,
  providers: cards,
})

let root: Root | null = null

afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

type OnFetch = (url: string, method: string, body: string) => unknown

async function mount(card: unknown, onFetch: OnFetch = () => view(card)) {
  await i18n.changeLanguage('zh-TW')
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => ({
    ok: true,
    status: 200,
    json: async () => onFetch(String(input), (init?.method ?? 'GET').toUpperCase(), String(init?.body ?? '')),
  })))
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root!.render(<ProviderControl />) })
  await vi.waitFor(() => expect(host.querySelector('.sai-chain__row')).toBeTruthy())
  await act(async () => { host.querySelector<HTMLButtonElement>('.sai-chain__row button')!.click() })
  return document.querySelector<HTMLElement>('[role="dialog"]')!
}

const buttons = (el: HTMLElement) => [...el.querySelectorAll('button')].map((b) => b.textContent?.trim())
const button = (el: HTMLElement, text: string) => [...el.querySelectorAll('button')].find((b) => b.textContent?.trim() === text)!

describe('the page', () => {
  it('has the chain list and no provider card grid', async () => {
    await mount(codexCard({ state: 'SIGNED_IN', in_progress: false }))
    expect(document.querySelector('.sai-engines__grid')).toBeNull()
    expect(document.querySelector('.sai-engine-card')).toBeNull()
    expect(document.querySelector('.sai-chain__row')).toBeTruthy()
  })
})

describe('新增供應商', () => {
  it('starts on Groq with its model, and lists Qwen last before 自訂', async () => {
    await mount({ ...keyCard('groq', 'Groq'), billing: 'free', model: 'openai/gpt-oss-120b', known_models: ['openai/gpt-oss-120b'] })
    await act(async () => { button(document.body, '+ 新增供應商').click() })
    const dialog = [...document.querySelectorAll<HTMLElement>('[role="dialog"]')].find((d) => d.textContent?.includes('已知服務商的 endpoint 已內建'))!
    const [provider, model] = [...dialog.querySelectorAll('[role="combobox"]')].map((c) => c.querySelector('.sai-listbox__value')?.textContent)
    expect([provider, model]).toEqual(['Groq', 'openai/gpt-oss-120b'])
    await act(async () => { dialog.querySelector<HTMLButtonElement>('[role="combobox"]')!.click() })
    const options = [...document.querySelectorAll('[role="option"]')].map((o) => o.textContent?.trim())
    expect(options.slice(-2)).toEqual(['Qwen', '自訂（本機/OpenAI 相容）'])
  })
})

describe('subscription sign in, in the editor', () => {
  it('offers sign out when signed in', async () => {
    const drawer = await mount(codexCard({ state: 'SIGNED_IN', in_progress: false }))
    expect(drawer.textContent).toContain('已用 ChatGPT 登入')
    expect(buttons(drawer)).toContain('登出')
    expect(buttons(drawer)).not.toContain('登入')
    expect(drawer.textContent).toContain('只限本機個人使用')
  })

  it('offers sign in when signed out and shows that state as the status', async () => {
    const drawer = await mount(codexCard({ state: 'SIGNED_OUT', in_progress: false }))
    expect(buttons(drawer)).toContain('登入')
    expect(buttons(drawer)).not.toContain('登出')
    expect(drawer.querySelector('[data-testid="provider-status"]')?.textContent).toBe('尚未登入')
    expect(drawer.textContent).not.toContain('未設定金鑰')
  })

  it('offers no sign in when Codex is missing', async () => {
    const drawer = await mount(codexCard({ state: 'NOT_FOUND', in_progress: false }))
    expect(drawer.textContent).toContain('找不到 Codex')
    expect(buttons(drawer)).not.toContain('登入')
  })

  it('tells the person to finish in the browser and blocks a second sign in', async () => {
    const drawer = await mount(codexCard({ state: 'SIGNED_OUT', in_progress: true }))
    expect(drawer.textContent).toContain('請在瀏覽器完成 ChatGPT 登入…')
    expect(button(drawer, '登入').disabled).toBe(true)
  })

  it('polls until the sign in finishes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      let signedIn = false
      await mount(codexCard({ state: 'SIGNED_OUT', in_progress: true }), () =>
        view(codexCard(signedIn ? { state: 'SIGNED_IN', in_progress: false } : { state: 'SIGNED_OUT', in_progress: true })),
      )
      signedIn = true
      await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
      const drawer = document.querySelector<HTMLElement>('[role="dialog"]')!
      expect(buttons(drawer)).toContain('登出')
      expect(drawer.textContent).not.toContain('請在瀏覽器完成')
    } finally {
      vi.useRealTimers()
    }
  })

  it('stops waiting after five minutes, reads once more, and offers sign in again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const waiting = codexCard({ state: 'SIGNED_OUT', in_progress: true })
      let reads = 0
      await mount(waiting, (url) => { if (url.endsWith('/v1/providers')) reads += 1; return view(waiting) })
      await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60 * 1000) })
      const before = reads
      await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
      const drawer = document.querySelector<HTMLElement>('[role="dialog"]')!
      expect(reads).toBe(before + 1)
      expect(drawer.textContent).not.toContain('請在瀏覽器完成')
      expect(button(drawer, '登入').disabled).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  it('disables the switch when the environment fixes it', async () => {
    const drawer = await mount(codexCard({ state: 'SIGNED_IN', in_progress: false }, 'SAI_CODEX_SUBSCRIPTION'))
    expect(drawer.querySelector<HTMLButtonElement>('[role="switch"]')?.disabled).toBe(true)
    expect(drawer.textContent).toContain('訂閱登入請見安裝說明')
    expect(drawer.textContent).not.toContain('SAI_CODEX_SUBSCRIPTION')
    expect(drawer.textContent).not.toContain('.env.local')
  })

  it('keeps environment variable names out of the subscription drawer, including Advanced', async () => {
    const drawer = await mount({
      ...codexCard({ state: 'SIGNED_IN', in_progress: false }, 'SAI_CODEX_SUBSCRIPTION'),
      env_var: 'SAI_CODEX_MODEL',
      env_overridden: true,
      model_source: 'settings',
    })
    await act(async () => { drawer.querySelector<HTMLButtonElement>('.sai-drawer__adv-toggle')!.click() })
    expect(drawer.querySelector('.sai-drawer__adv')).toBeTruthy()
    expect(drawer.textContent).not.toMatch(/\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/)
    expect(drawer.textContent).not.toContain('.env.local')
  })

  it('titles a named local engine 名稱（本機）', async () => {
    const drawer = await mount({
      ...keyCard('local_openai_compatible', '本機'), kind: 'local', billing: 'local', local: true, model: 'qwen2.5:7b',
    })
    expect(drawer.querySelector('.sai-dialog-shell__title')?.textContent).toBe('qwen2.5:7b（本機）')
    expect(document.querySelector('.sai-chain__name')?.textContent).toBe('qwen2.5:7b（本機）')
  })

  it('titles an unnamed local engine 本機模型', async () => {
    const drawer = await mount({
      ...keyCard('local_openai_compatible', '本機'), kind: 'local', billing: 'local', local: true, model: '',
    })
    expect(drawer.querySelector('.sai-dialog-shell__title')?.textContent).toBe('本機模型')
    expect(document.querySelector('.sai-chain__name')?.textContent).toBe('本機模型')
  })
})

const signedIn = { state: 'SIGNED_IN', in_progress: false }

const fallbackSwitch = (drawer: HTMLElement) =>
  drawer.querySelector<HTMLButtonElement>('[role="switch"][aria-label$="可以當備援"]')!
const rowStatus = () => document.querySelector('.sai-chain__row [data-testid="provider-status"]')?.textContent
const drawerStatus = (drawer: HTMLElement) => drawer.querySelector('[data-testid="provider-status"]')?.textContent

const available = (model: string) => ({
  provider: 'openai', model, health: 'AVAILABLE', last_checked_at: '2026-11-06T01:00:00+00:00',
  last_success_at: '2026-11-06T01:00:00+00:00', last_failure_at: null, cooldown_until: null,
  last_error_code: null, last_latency_ms: 300,
})

async function openPicker(drawer: HTMLElement) {
  await act(async () => { drawer.querySelector<HTMLButtonElement>('[aria-haspopup="listbox"]')!.click() })
  return [...document.querySelectorAll('[role="option"]')].map((o) => o.querySelector('.sai-listbox__label')?.textContent)
}

describe('the editor', () => {
  it('holds the switch, fallback, moves and model, and none of the removed blocks', async () => {
    const drawer = await mount(keyCard())
    expect(drawer.querySelector('[role="switch"]')).toBeTruthy()
    expect(drawer.textContent).toContain('可以當備援')
    expect(buttons(drawer)).toEqual(expect.arrayContaining(['上移', '下移', '測試連線', '儲存']))
    expect(drawer.querySelector('[aria-haspopup="listbox"]')).toBeTruthy()
    for (const gone of ['設為首選', '首選', '帳戶用量', '設定追蹤額度', 'Sai 已使用', '查看主控台', 'API 費用', '目前提供']) {
      expect(drawer.textContent).not.toContain(gone)
    }
    expect(drawer.querySelector('.sai-drawer__custom-model, .sai-drawer__chain')).toBeNull()
  })

  it('上移, 下移 and 可以當備援 save the whole chain', async () => {
    const a = keyCard('openai', 'OpenAI')
    const b = keyCard('groq', 'Groq')
    const chains: { order: string[]; fallback: Record<string, boolean> }[] = []
    const drawer = await mount(a, (url, _method, body) => {
      if (url.includes('/chain')) chains.push(JSON.parse(body))
      return view(a, b)
    })
    expect(button(drawer, '上移').disabled).toBe(true)
    await act(async () => { button(drawer, '下移').click() })
    await vi.waitFor(() => expect(chains).toHaveLength(1))
    expect(chains[0].order).toEqual(['groq', 'openai'])
    await act(async () => { fallbackSwitch(drawer).click() })
    await vi.waitFor(() => expect(chains).toHaveLength(2))
    expect(chains[1].fallback).toEqual({ openai: false, groq: true })
  })

  it('the subscription moves down while it is on, and the save names it', async () => {
    const codex = codexCard({ state: 'SIGNED_IN', in_progress: false })
    const others = [keyCard('openai', 'OpenAI'), keyCard('groq', 'Groq')]
    const chains: { order: string[] }[] = []
    const drawer = await mount(codex, (url, _method, body) => {
      if (url.includes('/chain')) chains.push(JSON.parse(body))
      return view(codex, ...others)
    })
    expect(drawer.textContent).not.toContain('固定排第一')
    expect(button(drawer, '上移').disabled).toBe(true)
    await act(async () => { button(drawer, '下移').click() })
    await vi.waitFor(() => expect(chains).toHaveLength(1))
    expect(chains[0].order).toEqual(['openai', 'codex_subscription', 'groq'])
  })

  it('可以當備援 is off for a pay-per-use provider reported as not a fallback, and a move keeps it off', async () => {
    const a = { ...keyCard('openai', 'OpenAI'), fallback: false }
    const b = { ...keyCard('groq', 'Groq'), billing: 'free' }
    const chains: { order: string[]; fallback: Record<string, boolean> }[] = []
    const drawer = await mount(a, (url, _method, body) => {
      if (url.includes('/chain')) chains.push(JSON.parse(body))
      return view(a, b)
    })
    expect(fallbackSwitch(drawer).getAttribute('aria-checked')).toBe('false')
    await act(async () => { button(drawer, '下移').click() })
    await vi.waitFor(() => expect(chains).toHaveLength(1))
    expect(chains[0].fallback).toEqual({ openai: false, groq: true })
  })

  it('lists Codex 預設 first, then the live Codex list', async () => {
    const card = codexCard(signedIn)
    let asked = false
    const drawer = await mount(card, (url) => {
      if (!url.includes('/models')) return view(card)
      asked = true
      return { ok: true, models: ['gpt-6.1-sol', 'gpt-6-luna'], source: 'live', error: null }
    })
    await vi.waitFor(() => expect(asked).toBe(true))
    await act(async () => {})
    expect(await openPicker(drawer)).toEqual(['Codex 預設', 'gpt-6.1-sol', 'gpt-6-luna'])
    expect(drawer.textContent).toContain('測試連線會用掉一次 ChatGPT 方案額度，不按量計費。')
  })

  it('says when the live Codex list failed and the configured list shows', async () => {
    const card = { ...codexCard(signedIn), known_models: ['gpt-a'] }
    const drawer = await mount(card, (url) =>
      url.includes('/models') ? { ok: true, models: ['gpt-a'], source: 'config', error: 'BAD_RESPONSE' } : view(card))
    await vi.waitFor(() => expect(drawer.textContent).toContain('無法取得即時清單'))
    expect(await openPicker(drawer)).toEqual(['Codex 預設', 'gpt-a'])
  })

  it('saves Codex 預設 as an empty model, which clears a saved one', async () => {
    const card = { ...codexCard(signedIn), model: 'gpt-a', known_models: ['gpt-a'] }
    const posts: string[] = []
    const drawer = await mount(card, (url, method, body) => {
      if (method === 'POST') posts.push(`${url} ${body}`)
      return { ...view(card), check: null }
    })
    await openPicker(drawer)
    await act(async () => {
      ;[...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent?.includes('Codex 預設'))!.click()
    })
    await act(async () => { button(drawer, '儲存').click() })
    await vi.waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0]).toMatch(/\/v1\/providers\/codex_subscription\/settings \{"model":""\}/)
  })
  it('follows a model the runtime changed while the drawer is open, so Save does not write the old one back', async () => {
    const card = keyCard()
    const moved = { ...card, model: 'gpt-y', known_models: ['gpt-x', 'gpt-y'] }
    const posts: string[] = []
    let current: unknown = card
    const drawer = await mount(card, (url, method, body) => {
      if (method === 'POST') {
        posts.push(`${url} ${body}`)
        current = moved
      }
      return { ...view(current), check: null }
    })
    await act(async () => { button(drawer, '測試連線').click() })
    await vi.waitFor(() => expect(posts).toHaveLength(1))
    await act(async () => { button(drawer, '儲存').click() })
    await vi.waitFor(() => expect(drawer.textContent).toContain('已儲存'))
    expect(posts.slice(1)).toEqual([])
  })
  it('a refused save says why, without the connection hint', async () => {
    const drawer = await mount(keyCard())
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 500,
      json: async () => ({ ok: false, error: 'settings_not_saved', reason: 'write_failed' }) })))
    await act(async () => { button(drawer, '儲存').click() })
    await vi.waitFor(() => expect(drawer.querySelector('[role="alert"]')?.textContent).toMatch(/^設定沒有存檔/))
    expect(drawer.querySelector('[role="alert"]')?.textContent).not.toContain('請先檢查執行環境')
  })
})

describe('one status rule for the list and the editor', () => {
  it('says 可用 in both when the provider is on and its model works', async () => {
    const card = { ...keyCard(), health: 'AVAILABLE', route: available('gpt-x') }
    const drawer = await mount(card)
    expect(rowStatus()).toBe('可用')
    expect(drawerStatus(drawer)).toBe('可用')
  })

  it('says 停用 in both when the provider is off, and the editor keeps the last check below', async () => {
    const card = { ...codexCard(signedIn), enabled: false, configured: true, health: 'AVAILABLE', route: available('') }
    const drawer = await mount(card)
    expect(rowStatus()).toBe('停用')
    expect(drawerStatus(drawer)).toBe('停用')
    expect(drawer.querySelector('.sai-drawer__hint')?.textContent).toMatch(/檢查：可用/)
  })

  it('says Ollama 沒有執行 for a local model that lost its connection', async () => {
    const card = {
      ...keyCard('local_openai_compatible', '本機'), kind: 'local', billing: 'local', local: true, model: 'qwen2.5:7b', health: 'DEGRADED',
      route: { ...available('qwen2.5:7b'), health: 'DEGRADED', last_error_code: 'NETWORK' },
    }
    const drawer = await mount(card)
    expect(rowStatus()).toBe('Ollama 沒有執行')
    expect(drawerStatus(drawer)).toBe('Ollama 沒有執行')
  })
})

describe('the background model check', () => {
  it('可以當備援 is a switch, like 啟用', async () => {
    const drawer = await mount(keyCard())
    expect(fallbackSwitch(drawer).getAttribute('aria-checked')).toBe('true')
    expect(drawer.querySelector('input[type="checkbox"]')).toBeNull()
  })

  it('shows 檢查中 for a model still waiting, and no 尚未檢查 group', async () => {
    const card = { ...keyCard(), health: 'AVAILABLE', route: available('gpt-x') }
    const drawer = await mount(card, (url) => url.includes('/models')
      ? { ok: true, models: ['gpt-x', 'gpt-y'], source: 'live', error: null }
      : { ...view(card), check_all: { running: true, checking: { openai: ['gpt-y'] }, started_at: null, finished_at: null } })
    await vi.waitFor(async () => expect(await openPicker(drawer)).toContain('gpt-y'))
    const groups = [...document.querySelectorAll('[role="listbox"] [role="group"]')].map((g) => document.getElementById(g.getAttribute('aria-labelledby')!)!.textContent)
    expect(groups).toEqual(['可用', '檢查中'])
    const row = [...document.querySelectorAll('[role="option"]')].find((o) => o.textContent?.includes('gpt-y'))!
    expect(row.querySelector('.d-badge')?.textContent).toBe('檢查中')
  })
})
