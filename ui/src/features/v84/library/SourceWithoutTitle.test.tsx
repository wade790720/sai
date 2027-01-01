/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import { HomeScreen } from './HomeScreen'
import type { LibraryContext } from './LibraryScreens'
import { routeKey } from './model'
import { RegionScreen } from './RegionScreen'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

// A saved 跨書整理 outlives its sources: one was deleted, or its file cannot be read now.
const GONE = 'source.ingest.col_w1-0000'
const side = (source_id: string, position: string) => ({ source_id, quote: position, ok: true, reason: null, position })
const check = { source_id: GONE, quote: '要', ok: true, reason: null }
const essence = {
  ok: true, summary: '摘要。', at: '2026-12-01T00:00:00Z', stances: [], dropped: 0, used: [GONE], unread: [{ id: GONE }],
  logic: [{ text: '一句。', source_ids: [GONE] }], evidence: [{ label: 'SUPPORTED', kind: 'stated', basis: 'quote_in_shown_passage', checks: [check] }],
  conflicts: [{ about: '要不要休息', status: 'CONFLICTED', basis: 'quote_in_shown_passage', sides: [side('a', '要'), side(GONE, '不要')] }],
}
const counts = { count: 1, sourceIds: ['a'], refined: { done: 0, total: 0 } }
const lib = {
  tree: { regions: [{ region: { id: 'dom_1', name: '健康' }, ...counts }], unplaced: { ...counts, count: 0, sourceIds: [] } },
  sources: [], essences: new Map([['dom_1', essence]]), imports: { phase: 'idle', failedUploads: [], driveRows: [], busyFiles: null },
  source: (id: string) => (id === 'a' ? { title: '產後飲食筆記' } : undefined), setEssence: vi.fn(),
}
const ctx = { lib, atlas: new Set() } as unknown as LibraryContext

let root: Root
let el: HTMLElement
beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => ({ ok: true, status: 200, json: async () => (String(input).includes('/v1/essence') ? { essence } : { claims: [] }) })))
  el = document.body.appendChild(document.createElement('div'))
  root = createRoot(el)
})
afterEach(async () => {
  act(() => root.unmount())
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
  await setAppLocale('zh-TW')
})
const draw = async (screen: React.ReactNode) => {
  await act(async () => { root.render(screen) })
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
}

it.each([
  ['zh-TW', '標題讀不到的來源（可能已經刪除，或檔案暫時讀不到）'],
  ['en', 'Source whose title cannot be read (it may be deleted, or its file cannot be read now)'],
] as const)('the hint of 有矛盾 on the home page says so when a source has no title (%s)', async (locale, words) => {
  await setAppLocale(locale)
  await draw(<HomeScreen ctx={ctx} domain={null} />)
  const link = el.querySelector('[data-testid="v85-essence-conflict-link"]')!
  await act(async () => { link.dispatchEvent(new FocusEvent('focusin', { bubbles: true })); await new Promise((r) => setTimeout(r, 600)) })
  const hint = document.querySelector('[role="tooltip"]')?.textContent
  expect(hint).toContain('產後飲食筆記')
  expect(hint).toContain(words)
  expect(document.body.textContent).not.toContain('source.ingest')
})

it('the region page names such a source with the same sentence', async () => {
  await draw(<RegionScreen placeKey={routeKey('dom_1')} ctx={ctx} />)
  expect(el.querySelector('[data-testid="v85-essence-conflict"]')?.textContent).toContain('標題讀不到的來源')
  expect(el.querySelector('[data-testid="v85-essence-unread"]')?.textContent).toContain('標題讀不到的來源')
  expect(el.textContent).not.toContain('source.ingest')
})
