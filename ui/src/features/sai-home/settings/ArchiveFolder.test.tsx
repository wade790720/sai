/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import { ArchiveFolder } from './ArchiveFolder'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const status = (over: Record<string, unknown>) => ({
  enabled: false, path: '', default_path: 'C:\\Users\\me\\Documents\\Sai 檔案庫', path_is_default: false,
  needs_path: true, interrupted: [], last_error: '', modified: [], blocked: [], ...over,
})

describe('ArchiveFolder: a damaged record asks for the folder again', () => {
  it('shows no default path, keeps export off and saving disabled until a folder is typed', async () => {
    await i18n.changeLanguage('zh-TW')
    const posts: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'POST') {
        posts.push(JSON.parse(String(init.body)))
        return json(status({ needs_path: false, path: 'D:\\Sai', path_is_default: false }))
      }
      return json(status({}))
    }))
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root!.render(<ArchiveFolder />) })
    await vi.waitFor(() => expect(document.querySelector('[role="alert"]')?.textContent).toContain('請重新選擇匯出資料夾'))
    const input = document.querySelector<HTMLInputElement>('input')!
    const save = document.querySelector<HTMLButtonElement>('button[type="submit"]')!
    const toggle = document.querySelector<HTMLButtonElement>('[role="switch"]')!
    expect(input.value).toBe('')
    expect(save.disabled).toBe(true)
    expect(toggle.disabled).toBe(true)
    const type = async (text: string) => {
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, text)
        input.dispatchEvent(new Event('input', { bubbles: true }))
      })
    }
    await type('   ')
    expect(save.disabled).toBe(true)
    await type('D:\\Sai')
    expect(save.disabled).toBe(false)
    await act(async () => { save.click() })
    await vi.waitFor(() => expect(posts).toEqual([{ path: 'D:\\Sai' }]))
    await vi.waitFor(() => expect(document.querySelector('[role="alert"]')).toBeNull())
    expect(toggle.disabled).toBe(false)
  })
})
