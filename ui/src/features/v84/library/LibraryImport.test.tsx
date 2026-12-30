/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { CollectionImport } from '../../sai-home/collection/useCollectionImport'
import type { Collection } from '../../sai-home/collection/model'
import { ImportReport, ImportZone } from './LibraryImport'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const groq = { provider: 'groq', model: 'qwen/qwen3.8-27b', egress_host: 'api.groq.com' }
const qwen = { provider: 'qwen', model: 'qwen3-vl-plus', egress_host: 'dashscope-intl.aliyuncs.com' }

let root: Root | null = null
let host: HTMLElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
})

type Item = Collection['items'][number]
const LABEL: Item = { path: 'label.png', folder: '', kind: 'png', status: 'UNSUPPORTED', reason: 'image_not_knowledge' }
const SCAN: Item = { path: 'scan.pdf', folder: '', kind: 'pdf', status: 'UNREADABLE', reason: 'pdf_no_text_layer' }

function draw(routes: Collection['vision_routes'], items: Item[] = [LABEL]) {
  const readImages = vi.fn()
  const view = (phase: CollectionImport['phase'], rows: Item[]) => {
    const collection: Collection = {
      id: 'col_1', name: '', status: 'INVENTORIED', file_count: rows.length, summary: null, vision_routes: routes, items: rows,
    }
    const imp = { phase, done: 1, total: 1, failedUploads: [], activateFailures: [], collection, driveRows: [], error: null, busyFiles: null, inactive: false, retryActivation: vi.fn(),
      start: vi.fn(), startDrive: vi.fn(), confirm: vi.fn(), activate: vi.fn(), readImages, close: vi.fn() } satisfies CollectionImport
    return <ImportZone imp={imp}><ImportReport /></ImportZone>
  }
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(view('ready', items)))
  const redraw = (phase: CollectionImport['phase'], rows: Item[]) => act(() => root!.render(view(phase, rows)))
  return { el: host, readImages, redraw }
}

describe('reading the text of imported images', () => {
  it('sends nothing until a route is ticked, then only the ticked routes', () => {
    const { el, readImages } = draw([groq, qwen])
    expect(el.querySelector('li[data-outcome="image"]')?.textContent)
      .toBe('label.png 圖片還沒讀。在下面勾選服務，讀出圖片裡的文字，就會放進檔案庫。')
    const read = el.querySelector<HTMLButtonElement>('[data-testid="v85-lib-import-read-images"]')!
    const boxes = el.querySelectorAll<HTMLInputElement>('[data-testid="v85-lib-import-images"] input[type="checkbox"]')
    expect([...boxes].map((b) => [b.checked, b.closest('label')?.textContent])).toEqual([
      [false, '同意送到 Groq · qwen/qwen3.8-27b（api.groq.com） · 要送出這台電腦'],
      [false, '同意送到 Qwen · qwen3-vl-plus（dashscope-intl.aliyuncs.com） · 要送出這台電腦'],
    ])
    expect(read.disabled).toBe(true)
    act(() => boxes[1].click())
    act(() => read.click())
    expect(readImages).toHaveBeenCalledWith([qwen])
  })

  it.each([[true, '同意送到 llava（本機）（127.0.0.1） · 要交給本機的模型'], [false, '同意送到 llava（127.0.0.1） · 要送出這台電腦']])('names a custom service by where its host is: local %s', (local, line) => {
    const { el } = draw([{ provider: 'local_openai_compatible', model: 'llava', egress_host: '127.0.0.1', local }])
    expect(el.querySelector('[data-testid="v85-lib-import-images"] label')?.textContent).toBe(line)
  })

  it('says why an image stays out when no route can read it', () => {
    const { el } = draw([])
    expect(el.querySelector('[data-testid="v85-lib-import-images"]')).toBeNull()
    expect(el.querySelector('li[data-outcome="image"]')?.textContent)
      .toBe('label.png 圖片沒有放進檔案庫：目前沒有能讀圖片文字的模型服務。網頁裡的圖片會跟著那一頁一起匯入。')
  })

  it('keeps a failed reading in the panel, with the ticks, so reading again is one click', () => {
    const { el, readImages, redraw } = draw([groq, qwen])
    const box = () => el.querySelectorAll<HTMLInputElement>('[data-testid="v85-lib-import-images"] input[type="checkbox"]')[1]
    const read = () => el.querySelector<HTMLButtonElement>('[data-testid="v85-lib-import-read-images"]')!
    act(() => box().click())
    act(() => read().click())
    redraw('inventory', [LABEL])
    redraw('ready', [{ ...LABEL, status: 'UNREADABLE', reason: 'vision_timeout' }])
    expect(el.querySelector('li[data-outcome="read_failed"]')?.textContent)
      .toBe('label.png 沒有讀完（vision_timeout）。在下面按「讀取圖片文字」再讀一次。')
    expect(box().checked).toBe(true)
    act(() => read().click())
    expect(readImages).toHaveBeenCalledTimes(2)
    expect(readImages).toHaveBeenLastCalledWith([qwen])
  })

  it('offers the same reading for a scanned PDF, counted with the images', () => {
    const { el } = draw([qwen], [LABEL, SCAN])
    expect(el.querySelector('li[data-outcome="scanned"]')?.textContent)
      .toBe('scan.pdf 掃描檔還沒讀。在下面勾選服務，逐頁讀出文字，就會放進檔案庫。')
    expect(el.querySelector('[data-testid="v85-lib-import-images"] p')?.textContent).toMatch(/^這批有 2 個圖片或掃描檔還沒讀。/)
    act(() => root!.unmount())
    root = null
    expect(draw([], [SCAN]).el.querySelector('li[data-outcome="scanned"]')?.textContent)
      .toBe('scan.pdf 掃描檔沒有文字層，目前沒有能讀圖片文字的模型服務，所以沒有放進檔案庫。')
  })

  it('a scan that failed can be read again; a text PDF that timed out, or a scan with no text, too much text or no renderer, says why it stays out', () => {
    const { el } = draw([qwen], [
      { ...SCAN, path: 'slow.pdf', reason: 'vision_timeout' },
      { ...SCAN, path: 'render.pdf', reason: 'pdf_render_timeout' },
      { ...SCAN, path: 'text.pdf', reason: 'pdf_timeout' },
      { ...SCAN, path: 'blank.pdf', reason: 'image_no_text' },
      { ...SCAN, path: 'dense.pdf', reason: 'vision_output_truncated' },
      { ...SCAN, path: 'dense.png', reason: 'vision_output_truncated' },
      { ...SCAN, path: 'norender.pdf', reason: 'pdf_renderer_unavailable' },
    ])
    expect([...el.querySelectorAll('li')].map((li) => li.textContent)).toEqual([
      'slow.pdf 沒有讀完（vision_timeout）。在下面按「讀取圖片文字」再讀一次。',
      'render.pdf 沒有讀完（pdf_render_timeout）。在下面按「讀取圖片文字」再讀一次。',
      'text.pdf 讀不出文字，請確認檔案沒有損壞或加密，或另存成 PDF 或純文字檔再匯入。',
      'blank.pdf 掃描檔的每一頁都讀不到文字，所以沒有放進檔案庫。',
      'dense.pdf 這一頁字太多，超過讀取上限。這份掃描檔沒有放進檔案庫，再讀一次也一樣。',
      'dense.png 這張圖片字太多，超過讀取上限。它沒有放進檔案庫，再讀一次也一樣。',
      'norender.pdf 掃描檔沒有放進檔案庫：這台電腦沒有安裝 PDF 轉頁元件 pypdfium2，所以讀不了。安裝後再匯入一次。',
    ])
    expect(el.querySelector('[data-testid="v85-lib-import-images"] p')?.textContent).toMatch(/^這批有 2 個圖片或掃描檔還沒讀。/)
  })
})

