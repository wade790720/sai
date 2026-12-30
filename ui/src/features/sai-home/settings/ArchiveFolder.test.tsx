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

describe('ArchiveFolder: a downloaded zip that lacks a file', () => {
  it('names the missing files and the record until the next download has them all', async () => {
    let missing: object | null = { count: 12, files: ['定價.txt', '目標.pdf'], records: ['col_1.json', 'col_2.json'], originals: 3 }
    const saved: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download) })
    await mount(status({}))
    vi.stubGlobal('fetch', vi.fn(async () => new Response('PK', {
      headers: missing ? { 'X-Sai-Missing': encodeURIComponent(JSON.stringify(missing)) } : {},
    })))
    const button = await vi.waitFor(() => document.querySelector<HTMLButtonElement>('.sn-set-archive__download')!)
    const told = () => document.querySelector('[role="status"]')!
    expect(told().textContent).toBe('')
    await act(async () => { button.click() })
    await vi.waitFor(() => expect(told().textContent).toContain('少了 12 份原始檔'))
    expect(told().textContent).toContain('col_1.json、col_2.json')
    expect(told().textContent).toContain('自己存的原始檔，共 3 份')
    expect(told().textContent).toContain('重新匯入')
    expect([...told().querySelectorAll('li')].map((node) => node.textContent)).toEqual(['定價.txt', '目標.pdf'])
    expect(told().textContent).toContain('還有 10 份')
    missing = null
    await act(async () => { button.click() })
    await vi.waitFor(() => expect(told().textContent).toBe(''))
    expect(saved).toEqual(['Sai-archive-incomplete.zip', 'Sai-archive.zip'])
  })
})

describe('ArchiveFolder: a zip download that goes wrong', () => {
  const download = async (answer: () => Response) => {
    const saved: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download) })
    await mount(status({}))
    vi.stubGlobal('fetch', vi.fn(async () => answer()))
    const button = await vi.waitFor(() => document.querySelector<HTMLButtonElement>('.sn-set-archive__download')!)
    await act(async () => { button.click() })
    return saved
  }

  it('saves a zip whose header does not parse, and says that it is incomplete', async () => {
    const saved = await download(() => new Response('PK', { headers: { 'X-Sai-Missing': '%E7%' } }))
    await vi.waitFor(() => expect(document.querySelector('[role="status"]')!.textContent).toContain('缺少的檔案.txt'))
    expect(document.querySelector('[role="status"]')!.textContent).not.toContain('0 份')
    expect(saved).toEqual(['Sai-archive-incomplete.zip'])
  })

  it('says that the download failed, not that the settings could not be read', async () => {
    const saved = await download(() => new Response('{}', { status: 500 }))
    await vi.waitFor(() => expect(document.querySelector('[role="status"]')!.textContent).toContain('沒有下載成功'))
    expect(document.body.textContent).not.toContain('讀不到檔案庫設定')
    expect(saved).toEqual([])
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

describe('ArchiveFolder: a damaged import record', () => {
  const box = () => document.querySelector('[data-testid="archive-import-again"]')

  it('names the files and says to import them again, in both languages', async () => {
    await mount(status({ last_error: '讀不到匯入紀錄 col_1.json，它的檔案先不更新。', import_again: ['定價.txt', '合約.pdf'] }))
    await vi.waitFor(() => expect(box()?.textContent).toContain('先刪掉它，再把檔案重新匯入'))
    expect(box()!.textContent).toContain('從原本的資料夾選同一個、沒有改過的檔案')
    expect([...box()!.querySelectorAll('li')].map((node) => node.textContent)).toEqual(['定價.txt', '合約.pdf'])
    await act(async () => { await i18n.changeLanguage('en') })
    expect(box()!.textContent).toContain('delete it, then import the file again')
    expect(box()!.textContent).toContain('choose the same unchanged file from its original folder')
  })

  it('shows nothing when no file needs it, or while export is off', async () => {
    await mount(status({ last_error: '讀不到匯入紀錄 col_1.json，它的檔案先不更新。Sai 會自己再試。' }))
    await vi.waitFor(() => expect(document.body.textContent).toContain('Sai 會自己再試'))
    expect(box()).toBeNull()
    act(() => { root?.unmount() })
    await mount(status({ enabled: false, import_again: ['定價.txt'] }))
    await vi.waitFor(() => expect(document.querySelector('[role="switch"]')?.getAttribute('aria-checked')).toBe('false'))
    expect(box()).toBeNull()
  })
})
