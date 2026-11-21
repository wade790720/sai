/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import { DataSkips } from './DataSkips'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

async function mount(skipped: Record<string, number>) {
  await i18n.changeLanguage('zh-TW')
  const fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ ok: true, skipped }) }))
  vi.stubGlobal('fetch', fetch)
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root!.render(<DataSkips />) })
  return fetch
}

describe('DataSkips: rows of your data Sai could not read', () => {
  it('shows nothing when every store read all its rows', async () => {
    const fetch = await mount({})
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(document.querySelector('[data-testid="data-skips"]')).toBeNull()
  })

  it('names each store with skipped rows and how many', async () => {
    await mount({ conversations: 1, letters: 12, provider_settings: 1 })
    await vi.waitFor(() => expect(document.querySelectorAll('[data-testid="data-skips"] li')).toHaveLength(3))
    expect([...document.querySelectorAll('[data-testid="data-skips"] li')].map((li) => li.textContent))
      .toEqual(['對話：1 列', '今天的信：12 列', '模型設定：1 列'])
  })
})
