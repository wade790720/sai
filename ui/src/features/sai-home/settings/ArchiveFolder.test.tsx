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

describe('ArchiveFolder: items from an unfinished move', () => {
  it('lists each item with its state and dismisses one with 知道了', async () => {
    await i18n.changeLanguage('zh-TW')
    const waiting = 'E:\\Sai\\.sai-move-0123abcd-0'
    const moved = 'D:\\Sai\\搬移中斷\\A'
    const stopped = 'D:\\Sai\\.sai-move-89abcdef-1'
    const posts: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'POST') {
        posts.push(JSON.parse(String(init.body)))
        return json(status({ needs_path: false, path: 'D:\\Sai', interrupted: [{ path: moved, state: 'moved' }] }))
      }
      return json(status({ needs_path: false, path: 'D:\\Sai', interrupted: [
        { path: moved, state: 'moved' }, { path: waiting, state: 'waiting' }, { path: stopped, state: 'stopped' }] }))
    }))
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root!.render(<ArchiveFolder />) })
    await vi.waitFor(() => expect(document.querySelectorAll('li')).toHaveLength(3))
    const items = [...document.querySelectorAll('li')]
    expect(items[0].textContent).toContain('已移到「搬移中斷」')
    expect(items[1].textContent).toContain('等待資料夾回來')
    expect(items[1].textContent).toContain(waiting)
    expect(items[2].textContent).toContain('搬移暫停')
    expect(items[2].querySelector('button')).toBeNull() // a stopped batch's row is not dismissed
    await act(async () => { items[1].querySelector('button')!.click() })
    await vi.waitFor(() => expect(posts).toEqual([{ dismiss_interrupted: [waiting] }]))
    await vi.waitFor(() => expect(document.querySelectorAll('li')).toHaveLength(1))
  })
})
