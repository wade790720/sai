/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import { LibraryHost, type LibraryContext } from './LibraryScreens'
import type { LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const SUMMARY = 'Kernel 是契約。'
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body }) as unknown as Response
const page = (id: string) => ({
  id, title: `${id}.md`, source_kind: 'FILE', summary: '', original: { uri: null, location: 'LOCAL_FILE', file: true, inline: true, markdown: false },
  concepts: [], candidates: [], citation_count: 0, cited_by: [], figures: [], primary_region: null, also_in: [], source_folder: '',
  active: true, imported_at: '2026-11-05T00:00:00Z', aliases: [], unread_chars: 0, revisions: [],
})

/** `essence` answers the saved-summary read for a source in a language; every other read gets an empty answer. */
function stub(essence: (id: string, language: string) => Promise<Response>) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://sai.test')
    if (url.pathname.endsWith('/v1/essence')) return essence(url.searchParams.get('source_ids') ?? '', url.searchParams.get('language') ?? '')
    const source = url.pathname.match(/\/v1\/library\/sources\/([^/]+)$/)
    if (source) return json({ source: page(source[1]) })
    if (url.pathname.endsWith('/original')) return json({}, 404)
    return json({ ok: true })
  }))
}

const lib = {
  tree: { regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, sources: [], proposals: [], essences: new Map(), failed: false,
  refresh: vi.fn(), setProposals: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(), source: () => undefined, imports: {} as LibraryStore['imports'],
} as unknown as LibraryStore
const ctx: LibraryContext = { lib, atlas: new Set(), onAsk: vi.fn(), onOpenAnswer: vi.fn() }

let root: Root | null = null
const host = document.createElement('div')
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
async function show(source: string) {
  if (!root) { document.body.appendChild(host); root = createRoot(document.createElement('div')) }
  await act(async () => { root?.render(<LibraryHost host={host} route={{ view: 'src', shelf: null, source, domain: null }} ctx={ctx} onDrawn={() => undefined} />) })
  await settle()
}
const summary = () => host.querySelector('[data-n="lsum"]')?.textContent ?? null

afterEach(async () => {
  act(() => root?.unmount())
  root = null
  vi.unstubAllGlobals()
  await setAppLocale('zh-TW')
})

describe('the summary on a source page', () => {
  it.each([
    ['fails', () => Promise.resolve(json({ error: 'boom' }, 500))],
    ['is still loading', () => new Promise<Response>(() => undefined)],
  ])('is not the last source summary when the next source summary %s', async (_, essenceOfB) => {
    stub((id) => (id === 'a' ? Promise.resolve(json({ essence: { summary: SUMMARY } })) : essenceOfB()))
    await show('a')
    expect(summary()).toContain(SUMMARY)
    await show('b')
    expect(host.querySelector('[data-testid="v85-lib-source-page"]')).toBeTruthy()
    expect(host.textContent).not.toContain(SUMMARY)
  })

  it('is not the old language summary when the new language has none to show', async () => {
    stub((_, language) => (language === 'zh-TW' ? Promise.resolve(json({ essence: { summary: SUMMARY } })) : Promise.resolve(json({ error: 'boom' }, 500))))
    await show('a')
    expect(summary()).toContain(SUMMARY)
    await act(async () => { await setAppLocale('en') })
    await settle()
    expect(host.querySelector('[data-testid="v85-lib-source-page"]')).toBeTruthy()
    expect(host.textContent).not.toContain(SUMMARY)
  })
})
