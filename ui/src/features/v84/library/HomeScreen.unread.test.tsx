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

afterEach(async () => { await setAppLocale('zh-TW'); vi.unstubAllGlobals() })

async function home(unreadFiles?: string[]) {
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ claims: [] }) })))
  const none = { count: 0, sourceIds: [], refined: { done: 0, total: 0 } }
  const lib = { tree: { regions: [], unplaced: none, unreadFiles }, sources: [], essences: new Map(), imports: { phase: 'idle', failedUploads: [], driveRows: [], busyFiles: null } }
  const el = document.createElement('div')
  const root = createRoot(el)
  await act(async () => { root.render(<HomeScreen ctx={{ lib, atlas: new Set() } as unknown as LibraryContext} domain={null} />) })
  const text = (selector: string) => el.querySelector(selector)?.textContent ?? null
  const found = { notice: text('[role="status"][data-testid="v85-lib-unread"]'), empty: text('[data-testid="v85-lib-empty"]') }
  act(() => root.unmount())
  return found
}

it('names the import record Sai cannot read, in both languages', async () => {
  expect((await home(['col_0123.json'])).notice).toContain('Sai 讀不到匯入紀錄檔 col_0123.json，它的文件暫時不顯示。')
  await setAppLocale('en')
  expect((await home(['col_0123.json'])).notice).toContain('Sai cannot read the import record col_0123.json, so its documents are not shown for now.')
})

it('says nothing when every record is read', async () => {
  expect((await home()).notice).toBeNull()
})

it('does not call the Library empty while a record waits to be read', async () => {
  expect((await home()).empty).toContain('檔案庫還沒有來源。')
  const waiting = (await home(['col_0123.json'])).empty
  expect(waiting).toContain('檔案庫現在沒有可以顯示的來源。')
  expect(waiting).not.toContain('檔案庫還沒有來源。')
  await setAppLocale('en')
  expect((await home(['col_0123.json'])).empty).toContain('The archive has no source it can show right now.')
})
