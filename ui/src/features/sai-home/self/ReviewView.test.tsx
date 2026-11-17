/**
 * @vitest-environment happy-dom
 *
 * The review list drives the four Personal Context actions through its source, shows a real empty state,
 * keeps an item when an action fails, and never prints the confidence number.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import type { SelfDocItem } from '../../../lib/runtimeApi'
import { HighlightProvider } from '../highlight/HighlightStore'
import { ToastProvider } from '../../../components/Toast'
import { ReviewView } from './ReviewView'
import type { ReviewGroup, ReviewSource } from './review'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const item = (id: string, over: Partial<SelfDocItem> = {}): SelfDocItem => ({
  id, workspace_id: 'w', category: 'PREFERENCE', title: `標題 ${id}`, content: `內容 ${id}`, origin: 'INFERRED',
  created_at: '2026-11-08T03:00:00+00:00', updated_at: '2026-11-08T03:00:00+00:00', status: 'active', provenance: 'imported',
  supersedes: null, source_run_ids: [], metadata: {}, lifecycle: 'CANDIDATE', legacy_auto_admitted: false,
  needs_reconfirmation: false,
  source: { provenance: 'imported', origin: 'INFERRED', thread_title: null, run_count: 0, quote: null, daily_review: false, turn: null },
  ...over,
} as SelfDocItem)

const instagram = item('ctx_ig', {
  metadata: { source: 'collection_intake', signals: ['instagram_export'], collection_path: 'instagram/instagram-2024-05.md' },
})

function fakeSource(initial: SelfDocItem[]) {
  let items = [...initial]
  const take = (id: string) => { items = items.filter((i) => i.id !== id); return Promise.resolve() }
  const src = {
    load: vi.fn(async (): Promise<ReviewGroup[]> => (items.length ? [{ category: 'PREFERENCE', items }] : [])),
    confirm: vi.fn((id: string) => take(id)),
    reject: vi.fn((id: string) => take(id)),
    correct: vi.fn((id: string) => take(id)),
    putAway: vi.fn((id: string) => take(id)),
  } satisfies ReviewSource
  return src
}

let root: Root | null = null
let host: HTMLElement | null = null

async function draw(source: ReviewSource) {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(<MemoryRouter><ToastProvider><HighlightProvider openThread={async () => true}><ReviewView source={source} /></HighlightProvider></ToastProvider></MemoryRouter>)
    await new Promise((r) => setTimeout(r, 0))
  })
}
beforeEach(() => { vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ ok: true }) }))) })
afterEach(async () => {
  vi.unstubAllGlobals()
  await act(async () => { root?.unmount() })
  host?.remove()
  root = null; host = null
})

const button = (text: string) => [...document.querySelectorAll('button')].find((b) => b.textContent === text || b.textContent?.startsWith(`${text} `))
const click = async (text: string) => {
  const b = button(text)
  expect(b, text).toBeTruthy()
  await act(async () => { b!.click(); await new Promise((r) => setTimeout(r, 0)) })
}
const titles = () => [...document.querySelectorAll('.sn-rv-body b')].map((b) => b.textContent)

describe('ReviewView', () => {
  it('confirms one item and the list updates', async () => {
    const src = fakeSource([item('a'), item('b')])
    await draw(src)
    await click('確認')
    expect(src.confirm).toHaveBeenCalledWith('a')
    expect(titles()).toEqual(['標題 b'])
  })

  it('crosses out one item', async () => {
    const src = fakeSource([item('a'), item('b')])
    await draw(src)
    await click('劃掉')
    expect(src.reject).toHaveBeenCalledWith('a')
    expect(titles()).toEqual(['標題 b'])
  })

  it('puts one item away', async () => {
    const src = fakeSource([item('a'), item('b')])
    await draw(src)
    await click('收起來')
    expect(src.putAway).toHaveBeenCalledWith('a')
    expect(titles()).toEqual(['標題 b'])
  })

  it('corrects one item with the new sentence', async () => {
    const src = fakeSource([item('a'), item('b')])
    await draw(src)
    await click('更正')
    const area = document.querySelector('textarea')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area, '我其實喜歡茶')
      area.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await click('存下更正')
    expect(src.correct).toHaveBeenCalledWith('a', '我其實喜歡茶')
    expect(titles()).toEqual(['標題 b'])
  })

  it('shows a real empty state', async () => {
    await draw(fakeSource([]))
    expect(document.body.textContent).toContain('沒有待審的推測')
    expect(document.querySelector('[data-mock]')).toBeNull()
  })

  it('keeps the item and shows an error when an action fails', async () => {
    const src = fakeSource([item('a')])
    src.confirm.mockRejectedValueOnce(new Error('boom'))
    await draw(src)
    await click('確認')
    expect(titles()).toEqual(['標題 a'])
    // The notice provider keeps an empty alert region in the page; only one alert has text.
    expect([...document.querySelectorAll('[role="alert"]')].filter((a) => a.textContent)).toHaveLength(1)
    expect(document.body.textContent?.split('這次沒有記下你的決定').length).toBe(2)
  })

  it('acts on keys only while focus is inside the list', async () => {
    const src = fakeSource([item('a'), item('b')])
    await draw(src)
    const outside = document.createElement('button')
    document.body.append(outside)
    outside.focus()
    await act(async () => { outside.dispatchEvent(new KeyboardEvent('keydown', { key: 'n', bubbles: true })) })
    expect(src.reject).not.toHaveBeenCalled()
    const row = document.querySelector<HTMLElement>('[data-review-id="a"]')!
    await act(async () => { row.dispatchEvent(new KeyboardEvent('keydown', { key: 'n', bubbles: true })); await new Promise((r) => setTimeout(r, 0)) })
    expect(src.reject).toHaveBeenCalledWith('a')
    outside.remove()
  })

  it('shows the Instagram source and the date, and never the confidence number', async () => {
    await draw(fakeSource([instagram]))
    expect(document.body.textContent).toContain('來自 2024-05 的 Instagram 貼文')
    expect(document.body.textContent).toContain('建立於')
    expect(document.body.textContent).not.toContain('0.87')
    expect(document.body.textContent).not.toContain('87%')
  })
})
