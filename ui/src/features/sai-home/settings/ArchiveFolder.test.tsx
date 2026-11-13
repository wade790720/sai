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
  enabled: true, path: 'D:\\Sai', default_path: 'C:\\Users\\me\\Documents\\Sai 檔案庫', path_is_default: false,
  needs_path: false, last_error: '', modified: [], kept: [], blocked: [], ...over,
})

async function mount(body: unknown) {
  await i18n.changeLanguage('zh-TW')
  vi.stubGlobal('fetch', vi.fn(async () => json(body)))
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root!.render(<ArchiveFolder />) })
}

describe('ArchiveFolder: changed files left at an old path', () => {
  it('lists each kept file by its path', async () => {
    await mount(status({ kept: ['舊區域/筆記/a.txt', '未歸屬/b.md'] }))
    await vi.waitFor(() => expect(document.querySelectorAll('[data-testid="archive-kept"] li')).toHaveLength(2))
    const box = document.querySelector('[data-testid="archive-kept"]')!
    expect(box.textContent).toContain('Sai 把檔案留在原處')
    expect([...box.querySelectorAll('code')].map((node) => node.textContent)).toEqual(['舊區域/筆記/a.txt', '未歸屬/b.md'])
  })

  it('shows a real empty state when there are none', async () => {
    await mount(status({}))
    await vi.waitFor(() => expect(document.querySelector('[data-testid="archive-kept"]')?.textContent)
      .toBe('沒有留在舊位置的已修改檔案。'))
    expect(document.querySelectorAll('[data-testid="archive-kept"] li')).toHaveLength(0)
  })

  it('shows nothing about kept files while export is off', async () => {
    await mount(status({ enabled: false }))
    await vi.waitFor(() => expect(document.querySelector('[role="switch"]')?.getAttribute('aria-checked')).toBe('false'))
    expect(document.querySelector('[data-testid="archive-kept"]')).toBeNull()
  })
})

describe('ArchiveFolder: a damaged record asks for the folder again', () => {
  it('shows no default path, keeps export off and saving disabled until a folder is typed', async () => {
    await i18n.changeLanguage('zh-TW')
    const posts: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'POST') {
        posts.push(JSON.parse(String(init.body)))
        return json(status({ enabled: false, path: 'D:\\Sai' }))
      }
      return json(status({ enabled: false, path: '', needs_path: true }))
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
