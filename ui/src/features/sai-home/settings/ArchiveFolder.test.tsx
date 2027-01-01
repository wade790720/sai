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
  needs_path: false, last_error: null, modified: [], kept: [], blocked: [], ...over,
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
    await mount(status({ last_error: { code: 'record', file: 'col_1.json', count: 1 }, import_again: ['定價.txt', '合約.pdf'] }))
    await vi.waitFor(() => expect(box()?.textContent).toContain('先刪掉它，再把檔案重新匯入'))
    expect(box()!.textContent).toContain('從原本的資料夾選同一個、沒有改過的檔案')
    expect([...box()!.querySelectorAll('li')].map((node) => node.textContent)).toEqual(['定價.txt', '合約.pdf'])
    await act(async () => { await i18n.changeLanguage('en') })
    expect(box()!.textContent).toContain('delete it, then import the file again')
    expect(box()!.textContent).toContain('choose the same unchanged file from its original folder')
  })

  it('shows nothing when no file needs it, or while export is off', async () => {
    await mount(status({ last_error: { code: 'record', file: 'col_1.json', waits: true, count: 1 } }))
    await vi.waitFor(() => expect(document.body.textContent).toContain('Sai 會自己再試'))
    expect(box()).toBeNull()
    act(() => { root?.unmount() })
    await mount(status({ enabled: false, import_again: ['定價.txt'] }))
    await vi.waitFor(() => expect(document.querySelector('[role="switch"]')?.getAttribute('aria-checked')).toBe('false'))
    expect(box()).toBeNull()
  })
})

describe('ArchiveFolder: the last error of the export', () => {
  const HAN = /\p{Script=Han}/u
  const shown = () => document.querySelector('.sn-set-reason')!.textContent!

  it.each([
    [{ code: 'record', file: 'col_1.json' }, '讀不到匯入紀錄 col_1.json。它的檔案先不更新。', 'Sai cannot read the import record col_1.json. Its files are not updated for now.'],
    [{ code: 'original', file: 'a.pdf', waits: true }, '讀不到 Sai 存的原始檔 a.pdf。它的檔案先不更新。Sai 會自己再試。', 'Sai cannot read its stored original of a.pdf. Its files are not updated for now. Sai will try again.'],
    [{ code: 'record', file: 'col_1.json', again: true }, '已經重新匯入', 'were imported again'],
    [{ code: 'record', file: 'col_1.json', again: true, waits: true }, '再試', 'try again'],
    [{ code: 'path_long', file: 'R/a.txt', count: 3 }, '共 3 個問題，第一個：路徑太長，沒有寫出：R/a.txt', '3 problems. The first: The path is too long'],
    [{ code: 'full', file: 'R/a.txt', detail: 'ENOSPC' }, '磁碟滿了', 'The disk is full'],
    [{ code: 'denied', file: 'R/a.txt', detail: 'EACCES' }, '沒有權限', 'in use'],
    [{ code: 'disk', file: 'R/a.txt', detail: 'EIO' }, 'EIO', 'Writing failed (EIO): R/a.txt.'],
    [{ code: 'not_folder', file: 'D:/a' }, '不是資料夾', 'not a folder: D:/a'],
    [{ code: 'outside' }, '離開匯出資料夾', 'leave the export folder'],
    [{ code: 'stopped' }, '沒有寫入', 'was not written'],
    [{ code: 'ledger', file: 'archive.damaged-1.json' }, 'archive.damaged-1.json', 'saved as archive.damaged-1.json'],
    [{ code: 'ledger_not_kept' }, '沒能留下副本', 'could not save a copy'],
    [{ code: 'old' }, '沒有全部完成', 'did not finish'],
  ])('%j stands in the language of the screen', async (error, zh, en) => {
    await mount(status({ last_error: error }))
    await vi.waitFor(() => expect(shown()).toContain(zh))
    await act(async () => { await i18n.changeLanguage('en') })
    expect(shown()).toContain(en)
    expect(shown()).not.toMatch(HAN)
  })
})

describe('ArchiveFolder: removing a damaged import record', () => {
  const button = (name: string) => [...document.querySelectorAll('button')].filter((b) => b.textContent === name)
  const press = async (b: HTMLButtonElement) => { await act(async () => { b.click() }) }

  it('says what goes and what stays, asks once, and then ends the message', async () => {
    await i18n.changeLanguage('zh-TW')
    let removed = false
    let refuse = true
    const posts: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (!String(input).endsWith('/damaged-records')) return json(status(removed ? {} : { import_again: ['定價.txt'] }))
      if (init?.method === 'POST') {
        posts.push(JSON.parse(String(init.body)))
        if (refuse) return { ok: false, status: 503, json: async () => ({ ok: false, error: 'collection_busy' }) }
        removed = true
      }
      return json({ ok: true, records: removed ? [] : [{ file: 'col_1.json', documents: ['定價.txt', '合約.pdf'] }] })
    }))
    root = createRoot(document.body.appendChild(document.createElement('div')))
    await act(async () => { root!.render(<ArchiveFolder />) })
    const box = () => document.querySelector('[data-testid="archive-damaged-records"]')
    await vi.waitFor(() => expect(box()?.textContent).toContain('定價.txt、合約.pdf'))

    await press(button('移除紀錄')[0])
    const dialog = document.querySelector('[role="dialog"]')!
    for (const part of ['col_1.json', '2 份文件：定價.txt、合約.pdf', '會留下：Sai 存的原始檔', '匯出到檔案庫資料夾的副本', '不能復原']) expect(dialog.textContent).toContain(part)
    await act(async () => { await i18n.changeLanguage('en') })
    for (const part of ['the originals that Sai stores', 'the copies already exported', 'cannot undo']) expect(dialog.textContent).toContain(part)
    await act(async () => { await i18n.changeLanguage('zh-TW') })
    expect(document.activeElement?.textContent).toBe('取消')
    await press(button('取消')[0])
    expect([document.querySelector('[role="dialog"]'), posts]).toEqual([null, []])

    await press(button('移除紀錄')[0])
    await press(button('移除紀錄').at(-1)!)
    await vi.waitFor(() => expect(document.querySelector('[role="alert"]')?.textContent).toContain('沒有移除成功'))
    refuse = false
    await press(button('移除紀錄').at(-1)!)
    await vi.waitFor(() => expect(box()).toBeNull())
    expect(posts.at(-1)).toEqual({ file: 'col_1.json', confirm: true })
    await vi.waitFor(() => expect(document.querySelector('[data-testid="archive-import-again"]')).toBeNull())
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })
})
