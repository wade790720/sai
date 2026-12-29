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
  concepts: [], candidates: [], citation_count: 0, cited_by: [], primary_region: null, also_in: [], source_folder: '',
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

const copy = { id: 'd', title: 'a.pdf', off: false, imported_at: '2026-10-24T00:00:00Z' }

async function takeAway(action: 'off' | 'delete', copies: unknown[], drive: (step: (run: () => void) => Promise<void>) => Promise<void>, now?: unknown[]) {
  const sent: string[] = []
  let shown = copies
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input).split('/v1/library/sources/a')[1]
    if (init?.method === 'POST') sent.push(`${url} ${init.body as string}`)
    if (now && shown !== now && (url === '/delete' || url === '/deactivate') && String(init?.body).includes('same')) {
      shown = now
      return json({ ok: false, error: 'copies_changed' }, 409)
    }
    if (url === '/delete') return json({ ok: true, source_id: 'a', already_deleted: false, title: 'a.md', ids: ['a'] })
    if (url === '/text' || url === '/refine') return json({}, 404)
    return url === '' ? json({ source: { ...page, maybe_copies: shown } }) : json({ ok: true })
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
  await settle(() => document.querySelector<HTMLElement>(`[role="menuitem"][data-action="${action}"]`)!.click())
  await drive(settle)
  const alert = el.querySelector('[role="alert"]')?.textContent
  act(() => root.unmount())
  el.remove()
  return { sent: sent.filter((s) => /^\/(delete|deactivate)/.test(s)), alert }
}

const press = (id: string) => () => document.querySelector<HTMLElement>(`[data-testid="${id}"]`)!.click()
const tick = () => document.querySelector<HTMLElement>('[data-testid="v85-maybe-copies"] input')!.click()

it.each([
  ['delete', 'v85-delete-send', '/delete {"confirm":true}', '/delete {"confirm":true,"same":["d"]}', '勾選的會一起刪除'],
  ['off', 'v85-off-send', '/deactivate {}', '/deactivate {"same":["d"]}', '勾選的會一起停用'],
] as const)('names a Drive PDF that may be the same file and takes it too only when it is ticked (%s)', async (action, send, request, withCopy, says) => {
  const both = await takeAway(action, [copy], async (step) => {
    const ask = document.querySelector('[data-testid="v85-maybe-copies"]')
    expect(ask?.textContent).toContain(says)
    expect(ask?.textContent).toContain('a.pdf（2026年10月24日 匯入）')
    expect(ask?.querySelector('input')?.checked).toBe(false)
    await step(tick)
    await step(press(send))
  })
  expect(both.sent).toEqual([withCopy])
  const one = await takeAway(action, [copy], (step) => step(press(send)))
  expect(one.sent).toEqual([request])
})

it('turns off at once when there is nothing to ask', async () => {
  for (const copies of [[], [{ ...copy, off: true }]]) {
    const { sent } = await takeAway('off', copies, async () => { expect(document.querySelector('[data-testid="v85-maybe-copies"]')).toBeNull() })
    expect(sent).toEqual(['/deactivate {}'])
  }
})

it.each([
  ['delete', 'v85-delete-send'],
  ['off', 'v85-off-send'],
] as const)('shows the list as it is now and says so when a ticked copy is no longer in question (%s)', async (action, send) => {
  for (const now of [[{ ...copy, id: 'e', title: 'b.pdf' }], []]) {
    const { sent } = await takeAway(action, [copy], async (step) => {
      await step(tick)
      await step(press(send))
      expect(document.querySelector('[role="dialog"] [role="alert"], dialog [role="alert"]')?.textContent).toBe('Google Drive 的檔案剛才有變動，所以還沒有執行。下面是現在的情況，請再確認一次。')
      const ask = document.querySelector('[data-testid="v85-maybe-copies"]')
      expect(ask?.textContent ?? '').toContain(now.length ? 'b.pdf' : '')
      expect(ask?.querySelector('input:checked') ?? null).toBeNull()
      await step(press(send))
    }, now)
    expect(sent).toHaveLength(2)
    expect(sent[1]).not.toContain('same')
  }
})

it('counts the copies in English', async () => {
  await setAppLocale('en')
  for (const [copies, says] of [[[copy], 'A PDF from Google Drive has'], [[copy, { ...copy, id: 'e' }], '2 PDFs from Google Drive have']] as const)
    await takeAway('off', [...copies], async () => { expect(document.querySelector('[data-testid="v85-maybe-copies"]')?.textContent).toContain(says) })
})
