/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import { LibraryHost, type LibraryContext } from './LibraryScreens'
import type { LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })
const PAGE = {
  id: 'a', title: '筆記甲', source_kind: 'FILE', summary: '', original: { uri: null, location: 'LOCAL_FILE', file: true, markdown: false },
  concepts: [], candidates: [], citation_count: 0, cited_by: [], figures: [], primary_region: null, also_in: [], source_folder: '',
  active: true, imported_at: '2026-11-05T00:00:00Z', aliases: [], unread_chars: 0, revisions: [],
}
const PREVIEW = {
  ok: true, purpose: 'library_refine', provider: 'qwen', model: 'qwen-a', chain: ['qwen-a'], source_id: 'a', title: '筆記甲', content_hash: 'h1',
  windows: 1, chars: 40, calls: 1, scope: 's', sources: [{ id: 'a', content_hash: 'h1' }], mode: 'rebuild',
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
const refineButton = () => host.querySelector('[data-testid="v85-refine-open"]')
const alerts = () => [...host.querySelectorAll('[role="alert"]')]

/** `state.down`: which refine call fails, the preview read or the run itself. */
async function draw(preview: Record<string, unknown> = PREVIEW, standing: unknown = { on: false }) {
  const state = { down: 'preview' as 'preview' | 'run' | null, runs: 0 }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const { pathname } = new URL(String(input), 'http://sai.test')
    if (pathname.endsWith('/sources/a/refine')) {
      const run = init?.method === 'POST'
      if (run) state.runs++
      if (state.down === (run ? 'run' : 'preview')) return json({ ok: false, error: 'boom' }, 500)
      return json(run ? { ok: true, mode: 'rebuild', id: 'ref_1', status: 'DRAFT' } : { ok: true, preview, result: null })
    }
    if (pathname.endsWith('/sources/a/text')) return json({ ok: true, format: 'text', text: '', left_out: 0, cut: false })
    if (pathname.endsWith('/sources/a')) return json({ source: PAGE })
    if (pathname.endsWith('/v1/library/auto-growth/state')) return json({ ok: true, ...(standing as object) })
    return json({}, 404)
  }))
  await act(async () => { root.render(<LibraryHost host={host} route={{ view: 'src', shelf: null, source: 'a', domain: null }} ctx={ctx} onDrawn={() => undefined} />) })
  await settle()
  return state
}

beforeEach(async () => {
  await setAppLocale('zh-TW')
  host = document.body.appendChild(document.createElement('div'))
  root = createRoot(document.createElement('div'))
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
})

it('整理成筆記 whose preview cannot be read says so, and the retry opens the consent', async () => {
  const state = await draw()
  expect(alerts()).toEqual([])
  await click(refineButton())
  expect(alerts()).toHaveLength(1)
  expect(alerts()[0].textContent).toContain('再試一次')
  await click(alerts()[0].querySelector('button, a'))
  expect(alerts()).toHaveLength(1)

  state.down = null
  await click(alerts()[0].querySelector('button, a'))
  expect(alerts()).toEqual([])
  expect(host.querySelector('[data-testid="v85-refine-consent"]')).toBeTruthy()
})

it('with the standing grant on, the retry starts the run once', async () => {
  const state = await draw(PREVIEW, { on: true, paused: false, provider: 'qwen' })
  await click(refineButton())
  expect(alerts()).toHaveLength(1)
  expect(state.runs).toBe(0)
  state.down = null
  await click(alerts()[0].querySelector('button, a'))
  expect(state.runs).toBe(1)
  expect(alerts()).toEqual([])
})

it('a source the gate skips says so when keeping it as is fails, and the retry sends it again', async () => {
  const state = await draw({ ...PREVIEW, mode: 'skipped', rule: { headings: 1, tables: 0, chars: 40 }, outline: [] })
  state.down = null
  await click(refineButton())
  state.down = 'run'
  expect(refineButton()).toBeNull()
  await click(host.querySelector('[data-testid="v85-source-more"]'))
  await click(document.querySelector('[role="menuitem"][data-action="refine"]'))
  expect(alerts()).toHaveLength(1)
  state.down = null
  const before = state.runs
  await click(alerts()[0].querySelector('button, a'))
  expect(state.runs).toBe(before + 1)
  expect(alerts()).toEqual([])
})
