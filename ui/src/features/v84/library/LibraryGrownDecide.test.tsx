/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import { Concepts } from './rows'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLElement | null = null
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  vi.unstubAllGlobals()
})

it('keeps an unconfirmed concept and says so when 不對 fails', async () => {
  setAppLocale('zh-TW')
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 409, json: async () => ({ ok: false, error: 'already_decided' }) })))
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(<Concepts concepts={[{ id: 'c2', title: '節點', kind: 'CONCEPT', status: 'CANDIDATE', revision: 0 }]} />)
  })
  const row = host.querySelector('[data-testid="v85-concept-unconfirmed"]')
  expect(row?.textContent).toContain('節點')
  await act(async () => {
    ;[...(row?.querySelectorAll('button') ?? [])].find((b) => b.textContent === '不對')?.click()
    await new Promise((r) => setTimeout(r, 0))
  })
  expect(host.querySelector('[data-testid="v85-concept-unconfirmed"]')?.textContent).toContain('節點')
  expect(host.querySelector('[role="alert"]')?.textContent).toBe('沒有完成。請再試一次。')
})
