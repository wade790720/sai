/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../i18n'
import type { ControlCenter, ProviderCard } from '../../lib/runtimeApi'
import { ChainOrder } from './ChainOrder'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const card = (id: string, billing: ProviderCard['billing'], fallback = true) =>
  ({ id, label: id, kind: billing === 'local' ? 'local' : 'cloud', billing, fallback, enabled: true }) as ProviderCard

const view = (cards: ProviderCard[]) => ({ providers: cards, fallback_order: cards.map((c) => c.id) }) as unknown as ControlCenter

let root: Root | null = null
afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

async function mount() {
  await i18n.changeLanguage('zh-TW')
  const posts: { order: string[]; fallback: Record<string, boolean> }[] = []
  vi.stubGlobal('fetch', vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body))
    posts.push(body)
    const byId = Object.fromEntries(start.map((c) => [c.id, c]))
    return { ok: true, status: 200, json: async () => view(body.order.map((id: string) => ({ ...byId[id], fallback: body.fallback[id] }))) }
  }))
  const start = [card('anthropic', 'paid'), card('qwen', 'free'), card('local_openai_compatible', 'local')]
  const onView = vi.fn()
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root!.render(<ChainOrder view={view(start)} onView={onView} />) })
  return { host, posts, onView }
}

const order = (host: HTMLElement) => [...host.querySelectorAll('li')].map((li) => li.getAttribute('data-id'))

describe('model chain order', () => {
  it('shows billing for each provider', async () => {
    const { host } = await mount()
    expect(host.textContent).toContain('按量付費')
    expect(host.textContent).toContain('免費額度')
    expect(host.textContent).toContain('本機模型')
  })

  it('drag and drop reorders and saves the whole order', async () => {
    const { host, posts, onView } = await mount()
    const rows = host.querySelectorAll('li')
    await act(async () => {
      rows[2].dispatchEvent(new Event('dragstart', { bubbles: true }))
      rows[0].dispatchEvent(new Event('drop', { bubbles: true, cancelable: true }))
    })
    expect(order(host)).toEqual(['local_openai_compatible', 'anthropic', 'qwen'])
    expect(posts.at(-1)?.order).toEqual(['local_openai_compatible', 'anthropic', 'qwen'])
    expect(onView).toHaveBeenCalled()
  })

  it('up and down buttons reorder', async () => {
    const { host, posts } = await mount()
    const down = host.querySelector<HTMLButtonElement>('[aria-label="anthropic 下移"]')!
    await act(async () => { down.click() })
    expect(posts.at(-1)?.order).toEqual(['qwen', 'anthropic', 'local_openai_compatible'])
  })

  it('unticking fallback saves it', async () => {
    const { host, posts } = await mount()
    const box = host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')[0]
    await act(async () => { box.click() })
    expect(posts.at(-1)?.fallback).toEqual({ anthropic: false, qwen: true, local_openai_compatible: true })
  })

  it('a failed save puts the old order back', async () => {
    const { host } = await mount()
    vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('down') }))
    const down = host.querySelector<HTMLButtonElement>('[aria-label="anthropic 下移"]')!
    await act(async () => { down.click() })
    await vi.waitFor(() => expect(host.textContent).toContain('順序沒有存成功'))
    expect(order(host)).toEqual(['anthropic', 'qwen', 'local_openai_compatible'])
  })
})