it('says that a new version of a turned-off file was saved and is still turned off', () => {
  const page: Item = { path: 'page.md', folder: '', kind: 'md', status: 'STAGED', run_id: 'col_1-0001', revision_of: 'source.ingest.v1', off: true }
  const { el } = draw([], [{ ...page, path: 'note.md', run_id: 'col_1-0000', revision_of: undefined, off: undefined }, page])
  expect(el.querySelector('[data-testid="v85-lib-import-summary"]')?.textContent).toBe('匯入完成：新增 1 份原件，更新 1 份原件，0 份已在檔案庫，0 份沒有匯入。')
  const row = el.querySelector('li[data-outcome="off_revised"]')
  expect(row?.textContent).toBe('page.md 已存新版本，仍然停用。要再使用，請打開它，按「重新啟用」。 打開')
  expect(row?.className).toBe('')
})

it('says that a new version is out because of another file with its content, not that the file is still turned off', () => {
  const page: Item = { path: 'page.md', folder: '', kind: 'md', status: 'STAGED', run_id: 'col_1-0001', revision_of: 'source.ingest.v1', off: true, same_as_off: true }
  const { el } = draw([], [page])
  const row = el.querySelector('li[data-outcome="off_same"]')
  expect(row?.textContent).toBe('page.md 已存新版本，但沒有使用，因為內容和你停用的另一份檔案相同。要使用，請打開它，按「重新啟用」。 打開')
  expect(row?.querySelector('[data-go]')?.getAttribute('data-go')).toBe('src:source.ingest.col_1-0001')
})

it.each([
  ['zh-TW', 'old.md 已經在檔案庫，但沒有使用。這是較舊版本的內容，Sai 現在用的是最新版本。 打開'],
  ['en', 'old.md Already in the archive, but not in use. This is the content of an older version. Sai uses the newest one. Open'],
] as const)('says that a newer version is in use and opens this copy, for a file with the content of an older one (%s)', async (locale, says) => {
  const { el } = draw([], [{ path: 'old.md', folder: '', kind: 'md', status: 'STAGED', run_id: 'col_1-0000', same_bytes_as: 'source.ingest.v1', off: true, newest: 'source.ingest.v2' }])
  await act(async () => { await setAppLocale(locale) })
  const row = el.querySelector('li[data-outcome="off_older"]')
  expect(row?.textContent).toBe(says)
  expect(row?.querySelector('[data-go]')?.getAttribute('data-go')).toBe('src:source.ingest.col_1-0000')
  await act(async () => { await setAppLocale('zh-TW') })
})
