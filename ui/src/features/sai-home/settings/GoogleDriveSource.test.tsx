/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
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
const file = (state: string) => ({
  external_id: 'doc1', title: '讀書計畫', mime_type: 'application/vnd.google-apps.document', run_id: 'run-1', staged_at: null,
  state, active: state === 'active',
})

async function mount(initial = 'active') {
  await i18n.changeLanguage('zh-TW')
  let state = initial
  const posts: { url: string; body: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    if (init?.method === 'POST') {
      posts.push({ url, body: JSON.parse(String(init.body)) })
      if (url.endsWith('/deactivate')) state = 'off'
      return json({ ok: true, run_id: 'run-1', state, active: state === 'active' })
    }
    return json({ ok: true, configured: true, picker_configured: true, connected: true, imports: [file(state)] })
  }))
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root!.render(<ToastProvider><GoogleDriveSource /></ToastProvider>) })
  return posts
}

const row = () => document.querySelector('[aria-label="來自 Google Drive 的檔案"] li')!
const buttons = () => [...row().querySelectorAll('button')].map((b) => b.textContent)

describe('GoogleDriveSource: an import is active on arrival', () => {
  it('shows an imported file as active with 停用 and no 啟用 button', async () => {
    await mount()
    await vi.waitFor(() => expect(row().textContent).toContain('已啟用'))
    expect(buttons()).toEqual(['停用'])
  })

  it('停用 posts the run to deactivate, and the row then shows it off with no button', async () => {
    const posts = await mount()
    await vi.waitFor(() => expect(buttons()).toEqual(['停用']))
    await act(async () => { row().querySelector('button')!.click() })
    await vi.waitFor(() => expect(row().textContent).toContain('已停用'))
    expect(posts).toEqual([{ url: expect.stringMatching(/\/v1\/connectors\/gdrive\/deactivate$/), body: { run_id: 'run-1' } }])
    expect(buttons()).toEqual([])
    expect(document.body.textContent).toContain('Sai 不再提煉它，回答也不會用它。')
  })

  it.each([['deleted', '已在檔案庫刪除'], ['held', '文字讀不清楚，沒有啟用'], ['staged', '未啟用，再挑一次就會啟用']])(
    'a %s file says so and offers no button', async (state, label) => {
      await mount(state)
      await vi.waitFor(() => expect(row().textContent).toContain(label))
      expect(buttons()).toEqual([])
    })
})
