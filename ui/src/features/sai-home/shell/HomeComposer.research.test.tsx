/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import { ResearchProvider } from '../../home/ResearchPanel'
import { useConversation } from '../../home/useConversation'
import { AttachmentsProvider } from '../../home/attachments/useAttachments'
import { HomeComposer } from './HomeComposer'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const searchAvailable = {
  available: true,
  enabled: true,
  workspace_allowed: true,
  key_configured: true,
  reading_enabled: true,
  provider: 'tavily',
  egress_host: 'api.tavily.com',
  max_searches_per_run: 2,
  budget_unit: 'credits',
  cost_per_search: 1,
  monthly_budget: 100,
  spent_this_month: 0,
  key_env: 'TAVILY_API_KEY',
  standing_consent: null,
}

function json(data: unknown, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
  })
}

function Harness() {
  const conv = useConversation()
  return (
    <AttachmentsProvider value={conv.attachments}>
      <ResearchProvider value={conv.research}>
        <HomeComposer
          onSend={(text) => { void conv.submit(text) }}
          onVideo={() => undefined}
          onRead={() => undefined}
          onFiles={() => undefined}
          onFocusChange={() => undefined}
          disabled={false}
        />
      </ResearchProvider>
    </AttachmentsProvider>
  )
}

describe('HomeComposer research mode', () => {
  let root: Root
  let host: HTMLDivElement
  const chatBodies: unknown[] = []

  afterEach(() => {
    act(() => { root.unmount() })
    host.remove()
    vi.unstubAllGlobals()
    chatBodies.length = 0
  })

  it('shows the research switch, consent choices, and posts research_mode with search_consent', async () => {
    await i18n.changeLanguage('zh-TW')
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = (init?.method ?? 'GET').toUpperCase()
      if (url.includes('/v1/settings/research-search')) return json(searchAvailable)
      if (url.includes('/v1/chat') && method === 'POST') {
        chatBodies.push(JSON.parse(String(init?.body ?? '{}')))
        return json({
          ok: true,
          answer: 'mock research answer',
          thread_id: 'thr-test',
          turn: { user_message_id: 'u1', assistant_message_id: 'a1' },
          metadata: {},
        })
      }
      if (url.includes('/v1/conversations')) return json({ threads: [] })
      if (url.includes('/v1/status')) return json({ ok: true })
      return json({})
    }))

    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root.render(<Harness />) })

    const switchBtn = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('研究模式'))
    expect(switchBtn).toBeTruthy()
    await act(async () => { switchBtn!.click() })
    await act(async () => { await Promise.resolve() })
    await act(async () => { await Promise.resolve() })

    expect(host.textContent).toContain('只用現有資料')
    expect(host.textContent).toContain('允許本次網路搜尋')

    const web = [...host.querySelectorAll('input[type="radio"]')].find((el) => {
      const label = el.closest('label')
      return label?.textContent?.includes('允許本次網路搜尋')
    }) as HTMLInputElement | undefined
    expect(web).toBeTruthy()
    await act(async () => { web!.click() })

    const box = host.querySelector('textarea')!
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set
      setter?.call(box, '研究一下這題')
      box.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => {
      box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    })
    await act(async () => { await Promise.resolve() })
    await act(async () => { await Promise.resolve() })

    expect(chatBodies.length).toBeGreaterThan(0)
    const body = chatBodies[0] as {
      research_mode?: boolean
      search_consent?: { granted?: boolean; provider?: string; max_searches?: number }
    }
    expect(body.research_mode).toBe(true)
    expect(body.search_consent?.granted).toBe(true)
    expect(body.search_consent?.provider).toBe('tavily')
    expect(body.search_consent?.max_searches).toBe(2)
  })
})
