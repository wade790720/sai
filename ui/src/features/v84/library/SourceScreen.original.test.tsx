/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import { PartsWorker } from '../../../test/partsWorker'
import { LibraryHost, type LibraryContext } from './LibraryScreens'
import type { LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })
const PAGE = {
  id: 'a', title: '盤點筆記', original_title: '盤點筆記', source_kind: 'ARTICLE', summary: '', original: { uri: null, location: 'LOCAL_FILE', file: true, markdown: false },
  concepts: [], candidates: [], citation_count: 0, cited_by: [], primary_region: null, also_in: [], source_folder: 'reports/倉庫',
  active: true, imported_at: '2026-11-05T00:00:00Z', aliases: [], unread_chars: 0, revisions: [],
}
const lib = {
  tree: { regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, sources: [], proposals: [], essences: new Map(), failed: false,
  refresh: vi.fn(), setProposals: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(), source: () => undefined, imports: {} as LibraryStore['imports'],
} as unknown as LibraryStore
const ctx: LibraryContext = { lib, atlas: new Set(), onAsk: vi.fn(), onOpenAnswer: vi.fn() }

let root: Root
let host: HTMLElement
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)) })
const click = async (el: Element | null | undefined) => {
  expect(el).toBeTruthy()
  await act(async () => { (el as HTMLElement).click() })
  await settle()
}
const shown = () => host.querySelector('[data-testid="v85-original-text"]')
const original = () => host.querySelector('[data-n="lorig"]')
const words = (text: string) => text.replace(/[^\p{L}\p{N}]/gu, '')

async function draw(text: Record<string, unknown> | null, page: Record<string, unknown> = {}) {
  const state = { text, calls: [] as string[], originalFails: false }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const { pathname } = new URL(String(input), 'http://sai.test')
    state.calls.push(pathname)
    if (pathname.endsWith('/sources/a/text')) return state.text ? json({ ok: true, left_out: 0, cut: false, pages_without_text: [], kept_at_import: false, too_big_to_draw: '', ...state.text }) : json({ ok: false, error: 'boom' }, 500)
    if (pathname.endsWith('/sources/a/original')) {
      return state.originalFails ? json({ ok: false }, 404)
        : { ok: true, status: 200, headers: { get: () => "inline; filename*=UTF-8''note.txt" }, blob: async () => new Blob(['x']) }
    }
    if (pathname.endsWith('/sources/a')) return json({ source: { ...PAGE, ...page } })
    return json({}, 404)
  }))
  await act(async () => { root.render(<LibraryHost host={host} route={{ view: 'src', shelf: null, source: 'a', domain: null }} ctx={ctx} onDrawn={() => undefined} />) })
  await settle()
  return state
}

