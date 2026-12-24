/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../../components/Toast'
import { i18n } from '../../../i18n'
import { GoogleDriveSource } from './GoogleDriveSource'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const buttons = () => [...document.querySelectorAll('.sn-set-ext button')].map((b) => b.textContent)

it('only connects and disconnects: files are picked in the Library', async () => {
  await i18n.changeLanguage('zh-TW')
  let connected = true
  vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === 'DELETE') { connected = false; return json({ ok: true, revoked: true }) }
    return json({ ok: true, configured: true, picker_configured: true, connected, imports: [{ external_id: 'doc1', title: '讀書計畫', run_id: 'run-1', state: 'active', active: true }] })
  }))
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root!.render(<ToastProvider><GoogleDriveSource /></ToastProvider>) })
  await vi.waitFor(() => expect(buttons()).toEqual(['中斷連線']))
  expect(host.textContent).not.toContain('讀書計畫')
  await act(async () => { document.querySelector<HTMLElement>('.sn-set-ext button')!.click() })
  await vi.waitFor(() => expect(buttons()).toEqual(['連線']))
})
