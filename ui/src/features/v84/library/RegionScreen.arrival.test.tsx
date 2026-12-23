/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { EssenceResult } from '../../../lib/runtimeApi'
import type { LibrarySource, LibraryTree } from '../../sai-home/knowledge/library/model'
import { useCollectionImport } from '../../sai-home/collection/useCollectionImport'
import { LibraryHost, type LibraryContext } from './LibraryScreens'
import { routeKey, type LibraryRoute } from './model'
import { LIBRARY_IMPORT, type LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const REGION = { id: 'dom_sys', name: '系統' }
const KEY = routeKey(REGION.id)
const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as unknown as Response
const tree: LibraryTree = { regions: [{ region: REGION, count: 1, sourceIds: ['a'], refined: { done: 0, total: 1 } }], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }
const sources: LibrarySource[] = [{ id: 'a', title: 'SPEC.yaml', source_kind: 'FILE', imported_at: '2026-11-05T00:00:00Z', active: true, citation_count: 0, primary_region: REGION, also_in: [], source_folder: '' }]
const essence = (over: Partial<EssenceResult>): EssenceResult => ({
  ok: true, summary: 'Kernel 是契約。', at: '2026-11-05T00:00:00Z', stances: [], dropped: 0, used: ['a'],
  logic: [{ text: '一句。', source_ids: ['a'] }], conflicts: [], ...over,
})
const CASES: [string, EssenceResult][] = [
  ['看矛盾', essence({ conflicts: [{ about: '能不能？', status: 'CONFLICTED', basis: '', sides: [] }] })],
  ['去重新萃取', essence({ stale: true })],
]

function Host({ lib, ...rest }: Omit<Parameters<typeof LibraryHost>[0], 'ctx'> & { lib: Omit<LibraryStore, 'imports'>; ctx: Omit<LibraryContext, 'lib'> }) {
  const imports = useCollectionImport(LIBRARY_IMPORT)
  return <LibraryHost {...rest} ctx={{ ...rest.ctx, lib: { ...lib, imports } }} />
}

let root: Root | null = null
let host: HTMLElement | null = null
async function show(route: Partial<LibraryRoute>, saved: EssenceResult) {
  act(() => root?.unmount())
  host?.remove()
  host = document.body.appendChild(document.createElement('div'))
  root = createRoot(document.createElement('div'))
  const lib: Omit<LibraryStore, 'imports'> = {
    tree, sources, proposals: [], essences: new Map([[REGION.id, saved]]), failed: false,
    refresh: vi.fn(), setProposals: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(), source: () => undefined,
  }
  const ctx = { atlas: new Set<string>(), onAsk: vi.fn(), onOpenAnswer: vi.fn() }
  await act(async () => { root?.render(<Host host={host!} route={{ view: 'lib', shelf: null, source: null, domain: null, ...route }} lib={lib} ctx={ctx} onDrawn={() => undefined} />) })
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('a region page reached from 需要你', () => {
  it.each(CASES)('opens at the essence after %s, and at the top when reached any other way', async (action, saved) => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/v1/essence')) return json({ essence: saved })
      if (url.includes('/v1/claims?')) return json({ claims: [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
      return json({ ok: true })
    }))
    const scrolled = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(() => undefined)
    const home = await show({}, saved)
    const link = [...home.querySelectorAll('[data-testid="v85-lib-need"] [data-go]')].find((x) => x.textContent === action) as HTMLElement
    expect(link.getAttribute('data-go')).toBe(`shelf:${KEY}`)
    act(() => link.click())
    await show({ view: 'shelf', shelf: KEY }, saved)
    expect(scrolled.mock.contexts.map((el) => (el as Element).getAttribute('data-n'))).toEqual(['less'])
    await show({ view: 'shelf', shelf: KEY }, saved)
    expect(scrolled, 'a second visit opens at the top').toHaveBeenCalledTimes(1)
  })
})

describe('which model wrote the essence', () => {
  const row = { provider: 'codex_subscription', from: '', to: 'llama', reason: 'QUOTA_EXHAUSTED' }
  it.each([
    ['another model, and fewer sources', [{ ...row, fewer_sources: true }], 'ChatGPT 訂閱 額度用完，改用 llama。這次讀的檔案庫內容比平常少'],
    ['another model of the same size', [row], 'ChatGPT 訂閱 額度用完，改用 llama'],
    ['a later model of the same service that answered last', [{ provider: 'qwen', from: 'qwen-a', to: 'qwen-b', reason: 'ANSWERED_LAST' }], 'qwen-a 這次沒有先試，因為後面的模型上次有回答，改用 qwen-b'],
    ['a local engine, by its name', [{ ...row, to: 'qwen2.5:7b', to_provider: 'local_openai_compatible' }], 'ChatGPT 訂閱 額度用完，改用 qwen2.5:7b（本機）'],
    ['the first model', [], undefined],
    ['unknown, saved before this was kept', undefined, undefined],
  ])('%s', async (_case, model_switches, line) => {
    const saved = essence({ model_switches })
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => json(String(input).includes('/v1/essence') ? { essence: saved } : { claims: [], count: 0 })))
    const page = await show({ view: 'shelf', shelf: KEY }, saved)
    expect(page.querySelector('[data-testid="v85-essence-prose"]')).not.toBeNull()
    expect(page.querySelector('[data-testid="v85-essence"] [role="note"]')?.textContent).toBe(line)
  })
})
