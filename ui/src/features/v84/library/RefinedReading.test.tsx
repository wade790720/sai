/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useCollectionImport } from '../../sai-home/collection/useCollectionImport'
import { LibraryHost, type LibraryContext } from './LibraryScreens'
import type { LibraryRoute } from './model'
import { LIBRARY_IMPORT, type LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const REGION = { id: 'dom_sys', name: '系統' }

const HEAVY = {
  v: 2, id: 'ref_1', sources: [{ id: 'a', content_hash: 'h1' }], pipeline: 'refine/2', mode: 'rebuild',
  provider: 'qwen', model: 'qwen-a', status: 'SUCCEEDED',
  key_points: [
    { text: '重點一。', citations: [1], label: 'ok' },
    { text: '這句證據不足。', citations: [1], label: 'INSUFFICIENT', reason: 'no quote' },
  ],
  body: { sections: [
    { heading: '模型重排', heading_from: 'editor', blocks: [
      { kind: 'paragraph', text: '這句是模型寫的，引用原文。 [1]', citations: [1], label: 'ok' },
    ] },
  ] },
  editor_notes: { status: 'empty' },
  references: [{ n: 1, source_id: 'a', segment_id: 'segment.0001', text: '原文 1' }],
  omitted: [{ segment_id: 'segment.0009', text: '省略的一段' }],
}

function stub(refined: Record<string, unknown>, providers: { id: string; label: string }[]) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.endsWith('/v1/providers')) return json({ ok: true, providers })
    if (url.includes('/v1/library/refined/')) return json({ ok: true, refined })
    if (url.includes('/v1/library/sources/')) return json({ source: {
      id: 'a', title: 'SPEC.yaml', source_kind: 'FILE', summary: '', original: { uri: null, location: 'LOCAL_FILE', file: true, markdown: false },
      concepts: [], candidates: [], citation_count: 0, cited_by: [], figures: [],
      primary_region: REGION, also_in: [], source_folder: '', active: true, imported_at: '2026-11-05T00:00:00Z', aliases: [], unread_chars: 0, revisions: [],
    } })
    return json({ ok: true })
  }))
}

function store(): Omit<LibraryStore, 'imports'> {
  return {
    tree: { regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } },
    sources: [], proposals: [], essences: new Map(), failed: false,
    refresh: vi.fn(), setProposals: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(),
    source: () => ({ title: 'SPEC.yaml', primary_region: null }),
  }
}

let root: Root | null = null
let host: HTMLElement | null = null
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  vi.unstubAllGlobals()
})

function Host({ lib, ...rest }: Omit<Parameters<typeof LibraryHost>[0], 'ctx'> & { lib: Omit<LibraryStore, 'imports'>; ctx: Omit<LibraryContext, 'lib'> }) {
  const imports = useCollectionImport(LIBRARY_IMPORT)
  return <LibraryHost {...rest} ctx={{ ...rest.ctx, lib: { ...lib, imports } }} />
}

async function draw(route: Partial<LibraryRoute>, lib: Omit<LibraryStore, 'imports'>) {
  const ctx: Omit<LibraryContext, 'lib'> = { atlas: new Set([REGION.id]), onAsk: vi.fn(), onOpenAnswer: vi.fn() }
  host = document.createElement('div')
  document.body.appendChild(host)
  const shell = document.createElement('div')
  document.body.appendChild(shell)
  root = createRoot(shell)
  await act(async () => { root?.render(<Host host={host!} route={{ view: 'lib', shelf: null, source: null, domain: null, ...route }} lib={lib} ctx={ctx} onDrawn={() => undefined} />) })
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  return host
}

const click = async (el: Element | null | undefined) => {
  expect(el).toBeTruthy()
  await act(async () => { (el as HTMLElement).click(); await new Promise((r) => setTimeout(r, 0)) })
}

describe('refined reading', () => {
  async function page(refined: Record<string, unknown>, providers: { id: string; label: string }[] = []) {
    stub(refined, providers)
    const el = await draw({ view: 'refined', refined: 'ref_1' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    return el
  }

  it('a model draft keeps citations and shows the provider by its own name', async () => {
    const el = await page(
      { ...HEAVY, provider: 'codex_subscription', model: 'codex-default' },
      [{ id: 'codex_subscription', label: 'ChatGPT 訂閱（Codex）' }, { id: 'qwen', label: 'Qwen' }],
    )
    const meta = el.querySelector('[data-testid="v85-refined-meta"]')?.textContent ?? ''
    expect(el.querySelector('[data-testid="v85-refined-title"]')?.textContent).toBe('SPEC.yaml')
    expect(meta).toContain('ChatGPT 訂閱')
    expect(meta).not.toContain('codex_subscription')
    expect(meta).not.toContain('codex-default')
    expect(el.querySelector('[data-testid="v85-refined-points"]')?.textContent).toContain('證據不足')
    expect(el.querySelector('[data-testid="v85-cite-1"]')).toBeTruthy()
    expect(el.querySelector('[data-testid="v85-refined-refs"]')?.textContent).toContain('原文 1')
    await click(el.querySelector('[data-testid="v85-cite-1"]'))
    expect(el.querySelector('#ref-1')?.className).toContain('cur')
  })
})