beforeEach(async () => {
  await setAppLocale('zh-TW')
  vi.stubGlobal('Worker', PartsWorker)
  host = document.body.appendChild(document.createElement('div'))
  root = createRoot(document.createElement('div'))
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it.each(['text', 'pdf'])('a %s original shows every character that is stored', async (format) => {
  const stored = `\ufeff第一行  \r\n\r\n\r\n\t縮排 *星號* # 井號 <b>標籤</b> &amp; 1. 一\n${'盤點一次。'.repeat(3000)}\n\n`
  await draw({ format, text: stored })
  expect(shown()?.textContent).toBe(stored)
})

it('a Markdown original shows its words in order, rendered, with raw HTML as text', async () => {
  const stored = '# 標題\n\n**重點**：先確認。\n\n- 清點\n- 覆核\n\n| 項目 | 數量 |\n| --- | --- |\n| 甲箱 | 12 |\n\n<b>標籤</b>\n'
  await draw({ format: 'markdown', text: stored })
  expect(words(shown()?.textContent ?? '')).toBe(words(stored))
  expect([shown()?.querySelector('h4')?.textContent, shown()?.querySelector('strong')?.textContent, shown()?.querySelectorAll('li').length]).toEqual(['標題', '重點', 2])
  expect(shown()?.querySelector('b')).toBeNull()
})

it('an HTML original, which the runtime sends as escaped Markdown, shows its code, numbers and table and no mark of the author as formatting', async () => {
  const text = [
    '# 制度', 'a\\*b\\*c 與 2\\_000 \\&amp\\; \\<b\\>標籤\\<\\/b\\>', '3\\. 第三步', '- \\# 不是標題 \\[字\\]\\(x\\)', '```\ndef f(a_b):\n    return 1\n```', '|  |  |\n| --- | --- |\n| 甲\\|乙 | 1 |',
  ].join('\n\n')
  await draw({ format: 'markdown', text })
  expect(shown()?.querySelector('h4')?.textContent).toBe('制度')
  expect([...shown()!.querySelectorAll('.lmd > p')].map((p) => p.textContent)).toEqual(['a*b*c 與 2_000 &amp; <b>標籤</b>', '3. 第三步'])
  expect(shown()?.querySelector('li')?.textContent).toBe('# 不是標題 [字](x)')
  expect(shown()?.querySelector('.sai-code')?.textContent).toContain('def f(a_b):\n    return 1')
  expect([...shown()!.querySelectorAll('td')].map((c) => c.textContent)).toEqual(['甲|乙', '1'])
  expect(shown()?.querySelector('em, strong, ol, a, b')).toBeNull()
})

it('opening a source puts no address of its pictures where the browser would fetch it, and keeps the link', async () => {
  const pixel = 'http://tracker.test/pixel.png?reader=42'
  await draw({ format: 'markdown', text: `前面\n\n[圖：追蹤圖](${pixel})\n\n![圖](${pixel})\n\n<img src="${pixel}">\n` })
  expect(host.querySelectorAll('img, picture, video, iframe, object, embed, link, [src], [srcset], [poster], [style*="url("]')).toHaveLength(0)
  expect(shown()?.querySelector(`a[href="${pixel}"]`)?.textContent).toBe('圖：追蹤圖')
})

it.each([
  ['length', '這份原文很長，所以只顯示文字，沒有排版。'],
  ['table', '這份原文的表格共有很多格，所以只顯示文字，沒有排版。'],
] as const)('an original too big to draw (%s) shows every character as plain text and says why', async (why, sentence) => {
  const stored = `# 標題\r\n\r\n${'😀'.repeat(6000)}\n${'第一段 *星號*。\n\n'.repeat(20_000)}`
  await draw({ format: 'text', text: stored, too_big_to_draw: why })
  expect(shown()?.textContent).toBe(stored)
  expect(host.querySelector('[data-testid="v85-original-plain"]')?.textContent).toBe(sentence)
  act(() => root.unmount())
  root = createRoot(document.createElement('div'))
  await draw({ format: 'text', text: '短的' })
  expect(host.querySelector('[data-testid="v85-original-plain"]')).toBeNull()
})

it('the page keeps one level-1 heading, and the headings of the original stay below the h3 of 原文', async () => {
  await draw({ format: 'markdown', text: '# 盤點筆記\n\n## 二\n\n### 三\n\n#### 四\n' })
  expect([...host.querySelectorAll('h1')].map((h) => h.textContent)).toEqual(['盤點筆記'])
  expect([...original()!.querySelectorAll('h1, h2, h3, h4, h5, h6')].map((h) => h.tagName)).toEqual(['H3', 'H4', 'H5', 'H6', 'H6'])
})

it('names the PDF pages without text, and says when there may be more than the list', async () => {
  const line = () => host.querySelector('[data-testid="v85-original-no-text-pages"]')?.textContent
  await draw({ format: 'pdf', text: '前面', pages_without_text: [2, 3] })
  expect(line()).toContain('第 2、3 頁沒有讀到文字')
  act(() => root.unmount())
  root = createRoot(document.createElement('div'))
  await draw({ format: 'pdf', text: '前面', pages_without_text: Array.from({ length: 50 }, (_, i) => i + 1) })
  expect(line()).toContain('至少有 50 頁沒有讀到文字')
  act(() => root.unmount())
  root = createRoot(document.createElement('div'))
  await draw({ format: 'pdf', text: '全部' })
  expect(line()).toBeUndefined()
})

it('says when the stored file is gone and only the text from import is left', async () => {
  await draw({ format: 'text', text: '前面', kept_at_import: true })
  expect(host.querySelector('[data-testid="v85-original-kept"]')?.textContent).toContain('這裡是匯入時留下的文字')
  act(() => root.unmount())
  root = createRoot(document.createElement('div'))
  await draw({ format: 'text', text: '全部' })
  expect(host.querySelector('[data-testid="v85-original-kept"]')).toBeNull()
})

it('a source with no text leaves the section out, and a failed read says so and can be tried again', async () => {
  await draw({ format: 'text', text: '\n' })
  expect(original()).toBeNull()
  act(() => root.unmount())
  root = createRoot(document.createElement('div'))
  const state = await draw(null)
  expect(original()?.querySelector('[role="alert"]')?.textContent).toContain('讀不到原文。')
  state.text = { format: 'text', text: '回來了' }
  await click(original()?.querySelector('[role="alert"] button'))
  expect(shown()?.textContent).toBe('回來了')
})

it('says when a PDF was cut, and only then', async () => {
  await draw({ format: 'pdf', text: '前面', cut: true })
  expect(host.querySelector('[data-testid="v85-original-cut"]')?.textContent).toContain('這裡只有前面的部分')
  await act(async () => { root.unmount() })
  root = createRoot(document.createElement('div'))
  await draw({ format: 'pdf', text: '全部' })
  expect(host.querySelector('[data-testid="v85-original-cut"]')).toBeNull()
})

it('keeps the folder, the versions and the dropped lines in 詳細資料, closed', async () => {
  await draw({ format: 'pdf', text: '內容', left_out: 12 }, {
    original_title: '2026 盤點', revisions: [
      { id: 'a0', revision: 1, content_hash: 'h0', imported_at: '2026-10-01T00:00:00Z', current: false },
      { id: 'a', revision: 2, content_hash: 'h1', imported_at: '2026-11-05T00:00:00Z', current: true },
    ],
  })
  const details = host.querySelector<HTMLDetailsElement>('[data-testid="v85-source-details"]')!
  expect([details.open, details.querySelector('summary')?.textContent]).toEqual([false, '詳細資料'])
  expect([...details.querySelectorAll('dt')].map((d) => d.textContent)).toEqual(['類型', '匯入日期', '原名', '來源資料夾', '版本', '匯入時略過'])
  expect(details.querySelector('[data-go="src:a0"]')?.textContent).toContain('第 1 版')
  const outside = host.cloneNode(true) as HTMLElement
  outside.querySelector('[data-testid="v85-source-details"]')?.remove()
  for (const system of ['reports/倉庫', '第 2 版', '匯入', '略過']) expect(outside.textContent).not.toContain(system)
})

it('downloads the stored file from the ⋯ menu, and says when that fails', async () => {
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:x')
  const saved: string[] = []
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download) })
  const state = await draw({ format: 'text', text: '內容' })
  expect([...host.querySelectorAll('.libacts > button')].map((b) => b.textContent)).toEqual(['問這份', '整理成筆記'])
  const download = async () => {
    await click(host.querySelector('[data-testid="v85-source-more"]'))
    const item = document.querySelector('[role="menuitem"][data-action="original"]')
    expect(item?.textContent).toBe('下載原檔')
    await click(item)
  }
  await download()
  expect(saved).toEqual(['note.txt'])
  state.originalFails = true
  await download()
  expect(host.querySelector('.libacts [role="alert"]')?.textContent).toBe('原檔沒有下載成功。請再試一次。')
})

