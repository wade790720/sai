/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { I18nextProvider } from 'react-i18next'
import { afterEach, expect, it, vi } from 'vitest'
import { AppErrorBoundary } from './AppErrorBoundary'
import i18n, { i18nReady } from './i18n'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

function Broken(): never {
  throw new Error('drawing failed')
}

it('shows a message and a reload button when a screen throws while drawing', async () => {
  await i18nReady
  const logged = vi.spyOn(console, 'error').mockImplementation(() => undefined)
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<I18nextProvider i18n={i18n}><AppErrorBoundary><Broken /></AppErrorBoundary></I18nextProvider>))

  expect(host.textContent).toContain('這一頁顯示不出來')
  expect(host.querySelector('button')!.textContent).toBe('重新整理')
  expect(logged.mock.calls.some((call) => call[0] instanceof Error && call[0].message === 'drawing failed')).toBe(true)
})

it('draws its children when nothing throws', () => {
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<AppErrorBoundary><p>fine</p></AppErrorBoundary>))
  expect(host.textContent).toBe('fine')
})
