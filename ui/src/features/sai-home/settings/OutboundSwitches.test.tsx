/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import { ToastProvider } from '../shell/Toast'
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
      if (url.includes('/reflex')) return json({ jev_shadow: false, jev_domain_shadow: false, domain_names: false, key_configured: false, active: false })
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
  const reflex = (over: Record<string, boolean>) => ({ jev_shadow: false, jev_domain_shadow: false, domain_names: false, jev_evidence_formal: false, key_configured: true, active: false, ...over })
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