it('text read from an image shows as before and asks for no second copy', async () => {
  const state = await draw({ format: 'image', text: '總額' }, { ocr: { provider: 'local', model: 'm', egress_host: null, description: '', uncertain: '', text: '總額' } })
  expect(host.querySelector('[data-testid="v85-source-ocr"]')?.textContent).toContain('總額')
  expect(state.calls.some((c) => c.endsWith('/text'))).toBe(false)
})

it('a turned-off source offers 重新啟用 as its main button, and no action that would send it', async () => {
  const buttons = () => [...host.querySelectorAll('[data-testid="v85-ask"], [data-testid="v85-refine-open"], .d-btn-primary')].map((b) => b.textContent)
  await draw({ format: 'text', text: '清點' }, { id: 'source.ingest.a', off: true, active: false })
  expect(buttons()).toEqual(['重新啟用'])
  expect(host.querySelector('[data-testid="v85-source-more"]')).toBeTruthy()
})

it('a source in use keeps 問這份 as its main button', async () => {
  await draw({ format: 'text', text: '清點' })
  expect(host.querySelector('.d-btn-primary')?.getAttribute('data-testid')).toBe('v85-ask')
  expect(host.querySelector('[data-testid="v85-refine-open"]')).toBeTruthy()
})

it('the address of a link of an HTML original can be read and opened, and one on the same site can be read', async () => {
  await draw({ format: 'markdown', text: '見說明 (<https://example.com/a_b?x=1&y=2>)和第二章 (ch2\\.html)。\n\n|  |\n| --- |\n| 甲 (<https://example.com/c>) |' })
  expect([...shown()!.querySelectorAll('a')].map((a) => [a.textContent, a.getAttribute('href')])).toEqual([
    ['https://example.com/a_b?x=1&y=2', 'https://example.com/a_b?x=1&y=2'], ['https://example.com/c', 'https://example.com/c'],
  ])
  expect(shown()?.querySelector('p')?.textContent).toBe('見說明 (https://example.com/a_b?x=1&y=2)和第二章 (ch2.html)。')
})

