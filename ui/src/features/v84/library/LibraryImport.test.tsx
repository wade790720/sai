/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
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

function draw(routes: Collection['vision_routes'], items: Item[] = [LABEL]) {
  const readImages = vi.fn()
  const view = (phase: CollectionImport['phase'], rows: Item[]) => {
    const collection: Collection = {
      id: 'col_1', name: '', status: 'INVENTORIED', file_count: rows.length, summary: null, vision_routes: routes, items: rows,
    }
    const imp = { phase, done: 1, total: 1, failedUploads: [], activateFailures: [], collection, error: null,
      start: vi.fn(), confirm: vi.fn(), activate: vi.fn(), readImages, close: vi.fn() } satisfies CollectionImport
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
      [false, '同意送到 groq · qwen/qwen3.8-27b（api.groq.com）'],
      [false, '同意送到 qwen · qwen3-vl-plus（dashscope-intl.aliyuncs.com）'],
    ])
    expect(read.disabled).toBe(true)
    act(() => boxes[1].click())
    act(() => read.click())
    expect(readImages).toHaveBeenCalledWith([qwen])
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
      .toBe('label.png 圖片沒有讀完（vision_timeout）。在下面按「讀取圖片文字」再讀一次。')
    expect(box().checked).toBe(true)
    act(() => read().click())
    expect(readImages).toHaveBeenCalledTimes(2)
    expect(readImages).toHaveBeenLastCalledWith([qwen])
  })
})
