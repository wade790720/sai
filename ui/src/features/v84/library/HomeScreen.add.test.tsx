/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import { HomeScreen } from './HomeScreen'
import type { LibraryContext } from './LibraryScreens'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => vi.unstubAllGlobals())

const NOTE = { id: 'a', title: '筆記', source_kind: 'FILE', imported_at: '2026-12-24T00:00:00Z', active: true, citation_count: 0, primary_region: null, also_in: [], source_folder: '' }

it.each([['with a source', [NOTE]], ['with no source', []]])('offers 匯入檔案 as the filled button and Google Drive beside it, %s', async (_name, sources) => {
  await setAppLocale('zh-TW')
  vi.stubGlobal('fetch', async () => ({ ok: true, status: 200, json: async () => ({ claims: [], configured: true, picker_configured: true, connected: true }) }))
  const lib = { tree: { regions: [], unplaced: { count: sources.length, sourceIds: [], refined: { done: 0, total: 0 } } }, sources, essences: new Map(), source: () => null, imports: { phase: 'idle', failedUploads: [], driveRows: [], busyFiles: null } }
  const el = document.createElement('div')
  const root = createRoot(el)
  await act(async () => { root.render(<HomeScreen ctx={{ lib, atlas: new Set() } as unknown as LibraryContext} domain={null} />) })
  const buttons = [...el.querySelector('.limport-bar')!.querySelectorAll('button')]
  act(() => root.unmount())
  expect(buttons.map((b) => [b.textContent, b.classList.contains('d-btn-primary')])).toEqual([['匯入檔案', true], ['從 Google Drive 挑選', false]])
})
