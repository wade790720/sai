/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { runtimeLibrarySources } from '../../../lib/runtimeApi'
import type { LibrarySource, LibraryTree } from '../../sai-home/knowledge/library/model'
import { useCollectionImport } from '../../sai-home/collection/useCollectionImport'
import { LibraryHost, type LibraryContext } from './LibraryScreens'
import { mapSkeleton, routeKey } from './model'
import { LIBRARY_IMPORT, type LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const REGION = { id: 'dom_sys', name: '系統' }
const ids = ['a', 'b']
const tree: LibraryTree = { regions: [{ region: REGION, count: 2, sourceIds: ids, refined: { done: 0, total: 2 } }], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }
const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as unknown as Response
const row = (id: string, refined: LibrarySource['refined'] = null) => ({ id, title: `${id}.md`, source_kind: 'FILE', imported_at: null, active: true, citation_count: 0, primary_region: REGION, also_in: [], source_folder: '', refined })
const stored = (id: string, as_is: boolean, stale = false) => row(id, { id: `ref_${id}`, stale, as_is })

let calls: { method: string; url: string; body: unknown }[]
let served: LibrarySource[]
let hold: Promise<void> | null
let root: Root | null = null
let host: HTMLElement | null = null

function Host({ lib, ctx }: { lib: Omit<LibraryStore, 'imports'>; ctx: Omit<LibraryContext, 'lib'> }) {
  const imports = useCollectionImport(LIBRARY_IMPORT)
  return <LibraryHost host={host!} route={{ view: 'shelf', shelf: routeKey(REGION.id), source: null, domain: null }} ctx={{ ...ctx, lib: { ...lib, imports } }} onDrawn={() => undefined} />
}

/** The region page, with its sources read the way the Library reads them. */
async function regionPage(rows: LibrarySource[]) {
  served = rows
  const { sources } = await runtimeLibrarySources()
  host = document.body.appendChild(document.createElement('div'))
  root = createRoot(document.createElement('div'))
  const lib: Omit<LibraryStore, 'imports'> = {
    tree, sources, proposals: [], essences: new Map(), failed: false,
    refresh: vi.fn(), setProposals: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(), source: () => undefined,
  }
  await act(async () => { root?.render(<Host lib={lib} ctx={{ atlas: new Set<string>(), onAsk: vi.fn(), onOpenAnswer: vi.fn() }} />) })
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  return { el: host, sources }
}

const click = async (el: Element | null) => {
  expect(el).toBeTruthy()
  await act(async () => { (el as HTMLElement).click(); await new Promise((r) => setTimeout(r, 0)) })
}
const rowMenu = (el: HTMLElement, id: string) => el.querySelector<HTMLButtonElement>(`[data-source-id="${id}"] + .lacts [data-testid="v85-row-actions"]`)!
const item = (action: string) => document.querySelector<HTMLButtonElement>(`[role="menuitem"][data-action="${action}"]`)
const bulk = (el: HTMLElement) => el.querySelector('[data-testid="v85-region-keep-as-is"]')

beforeEach(() => {
  calls = []; hold = null
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const body = init?.body ? JSON.parse(String(init.body)) : null
    calls.push({ method: init?.method ?? 'GET', url, body })
    if (url.endsWith('/v1/library/sources')) return json({ sources: served })
    if (url.endsWith('/v1/library/refined/as-is')) {
      await hold
      const sent = body.source_ids as string[]
      return json({ ok: true, marked: sent.length, sources: Object.fromEntries(sent.map((id) => [id, { ok: true, id: `ref_${id}`, error: null }])) })
    }
    if (url.includes('/v1/essence')) return json({ essence: null })
    if (url.includes('/v1/claims?')) return json({ claims: [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    return json({ ok: true, refined: null })
  }))
})
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  vi.unstubAllGlobals()
})

describe('只留原文 on a region page', () => {
  it('a row offers it, and the whole region is marked in one call without any model', async () => {
    const heard = vi.fn()
    window.addEventListener('sai:library', heard)
    const { el } = await regionPage([row('a'), stored('b', true, true)])
    expect(bulk(el)?.textContent).toBe('這個區域全部只留原文（2 份）')
    await click(rowMenu(el, 'a'))
    expect(item('keep-as-is')?.textContent).toBe('只留原文')
    await click(item('keep-as-is'))
    await click(bulk(el))
    window.removeEventListener('sai:library', heard)
    expect(calls.filter((c) => c.method === 'POST')).toEqual([['a'], ['a', 'b']].map((source_ids) => (
      { method: 'POST', url: expect.stringContaining('/v1/library/refined/as-is'), body: { source_ids } })))
    expect(heard).toHaveBeenCalledTimes(2)
    expect(el.textContent).toContain('已標記 2 份只留原文。')
  })

  it('while it runs, the 「⋯」 keeps the focus and only the item is disabled', async () => {
    let release = () => {}
    hold = new Promise((done) => { release = done })
    const { el } = await regionPage([row('a'), row('b')])
    const trigger = rowMenu(el, 'a')
    await click(trigger)
    await click(item('keep-as-is'))
    expect(trigger.disabled).toBe(false)
    expect(document.activeElement).toBe(trigger)
    await click(trigger)
    expect(item('keep-as-is')?.getAttribute('aria-disabled')).toBe('true')
    expect(document.activeElement).toBe(item('keep-as-is'))
    await act(async () => { release(); await new Promise((r) => setTimeout(r, 0)) })
  })

  it('a marked source has no word on its row and no node on the star map, and its menu undoes the mark', async () => {
    const { el, sources } = await regionPage([stored('a', true), stored('b', false)])
    expect(bulk(el)).toBeNull()
    expect([...el.querySelectorAll('[data-testid="v85-source-row"] small')].map((x) => x.textContent)).toEqual(['有筆記'])
    expect(mapSkeleton([], tree, sources, '未歸屬').flatMap((d) => d.concepts)).toEqual([{ kind: 'refined', id: 'ref_b', label: 'b.md', stale: false }])
    expect(rowMenu(el, 'b'), 'a source with a note has nothing to keep').toBeNull()
    await click(rowMenu(el, 'a'))
    expect(item('keep-as-is-undo')?.textContent).toBe('取消「只留原文」')
    await click(item('keep-as-is-undo'))
    expect(calls.filter((c) => c.method === 'DELETE').map((c) => c.url)).toEqual([expect.stringContaining('/v1/library/refined/ref_a')])
  })
})
