/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { LibraryContext } from './LibraryScreens'
import { SourceScreen } from './SourceScreen'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(async () => { await setAppLocale('zh-TW'); vi.unstubAllGlobals() })

const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })
const page = {
  id: 'a', title: 'a.md', source_kind: 'FILE', summary: '', original: { uri: null, location: 'LOCAL_FILE', file: true, inline: true, markdown: false },
  concepts: [], candidates: [], citation_count: 0, cited_by: [], figures: [], primary_region: null, also_in: [], source_folder: '',
  active: true, imported_at: '2026-11-05T00:00:00Z', aliases: [], unread_chars: 0, revisions: [],
}

async function refusedDelete(status: number, answer: unknown) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.endsWith('/delete')) return json(answer, status)
    return url.endsWith('/v1/library/sources/a') ? json({ source: page }) : json({}, 404)
  }))
  const lib = {
    tree: { regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, sources: [], essences: new Map(),
    refresh: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(), source: () => undefined,
  }
  const el = document.body.appendChild(document.createElement('div'))
  const root = createRoot(el)
  const settle = (run: () => void) => act(async () => { run(); await new Promise((r) => setTimeout(r, 0)) })
  await settle(() => root.render(<SourceScreen sourceKey="a" ctx={{ lib, atlas: new Set() } as unknown as LibraryContext} />))
  await settle(() => el.querySelector<HTMLElement>('[data-testid="v85-source-more"]')!.click())
  await settle(() => document.querySelector<HTMLElement>('[role="menuitem"][data-action="delete"]')!.click())
  const alert = el.querySelector('[role="alert"]')?.textContent
  act(() => root.unmount())
  el.remove()
  return alert
}

it('names the import record that Sai cannot read when a delete is refused, in both languages', async () => {
  const busy = { ok: false, error: 'collection_busy', file: 'col_0123.json' }
  expect(await refusedDelete(503, busy)).toContain('刪除失敗，請再試一次。Sai 讀不到匯入紀錄檔 col_0123.json，')
  await setAppLocale('en')
  expect(await refusedDelete(503, busy)).toContain('Deleting failed. Try again.Sai cannot read the import record col_0123.json,')
})

it('names no record when the delete failed for another reason', async () => {
  expect(await refusedDelete(500, { ok: false, error: 'nothing_deleted' })).toBe('刪除失敗，請再試一次。')
})