it('says that a web page has text it does not show, only when it has some', async () => {
  const line = () => host.querySelector('[data-testid="v85-original-hidden"]')?.textContent
  await draw({ format: 'markdown', text: '前面', hidden_text: true })
  expect(line()).toBe('這個網頁有平常不會顯示的文字，下面的原文也列出來了。')
  act(() => root.unmount())
  root = createRoot(document.createElement('div'))
  await draw({ format: 'markdown', text: '前面', hidden_text: false })
  expect(line()).toBeUndefined()
})

it('names the pages of a scan without text, once, and not when every page was read', async () => {
  const line = () => host.querySelector('[data-testid="v85-original-no-text-pages"]')?.textContent
  const ocr = (texts: string[]) => ({ provider: 'p', model: 'm', text: texts.join(''), pages: texts.map((text, i) => ({ page: i + 1, text })) })
  await draw(null, { ocr: ocr(['前面', '', '後面', '']) })
  expect(line()).toContain('第 2、4 頁沒有讀到文字')
  act(() => root.unmount())
  root = createRoot(document.createElement('div'))
  await draw(null, { ocr: ocr(['前面', '後面']) })
  expect(line()).toBeUndefined()
})

it('lists four other sources of the region, says how many more there are and opens the region with all of them', async () => {
  const row = (n: number) => ({ id: `s${n}`, title: `來源 ${n}`, primary_region: null, also_in: [], source_folder: '', active: true, refined: null })
  const link = () => host.querySelector('[data-n="lsibs"] [data-go^="shelf:"]')
  const rows = () => host.querySelectorAll('[data-n="lsibs"] .lrows > *').length
  lib.sources = [1, 2, 3, 4, 5, 6].map(row) as unknown as LibraryStore['sources']
  await draw({ format: 'text', text: '前面' })
  expect([rows(), link()?.textContent, link()?.getAttribute('data-go')]).toEqual([4, '還有 2 份，看全部', 'shelf:unplaced'])
  act(() => root.unmount())
  root = createRoot(document.createElement('div'))
  lib.sources = [1, 2, 3, 4].map(row) as unknown as LibraryStore['sources']
  await draw({ format: 'text', text: '前面' })
  expect([rows(), link()]).toEqual([4, null])
  lib.sources = []
})
