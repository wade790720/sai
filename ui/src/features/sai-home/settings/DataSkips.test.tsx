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

async function mount(skipped: Record<string, number>, lang = 'zh-TW', status = 200) {
  await i18n.changeLanguage(lang)
  const fetch = vi.fn(async () => ({ ok: status === 200, status, json: async () => ({ ok: status === 200, skipped }) }))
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

  it('says row for one and rows for more in English', async () => {
    await mount({ conversations: 1, letters: 2 }, 'en')
    await vi.waitFor(() => expect(document.querySelectorAll('[data-testid="data-skips"] li')).toHaveLength(2))
    expect([...document.querySelectorAll('[data-testid="data-skips"] li')].map((li) => li.textContent))
      .toEqual(['Conversations: 1 row', "Today's letter: 2 rows"])
  })

  it('says the check failed instead of showing nothing', async () => {
    await mount({}, 'zh-TW', 500)
    await vi.waitFor(() => expect(document.querySelector('[data-testid="data-skips"] h2')?.textContent).toBe('沒能檢查你的資料'))
    expect(document.querySelectorAll('[data-testid="data-skips"] li')).toHaveLength(0)
  })
})
