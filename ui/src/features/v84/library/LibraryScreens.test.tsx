/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { EssenceResult } from '../../../lib/runtimeApi'
import type { LibraryCitedBy, LibraryJob, LibraryProposal, LibrarySource, LibraryTree, RegionRef } from '../../sai-home/knowledge/library/model'
import { useCollectionImport } from '../../sai-home/collection/useCollectionImport'
import { LibraryHost, type LibraryContext } from './LibraryScreens'
import { UNPLACED_KEY, routeKey, type LibraryRoute } from './model'
import { LIBRARY_IMPORT, type LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Call = { method: string; url: string; body: Record<string, unknown> | null }
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })

const REGION: RegionRef = { id: 'dom_sys', name: '系統' }
const OTHER: RegionRef = { id: 'dom_run', name: '跑步' }
const KEY = routeKey(REGION.id)
const tree: LibraryTree = {
  regions: [
    { region: REGION, count: 2, sourceIds: ['a', 'source.ingest.run1'], refined: { done: 0, total: 2 } },
    { region: OTHER, count: 0, sourceIds: [], refined: { done: 0, total: 0 } },
  ],
  unplaced: { count: 1, sourceIds: ['u1'], refined: { done: 0, total: 1 } },
}
const sources: LibrarySource[] = [
  { id: 'a', title: 'SPEC.yaml', source_kind: 'FILE', imported_at: '2026-11-05T00:00:00Z', active: true, citation_count: 12, primary_region: REGION, also_in: [], source_folder: 'specs' },
  { id: 'source.ingest.run1', title: '新筆記.md', source_kind: 'FILE', imported_at: '2026-11-06T00:00:00Z', active: false, citation_count: 0, primary_region: REGION, also_in: [], source_folder: '' },
  { id: 'u1', title: '收據.pdf', source_kind: 'FILE', imported_at: '2026-11-04T00:00:00Z', active: true, citation_count: 0, primary_region: null, also_in: [], source_folder: '下載/2026' },
]
const saved: EssenceResult = {
  ok: true, summary: 'Kernel 是契約。', at: '2026-11-05T00:00:00Z', stances: [], dropped: 0, used: ['a'],
  logic: [{ text: '有引文的一句。', source_ids: ['a'] }, { text: '推論的一句。', source_ids: ['a'] }, { text: '證據不足的一句。', source_ids: ['a'] }],
  evidence: [
    { label: 'SUPPORTED', kind: 'stated', basis: 'quote_in_shown_passage', checks: [{ source_id: 'a', quote: 'decided by the server', ok: true, reason: null, segment_id: 'segment.4' }] },
    { label: 'INFERRED', kind: 'inferred', basis: 'quote_in_shown_passage', checks: [{ source_id: 'a', quote: 'made up', ok: false, reason: 'the quote is not in one segment of the source' }] },
    { label: 'INSUFFICIENT', kind: 'stated', basis: 'quote_in_shown_passage', checks: [{ source_id: 'a', quote: null, ok: false, reason: 'no supporting quote given' }] },
  ],
  conflicts: [{ about: '能不能用真實資料？', status: 'CONFLICTED', basis: 'quote_in_shown_passage', sides: [
    { source_id: 'a', quote: 'scratch directory', ok: true, reason: null, position: '不行' },
    { source_id: 'source.ingest.run1', quote: '可以直接用', ok: true, reason: null, position: '可以' },
  ] }],
}

const HEAVY = {
  v: 2, id: 'ref_1', sources: [{ id: 'a', content_hash: 'h1' }], pipeline: 'refine/2', mode: 'rebuild',
  provider: 'qwen', model: 'qwen-a', status: 'SUCCEEDED',
  key_points: [
    { text: '重點一。', citations: [1], label: 'ok' },
    { text: '重點二。', citations: [2], label: 'ok' },
    { text: '重點三。', citations: [3], label: 'INSUFFICIENT', reason: 'figures not in the source text: 9' },
  ],
  body: { sections: [
    { heading: '現況', heading_from: 'editor', blocks: [
      { kind: 'paragraph', text: '重排後的一句 rows[0]，註 [1]。 [1]', citations: [1], label: 'ok' },
      { kind: 'list', ordered: false, items: [{ text: '清單一項', citations: [2], label: 'ok' }, { text: '清單二項', citations: [2], label: 'ok' }] },
    ] },
    { heading: '數字', heading_from: 'source', blocks: [
      { kind: 'table', header_rows: 1, rows: [
        { cells: ['年度', '合計'], citations: [3], label: 'ok' },
        { cells: ['2023', '450'], citations: [3], label: 'ok' },
      ] },
    ] },
  ] },
  editor_notes: { status: 'empty' },
  references: [1, 2, 3].map((n) => ({ n, source_id: 'a', segment_id: `segment.000${n}`, text: `原文 ${n}` })),
  omitted: [{ segment_id: 'segment.0009', text: '省略的一段' }],
}

function stub(calls: Call[], opts: { naming?: number; excluded?: string[]; essence?: EssenceResult | null; essenceFor?: Record<string, EssenceResult | null>; claims?: unknown[]; proposals?: LibraryProposal[]; moveFails?: boolean; markdown?: boolean; location?: string; unread?: number; page?: Record<string, unknown>; job?: LibraryJob; jobs?: LibraryJob[]; refined?: Record<string, unknown>; refinePreview?: Record<string, unknown>; refineResult?: Record<string, unknown>; refineAnswer?: Record<string, unknown>; refineSkips?: boolean; citedBy?: { count: number; rows: LibraryCitedBy[] } } = {}) {
  let kept: Record<string, unknown> | null = null
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null })
    if (url.includes('/v1/essence') && method === 'GET') {
      const id = new URL(url, 'http://sai.test').searchParams.get('region_id') ?? ''
      return json({ essence: opts.essenceFor && id in opts.essenceFor ? opts.essenceFor[id] : opts.essence ?? null })
    }
    if (url.includes('/v1/essence') && method === 'POST') return json({ ...saved, at: '2026-11-07T00:00:00Z' })
    if (url.includes('/v1/library/reorganize/preview')) {
      const back = calls.some((c) => c.url.endsWith('/v1/library/reorganize/ask-again'))
      const excluded = (opts.excluded ?? []).filter((id) => !back || id !== 'u1')
      return json({ ok: true, purpose: 'library_reorganize', provider: 'qwen', model: 'qwen-a', chain: ['qwen-a'], source_ids: back ? ['a', 'u1'] : ['a'], count: back ? 2 : 1, head_chars: 300, scope: 's', batch_size: 8, batches: 1, retries_per_batch: 2, naming_calls: opts.naming ?? 0, max_calls: 3 + (opts.naming ?? 0), excluded_ids: excluded })
    }
    if (url.endsWith('/v1/library/retrieval')) return json({ ok: false, error: 'not_available' }, 404)
    if (url.endsWith('/v1/library/jobs') && method === 'GET') return json({ jobs: opts.jobs ?? [] })
    if (url.endsWith('/v1/library/grants')) return json({ grant: { id: 'grant_1' } }, 201)
    if (url.endsWith('/v1/library/jobs') && method === 'POST') return json({ job: opts.job ?? { id: 'job_1', v: 2, state: 'RUNNING', reason: null, grant_id: 'grant_1', batches: [{ source_ids: ['a'], status: 'pending', reason: null, calls: 0 }], result: null } })
    if (url.includes('/v1/library/proposals/') && url.endsWith('/accept')) return json({ ok: true })
    if (url.includes('/v1/library/proposals')) return json({ proposals: opts.proposals ?? [] })
    if (url.includes('/v1/library/sources?')) return json({ sources: [sources[0]], search: { q: 'Workspace', terms: ['Workspace', '工作區'], fallback: 'query_rewrite', rewritten: true } })
    if (url.endsWith('/original')) {
      return {
        ok: true, status: 200,
        headers: { get: (name: string) => (name.toLowerCase() === 'content-disposition' ? "inline; filename*=UTF-8''note.md" : null) },
        blob: async () => new Blob(['# 標題\n\n**粗**']),
        json: async () => ({}),
      }
    }
    if (url.endsWith('/region') && method === 'POST') return json(opts.moveFails ? { ok: false, error: 'region_not_found' } : { ok: true }, opts.moveFails ? 404 : 200)
    if (url.endsWith('/v1/library/refined/as-is') && method === 'POST') {
      const ids = ((init?.body ? JSON.parse(String(init.body)) : {}).source_ids ?? []) as string[]
      return json({ ok: true, marked: ids.length, sources: Object.fromEntries(ids.map((id) => [id, { ok: true, id: `ref_${id}`, error: null }])) })
    }
    if (url.includes('/v1/library/refined/') && method === 'DELETE') { kept = null; return json({ ok: true, refined: null }) }
    if (url.includes('/v1/library/refined/')) {
      return json({
        ok: true,
        refined: opts.refined ?? HEAVY,
      })
    }
    if (url.includes('/sources/') && url.includes('/refine') && method === 'GET') {
      return json({
        ok: true,
        preview: {
          ok: true, purpose: 'library_refine', provider: 'qwen', model: 'qwen-a', chain: ['qwen-a'],
          source_id: 'a', title: 'SPEC.yaml', content_hash: 'h1', windows: 1, chars: 40, calls: 1,
          scope: 'scope-a', sources: [{ id: 'a', content_hash: 'h1' }], mode: 'rebuild',
          ...opts.refinePreview,
        },
        result: kept ?? opts.refineResult ?? null,
      })
    }
    if (url.includes('/sources/') && url.includes('/refine') && method === 'POST') {
      const consent = (init?.body ? JSON.parse(String(init.body)) : {}).consent ?? {}
      if (opts.refineSkips && !consent.override) return json({ ok: true, mode: 'skipped', outline: [] })
      if (opts.refinePreview?.mode === 'skipped' && !consent.override) {
        kept = { ...HEAVY, id: 'ref_a', mode: 'as_is', stale: false }
        return json({ ok: true, mode: 'skipped', refined_id: 'ref_a', rule: opts.refinePreview.rule, outline: opts.refinePreview.outline })
      }
      return json({ ...HEAVY, ok: true, omitted: [], ...opts.refineAnswer })
    }
    if (url.endsWith('/delete')) {
      return json(method === 'POST'
        ? { ok: true, source_id: 'a', already_deleted: false, title: 'SPEC.yaml', ids: ['a0', 'a'], refined: 1, claims: 3, concepts: 1, deleted: ['a0', 'a'] }
        : { ok: true, source_id: 'a', already_deleted: false, title: 'SPEC.yaml', ids: ['a0', 'a'], refined: 1, claims: 3, concepts: 1 })
    }
    if (url.includes('/v1/library/sources/')) return json({ source: {
      id: 'a', title: 'SPEC.yaml', source_kind: 'FILE', summary: '開頭', original: { uri: null, location: opts.location ?? 'LOCAL_FILE', file: true, inline: true, markdown: Boolean(opts.markdown) },
      concepts: [{ id: 'c1', title: '系統邊界', kind: 'concept', status: 'CONFIRMED' }], candidates: [], citation_count: opts.citedBy?.count ?? 12, cited_by: opts.citedBy?.rows ?? [], figures: [],
      primary_region: REGION, also_in: [OTHER], source_folder: 'specs', active: true, imported_at: '2026-11-05T00:00:00Z', aliases: ['規格書'], unread_chars: opts.unread ?? 0,
      revisions: [{ id: 'a0', revision: 1, content_hash: 'h0', imported_at: '2026-10-01T00:00:00Z', current: false }, { id: 'a', revision: 2, content_hash: 'h1', imported_at: '2026-11-05T00:00:00Z', current: true }],
      ...opts.page,
    } })
    if (url.includes('/v1/claims?')) {
      const claims = opts.claims ?? []
      return json({ claims, count: claims.length, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    }
    return json({ ok: true })
  }))
}

function store(over: Partial<LibraryStore> = {}): Omit<LibraryStore, 'imports'> {
  return {
    tree, sources, proposals: [], essences: new Map(), failed: false,
    refresh: vi.fn(), setProposals: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(),
    source: (id) => { const s = sources.find((x) => x.id === id); return s && { title: s.title, primary_region: s.primary_region } },
    ...over,
  }
}

function applied(lib: Omit<LibraryStore, 'imports'>, start: LibraryProposal[]): LibraryProposal[] {
  const calls = vi.mocked(lib.setProposals).mock.calls
  return calls.reduce((rows, [next]) => (typeof next === 'function' ? next(rows) : next), start)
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

async function draw(route: Partial<LibraryRoute>, lib: Omit<LibraryStore, 'imports'>, onAsk = vi.fn(), onOpenAnswer = vi.fn()) {
  const ctx: Omit<LibraryContext, 'lib'> = { atlas: new Set([REGION.id]), onAsk, onOpenAnswer }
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
const choose = async (trigger: Element | null | undefined, text: string) => {
  await click(trigger)
  await click([...document.querySelectorAll('[role="option"]')].find((o) => o.textContent === text))
}
const rowAction = async (el: HTMLElement, id: string, action: string) => {
  await click(el.querySelector(`[data-source-id="${id}"] + .lacts [data-testid="v85-row-actions"]`))
  await click(document.querySelector(`[role="menuitem"][data-action="${action}"]`))
  return document.querySelector<HTMLElement>('[role="dialog"]')
}
const byText = (el: HTMLElement, sel: string, text: string) => [...el.querySelectorAll(sel)].find((x) => x.textContent?.includes(text))

describe('library home', () => {
  it('shows totals, one block per region listing its sources, then 未歸屬 by source folder', async () => {
    stub([])
    const el = await draw({}, store({ proposals: [{ id: 'p1' } as LibraryProposal], essences: new Map([['dom_sys', { ...saved, stale: true }]]) }))
    expect(el.querySelector('[data-testid="v85-lib-stats"]')?.textContent).toBe('3 份來源2 個區域1 份未歸屬12 次被回答引用')
    const blocks = [...el.querySelectorAll('[data-testid="v85-lib-region"]')]
    expect(blocks.map((b) => b.getAttribute('data-region-id'))).toEqual(['dom_sys', 'dom_run'])
    expect([...blocks[0].querySelectorAll('[data-testid="v85-source-row"]')].map((r) => [r.getAttribute('data-go'), r.querySelector('.d-badge')?.textContent ?? null])).toEqual([['src:a', null], ['src:source.ingest.run1', '尚未啟用']])
    expect(['[data-testid="v85-rows-shared"]', '[data-testid="v85-source-row"] small'].map((sel) => blocks[0].querySelector(sel)?.textContent), 'what both rows repeat shows once').toEqual(['檔案', 'specs · 11/5 匯入 · 被引用 12 次'])
    expect(blocks[0].querySelector('[data-testid="v85-region-name"]')?.getAttribute('data-go')).toBe(`shelf:${KEY}`)
    expect(blocks[0].querySelector('[data-testid="v85-essence-tag"]')?.textContent).toBe('精華過時')
    expect(blocks[0].querySelector('.ldh [data-go^="district:"]')?.getAttribute('data-go')).toBe('district:dom_sys')
    expect(blocks[1].querySelector('.ldh [data-go^="district:"]')).toBeNull()
    expect(blocks[1].textContent).toContain('這裡沒有來源。')
    const unplaced = el.querySelector('[data-testid="v85-lib-unplaced"]')
    expect(unplaced?.querySelector('[data-testid="v85-region-name"]')?.textContent).toBe('未歸屬')
    expect([...unplaced!.querySelectorAll('[data-testid="v85-lib-folder"]')].map((f) => f.getAttribute('data-folder'))).toEqual(['下載/2026'])
    expect(unplaced?.querySelector('[data-testid="v85-source-row"]')?.getAttribute('data-go')).toBe('src:u1')
    expect([...el.querySelectorAll('.ldom, [data-testid="v85-retrieval"], [data-testid="v85-library-claims"]')].slice(-3).map((x) => x.getAttribute('data-testid')), 'sources, then the search card and claims').toEqual(['v85-lib-unplaced', 'v85-retrieval', 'v85-library-claims'])
    expect(el.querySelector('[data-testid="v85-topic-grip"], .spines, [data-testid="v85-move-region"]')).toBeNull()
    expect([...el.querySelectorAll('[data-testid="v85-lib-need"] .pin')].map((p) => `${p.querySelector('p')?.textContent} | ${p.querySelector('[data-go]')?.textContent} ${p.querySelector('[data-go]')?.getAttribute('data-go')}`)).toEqual([
      '1 份新來源，等你決定要不要啟用 | 去啟用 doc:intake', 'Sai 有 1 筆整理提議，什麼都還沒動 | 看提議 doc:reorg', `「系統」的精華裡有 1 個矛盾 | 看矛盾 shelf:${KEY}`, `「系統」的精華過時了 | 去重新萃取 shelf:${KEY}`,
    ])
    expect(el.querySelector('[data-testid="v85-retrieval"]')?.getAttribute('data-state')).toBe('missing')
  })

  it('is a real empty state that points to importing when there is no source', async () => {
    stub([])
    const el = await draw({}, store({ tree: { regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, sources: [] }))
    expect(el.querySelector('[data-testid="v85-lib-stats"]')?.textContent).toBe('0 份來源0 個區域0 份未歸屬0 次被回答引用')
    const empty = el.querySelector('[data-testid="v85-lib-empty"]')
    expect(empty?.textContent).toContain('按「匯入檔案」，或把檔案拖進這一頁。')
    expect(empty?.textContent).not.toContain('資料夾')
    expect(empty?.querySelector('button[data-testid="v85-lib-import"]')?.textContent).toBe('匯入檔案')
    expect(el.querySelector('[data-testid="v85-lib-region"], [data-testid="v85-lib-unplaced"], #libq, [data-n="lshelves"]')).toBeNull()
  })

  it('offers 整理檔案庫 on 未歸屬 when no suggestion waits, and it opens the organise screen', async () => {
    stub([])
    const many: LibrarySource[] = Array.from({ length: 21 }, (_, i) => ({ ...sources[2], id: `u${i}`, title: `n${i}.md` }))
    const el = await draw({}, store({ tree: { regions: [], unplaced: { count: 21, sourceIds: many.map((s) => s.id), refined: { done: 0, total: 21 } } }, sources: many }))
    expect(el.querySelector('[data-testid="v85-lib-stats"]')?.textContent).toBe('21 份來源0 個區域21 份未歸屬0 次被回答引用')
    expect(el.querySelector('[data-testid="v85-lib-need"]'), 'nothing waiting leaves no 需要你 block').toBeNull()
    const action = el.querySelector<HTMLElement>('[data-testid="v85-lib-unplaced"] [data-testid="v85-lib-reorg-open"]')
    expect(action?.textContent).toBe('整理檔案庫')
    const routed: string[] = []
    const onClick = (e: Event) => { const go = (e.target as HTMLElement).closest<HTMLElement>('[data-go]')?.dataset.go; if (go) routed.push(go) }
    document.addEventListener('click', onClick)
    await click(action)
    document.removeEventListener('click', onClick)
    expect(routed).toEqual(['doc:reorg'])
  })

  it('has no 整理檔案庫 with zero sources, with every source placed, or while a suggestion waits in 需要你', async () => {
    stub([])
    let el = await draw({}, store({ tree: { regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, sources: [] }))
    expect(el.querySelector('[data-testid="v85-lib-reorg-open"]')).toBeNull()
    act(() => root?.unmount()); host?.remove()
    const placed = sources.slice(0, 2)
    el = await draw({}, store({ tree: { ...tree, unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, sources: placed }))
    expect(el.querySelector('[data-testid="v85-lib-unplaced"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-lib-reorg-open"]')).toBeNull()
    act(() => root?.unmount()); host?.remove()
    el = await draw({}, store({ proposals: [{ id: 'p1' } as LibraryProposal] }))
    expect(el.querySelector('[data-testid="v85-lib-unplaced"]')).toBeTruthy()
    expect(el.querySelector('[data-testid="v85-lib-reorg-open"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-lib-need"] .pin [data-go="doc:reorg"]')).toBeTruthy()
  })

  it('searches titles and full text and says when synonyms widened it', async () => {
    const calls: Call[] = []
    stub(calls)
    const el = await draw({}, store())
    const input = el.querySelector<HTMLInputElement>('#libq')!
    await act(async () => {
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
      set?.call(input, 'Workspace')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { await new Promise((r) => setTimeout(r, 260)) })
    expect(calls.some((c) => c.url.includes('/v1/library/sources?q=Workspace'))).toBe(true)
    expect(el.querySelector('[data-testid="v85-lib-search-meta"]')?.textContent).toBe('找到 1 份 · 已用同義詞擴展搜尋：Workspace → 工作區')
  })
})

describe('importing files on the library home', () => {
  type Upload = { path: string; collection: string }
  function intake(calls: Call[], uploads: Upload[], answer: (path: string) => { status: number; code?: string; item?: Record<string, unknown> }) {
    const fallback = globalThis.fetch
    const kept: Record<string, unknown>[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const headers = (init?.headers ?? {}) as Record<string, string>
      if (url.endsWith('/v1/collections') && init?.method === 'POST') {
        calls.push({ method: 'POST', url, body: JSON.parse(String(init.body)) })
        return json({ collection: { id: 'col_1', items: [], status: 'OPEN' } }, 201)
      }
      if (url.endsWith('/v1/attachments')) {
        const path = decodeURIComponent(headers['X-Sai-Path'])
        uploads.push({ path, collection: headers['X-Sai-Collection'] })
        const a = answer(path)
        if (a.status >= 400) return json({ ok: false, error: a.code }, a.status)
        kept.push({ path, original_path: path, folder: '', kind: 'txt', ...a.item })
        return json({ ok: true }, 201)
      }
      if (url.endsWith('/v1/collections/col_1/inventory')) {
        calls.push({ method: 'POST', url, body: null })
        if (!kept.length) return json({ ok: false, error: 'collection_empty' }, 400)
        return json({ collection: { id: 'col_1', status: 'INVENTORIED', items: kept, summary: null } })
      }
      return fallback(input, init)
    }))
  }
  const file = (name: string) => new File(['內容'], name, { type: 'text/plain' })
  const pick = async (el: HTMLElement, files: File[]) => {
    const input = el.querySelector<HTMLInputElement>('[data-testid="v85-lib-import-input"]')!
    Object.defineProperty(input, 'files', { value: files, configurable: true })
    await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })) })
  }
  const settled = async (el: HTMLElement, done = (text: string) => text.startsWith('匯入完成')) => {
    const status = () => el.querySelector('[data-testid="v85-lib-import-summary"]')?.textContent ?? ''
    for (let i = 0; i < 100 && !done(status()); i++) {
      await act(async () => { await new Promise((r) => setTimeout(r, 5)) })
    }
    return el.querySelector('[data-testid="v85-lib-import-report"]')!
  }
  const summary = (report: Element) => report.querySelector('[data-testid="v85-lib-import-summary"]')?.textContent
  const rows = (report: Element) => [...report.querySelectorAll('li')].map((li) => [li.getAttribute('data-outcome'), li.textContent])

  it('imports picked files into one collection, says how each went, without refining or organising', async () => {
    const [calls, uploads]: [Call[], Upload[]] = [[], []]
    stub(calls)
    intake(calls, uploads, (path) => (
      path === 'big.pdf' ? { status: 413, code: 'file_too_large' }
        : path === 'tool.exe' ? { status: 201, item: { status: 'UNSUPPORTED', reason: 'type_unsupported' } }
          : path === 'again.md' ? { status: 201, item: { status: 'STAGED', run_id: 'col_1-0001', same_bytes_as: 'source.ingest.old' } }
            : { status: 201, item: { status: 'STAGED', run_id: 'col_1-0000', ...(path === 'page.md' ? { revision_of: 'source.ingest.v1' } : {}) } }))
    const el = await draw({}, store())
    expect(el.querySelector('.limport-bar [data-testid="v85-lib-import"]')?.textContent).toBe('匯入檔案')
    await pick(el, [file('note.txt'), file('page.md'), file('again.md'), file('tool.exe'), file('big.pdf')])
    const report = await settled(el)
    expect(new Set(uploads.map((u) => u.collection))).toEqual(new Set(['col_1']))
    expect(uploads.map((u) => u.path).sort()).toEqual(['again.md', 'big.pdf', 'note.txt', 'page.md', 'tool.exe'])
    expect(summary(report)).toBe('匯入完成：新增 1 份原件，更新 1 份原件，1 份已在檔案庫，2 份沒有匯入。')
    expect(new Set(rows(report).map((r) => r.join('|')))).toEqual(new Set([
      'too_large|big.pdf 檔案太大。一份最多 20 MB。請分成較小的檔案再匯入。',
      'added|note.txt 已放進檔案庫，在「未歸屬」。 打開',
      'revised|page.md 內容改過，存成這份原件的新版本。舊版本還在。 打開',
      'duplicate|again.md 已經在檔案庫。沒有再存一份。',
      'unsupported|tool.exe 格式不支援。可以匯入 PDF、Markdown、HTML、純文字檔和 zip。',
    ]))
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.url.replace(/^.*\/v1\//, ''))).toEqual(['collections', 'collections/col_1/inventory'])
  })

  it('says why when every file failed, and when the runtime does not answer', async () => {
    stub([])
    intake([], [], () => ({ status: 413, code: 'file_too_large' }))
    let el = await draw({}, store())
    await pick(el, [file('big.pdf')])
    let report = await settled(el)
    expect(summary(report)).toBe('匯入完成：新增 0 份原件，0 份已在檔案庫，1 份沒有匯入。')
    expect(rows(report)).toEqual([['too_large', 'big.pdf 檔案太大。一份最多 20 MB。請分成較小的檔案再匯入。']])
    act(() => root?.unmount()); host?.remove()
    stub([])
    el = await draw({}, store())
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch') }))
    await pick(el, [file('note.txt')])
    report = await settled(el, (text) => text.startsWith('執行環境'))
    expect(summary(report)).toBe('執行環境沒有回應。請確認 Sai 正在執行，再匯入一次。')
  })

  it('takes files dropped on the page, also from the empty state', async () => {
    const uploads: Upload[] = []
    stub([])
    intake([], uploads, () => ({ status: 201, item: { status: 'STAGED', run_id: 'col_1-0000' } }))
    const el = await draw({}, store({ tree: { regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, sources: [] }))
    const home = el.querySelector<HTMLElement>('[data-testid="v85-lib-home"]')!
    const drag = (type: string) => {
      const ev = new Event(type, { bubbles: true, cancelable: true })
      Object.defineProperty(ev, 'dataTransfer', { value: { types: ['Files'], items: [], files: [file('drop.txt')] } })
      return ev
    }
    const over = drag('dragover')
    await act(async () => { home.dispatchEvent(over) })
    expect(over.defaultPrevented).toBe(true)
    expect(home.classList.contains('ldrop')).toBe(true)
    await act(async () => { home.dispatchEvent(drag('drop')) })
    const report = await settled(el)
    expect(home.classList.contains('ldrop')).toBe(false)
    expect(uploads.map((u) => u.path)).toEqual(['drop.txt'])
    expect(rows(report)).toEqual([['added', 'drop.txt 已放進檔案庫，在「未歸屬」。 打開']])
  })

  it('makes each batch its own originals, reads the rows in the live region, and links a new original to its page', async () => {
    const calls: Call[] = []
    stub(calls)
    intake(calls, [], (path) => (path === 'big.pdf' ? { status: 413, code: 'file_too_large' } : { status: 201, item: { status: 'STAGED', run_id: 'col_1-0000' } }))
    const el = await draw({}, store())
    await pick(el, [file('notes.txt'), file('big.pdf')])
    const report = await settled(el)
    expect(calls.find((c) => c.url.endsWith('/v1/collections'))?.body).toEqual({ name: '', loose_is_new: true })
    const live = report.querySelector('[role="status"]')!
    expect(live.querySelector('[data-testid="v85-lib-import-summary"]')).toBeTruthy()
    expect(live.querySelector('li[data-outcome="too_large"]')?.textContent).toContain('檔案太大')
    expect(live.querySelector('li[data-outcome="added"] [data-go]')?.getAttribute('data-go')).toBe('src:source.ingest.col_1-0000')
  })

  it('says so when a drop comes while a batch runs, or the drop cannot be read', async () => {
    stub([])
    let release = () => {}
    const gate = new Promise<void>((r) => { release = r })
    const fallback = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/v1/collections')) { await gate; return json({ collection: { id: 'col_1', items: [], status: 'OPEN' } }, 201) }
      return fallback(input, init)
    }))
    const el = await draw({}, store())
    const home = el.querySelector<HTMLElement>('[data-testid="v85-lib-home"]')!
    const drop = (items: unknown[]) => {
      const ev = new Event('drop', { bubbles: true, cancelable: true })
      Object.defineProperty(ev, 'dataTransfer', { value: { types: ['Files'], items, files: [file('drop.txt')] } })
      return ev
    }
    await pick(el, [file('a.txt')])
    await act(async () => { home.dispatchEvent(drop([])) })
    const note = () => el.querySelector('[data-testid="v85-lib-import-drop-note"]')?.textContent
    expect(note()).toBe('上一批還在匯入。等它完成，再把檔案拖進來。')
    release()
    act(() => root?.unmount()); host?.remove()
    stub([])
    const el2 = await draw({}, store())
    const home2 = el2.querySelector<HTMLElement>('[data-testid="v85-lib-home"]')!
    const broken = { webkitGetAsEntry: () => ({ isFile: true, fullPath: '/x.txt', file: (_ok: unknown, fail: (e: Error) => void) => fail(new Error('NotReadableError')) }) }
    await act(async () => { home2.dispatchEvent(drop([broken])) })
    await act(async () => { await new Promise((r) => setTimeout(r, 10)) })
    expect(el2.querySelector('[data-testid="v85-lib-import-drop-note"]')?.textContent).toBe('讀不到拖進來的檔案。請改按「匯入檔案」選擇檔案。')
  })
})

describe('未歸屬 region page', () => {
  it('offers 整理檔案庫 when no suggestion waits, and it opens the organise screen', async () => {
    stub([])
    const el = await draw({ view: 'shelf', shelf: UNPLACED_KEY }, store())
    expect(el.querySelector('[data-testid="v85-lib-region-page"]')?.getAttribute('data-region-id')).toBe('')
    const action = el.querySelector<HTMLElement>('[data-testid="v85-region-reorg-open"]')
    expect(action?.textContent).toBe('整理檔案庫')
    const routed: string[] = []
    const onClick = (e: Event) => { const go = (e.target as HTMLElement).closest<HTMLElement>('[data-go]')?.dataset.go; if (go) routed.push(go) }
    document.addEventListener('click', onClick)
    await click(action)
    document.removeEventListener('click', onClick)
    expect(routed).toEqual(['doc:reorg'])
  })

  it('has no 整理檔案庫 while a suggestion waits, with no 未歸屬 source, or on a region page', async () => {
    stub([])
    let el = await draw({ view: 'shelf', shelf: UNPLACED_KEY }, store({ proposals: [{ id: 'p1' } as LibraryProposal] }))
    expect(el.querySelector('[data-testid="v85-lib-region-page"]')).toBeTruthy()
    expect(el.querySelector('[data-testid="v85-region-reorg-open"]')).toBeNull()
    act(() => root?.unmount()); host?.remove()
    el = await draw({ view: 'shelf', shelf: UNPLACED_KEY }, store({ tree: { ...tree, unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } }, sources: sources.slice(0, 2) }))
    expect(el.querySelector('[data-testid="v85-lib-region-page"]')).toBeTruthy()
    expect(el.querySelector('[data-testid="v85-region-reorg-open"]')).toBeNull()
    act(() => root?.unmount()); host?.remove()
    el = await draw({ view: 'shelf', shelf: KEY }, store())
    expect(el.querySelector('[data-testid="v85-region-reorg-open"]')).toBeNull()
  })
})

describe('region essence', () => {
  it('labels each sentence with its evidence and shows conflicts with both sides', async () => {
    stub([], { essence: saved })
    const el = await draw({ view: 'shelf', shelf: KEY }, store())
    const labels = [...el.querySelectorAll('[data-testid="v85-essence-sentence"] .lev')].map((x) => x.textContent)
    expect(labels).toEqual(['有引文', '推論', '證據不足'])
    expect(el.querySelector('[data-testid="v85-essence-sentence"] blockquote')?.textContent).toContain('SPEC.yaml · 第 4 段「decided by the server」')
    expect(el.querySelectorAll('[data-testid="v85-essence-sentence"]')[2].textContent).toContain('沒有提供引文')
    expect(el.querySelectorAll('[data-testid="v85-essence-sentence"]')[1].textContent).toContain('來源裡沒有一段含有這句引文')
    const conflict = el.querySelector('[data-testid="v85-essence-conflict"]')
    expect(conflict?.textContent).toContain('來源之間的矛盾：能不能用真實資料？')
    expect(conflict?.textContent).toContain('新筆記.md · 可以')
    await click(el.querySelector('[data-testid="v85-essence-sentence"]'))
    expect(el.querySelector('[data-testid="v85-essence-sentence"]')?.classList.contains('open')).toBe(true)
  })

  it('keeps the stale note on a region page and offers to extract again', async () => {
    stub([], { essence: { ...saved, stale: true } })
    const el = await draw({ view: 'shelf', shelf: KEY }, store())
    expect(el.querySelector('[data-testid="v85-essence-stale"]')?.textContent).toContain('可能過時')
  })

  it('reads and runs the essence by region id, only after the consent is ticked', async () => {
    const calls: Call[] = []
    stub(calls, { essence: null })
    const lib = store()
    const el = await draw({ view: 'shelf', shelf: KEY }, lib)
    expect([[...el.querySelectorAll('[data-n="lsrcs"], [data-testid="v85-essence"], [data-testid="v85-claims"]')].map((x) => x.querySelector('[data-testid="v85-essence-ask"]') !== null), el.querySelector('[data-testid="v85-essence"] h3, [data-testid="v85-versions"], [data-testid="v85-contradictions"]')], 'sources first, then the extract button; no versions or contradiction block').toEqual([[false, true, false], null])
    expect(calls.some((c) => c.method === 'GET' && c.url.includes('/v1/essence?region_id=dom_sys'))).toBe(true)
    await click(el.querySelector('[data-testid="v85-essence-ask"]'))
    await click(el.querySelector('[data-testid="v85-essence-go"]'))
    expect(calls.filter((c) => c.method === 'POST')).toEqual([])
    await click(el.querySelector('[data-testid="v85-essence-agree"]'))
    await click(el.querySelector('[data-testid="v85-essence-go"]'))
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([{ region_id: 'dom_sys', language: 'zh-TW' }])
    expect(lib.setEssence).toHaveBeenCalledWith('dom_sys', expect.objectContaining({ summary: 'Kernel 是契約。' }))
  })

  it('the essence consent names no token or cost estimate', async () => {
    stub([], { essence: null })
    const el = await draw({ view: 'shelf', shelf: KEY }, store())
    await click(el.querySelector('[data-testid="v85-essence-ask"]'))
    const consent = el.querySelector('[data-testid="v85-essence-consent"]')
    expect(consent?.textContent).toContain('最多呼叫')
    expect(consent?.textContent).not.toContain('預估')
    expect(consent?.querySelector('[data-mock], .v84r-todo')).toBeNull()
  })

  it('keeps two regions with the same name apart: each reads and shows its own essence', async () => {
    const twins: LibraryTree = {
      regions: [
        { region: { id: 'dom_a', name: '系統' }, count: 0, sourceIds: [], refined: { done: 0, total: 0 } },
        { region: { id: 'dom_b', name: '系統' }, count: 0, sourceIds: [], refined: { done: 0, total: 0 } },
      ],
      unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } },
    }
    stub([])
    const home = await draw({}, store({ tree: twins, sources: [], essences: new Map([['dom_a', { ...saved, stale: true }], ['dom_b', saved]]) }))
    const tags = [...home.querySelectorAll('[data-testid="v85-lib-region"]')].map((b) => b.querySelector('[data-testid="v85-essence-tag"]')?.textContent)
    expect(tags[0]).toBe('精華過時')
    expect(tags[1]).not.toBe('精華過時')
    act(() => root?.unmount())
    const calls: Call[] = []
    stub(calls, { essenceFor: { dom_a: null, dom_b: saved } })
    const page = await draw({ view: 'shelf', shelf: routeKey('dom_a') }, store({ tree: twins, sources: [] }))
    expect(page.querySelector('[data-testid="v85-essence"]')?.textContent).toEqual(expect.not.stringContaining('還沒萃取'))
    expect(calls.filter((c) => c.url.includes('/v1/essence')).every((c) => c.url.includes('region_id=dom_a'))).toBe(true)
  })

  it('shows how many characters were read, and names sources the run did not finish', async () => {
    stub([], {
      essence: {
        ...saved,
        chars_read: 280,
        chars_total: 4000,
        partial: true,
        unread: [{ id: 'missing', title: '還沒讀的筆記' }],
      },
    })
    const el = await draw({ view: 'shelf', shelf: KEY }, store())
    expect(el.querySelector('[data-testid="v85-essence-coverage"]')?.textContent).toContain('280')
    expect(el.querySelector('[data-testid="v85-essence-coverage"]')?.textContent).toContain('4000')
    expect(el.querySelector('[data-testid="v85-essence-unread"]')?.textContent).toContain('還沒讀的筆記')
  })
})

describe('region page', () => {
  it('has the region name, the star map link, essence, claims and the sources', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [{
      id: 'clm_1', version: 1, text: '伺服器決定契約。', status: 'candidate', review: 'none', conditions: [], support: [], counter: [],
      support_count: 0, region_ids: ['dom_sys'], quote_only_count: 0, mismatch_count: 0, counter_count: 0, at: '2026-11-05T00:00:00Z',
    }] })
    const el = await draw({ view: 'shelf', shelf: KEY }, store())
    expect(calls.some((c) => c.url.includes('/v1/claims?region_id=dom_sys'))).toBe(true)
    expect(calls.some((c) => c.url.includes(`/v1/versions/${encodeURIComponent('region:dom_sys')}`))).toBe(true)
    expect(el.querySelector('[data-testid="v85-claims"]')?.textContent).toContain('伺服器決定契約。')
    expect(el.querySelector('.ttl')?.textContent).toBe('系統')
    expect(el.querySelector('[data-testid="v85-region-on-map"]')?.getAttribute('data-go')).toBe('district:dom_sys')
    expect(el.querySelector('[data-testid="v85-essence"]')).toBeTruthy()
    expect(el.querySelector('[data-testid="v85-claims"]')).toBeTruthy()
    expect([...el.querySelectorAll('[data-testid="v85-source-row"]')].map((r) => r.getAttribute('data-source-id'))).toEqual(['a', 'source.ingest.run1'])
  })

  it('moves a source to another existing region with one call, then reloads the Library and the star map', async () => {
    const calls: Call[] = []
    stub(calls)
    const lib = store()
    const heard = vi.fn()
    window.addEventListener('sai:library', heard)
    const el = await draw({ view: 'shelf', shelf: KEY }, lib)
    const trigger = el.querySelector<HTMLButtonElement>('[data-source-id="a"] + .lacts [data-testid="v85-row-actions"]')!
    expect(trigger.getAttribute('aria-label')).toBe('「SPEC.yaml」的動作')
    await click(trigger)
    expect([...document.querySelectorAll('[role="menuitem"]')].map((o) => o.textContent)).toEqual(['不需提煉', '移到區域…'])
    await click(trigger)
    const dialog = await rowAction(el, 'a', 'move')
    expect(dialog?.textContent).toContain('把「SPEC.yaml」移到區域')
    const menu = dialog!.querySelector<HTMLElement>('[data-testid="v85-move-region"]')!
    expect(document.activeElement).toBe(menu)
    expect(menu.textContent).toBe('移到區域…')
    await click(menu)
    expect([...document.querySelectorAll('[role="option"]')].map((o) => o.textContent)).toEqual(['跑步'])
    await click(document.querySelector('[role="option"]'))
    expect(menu.textContent).toBe('跑步')
    const go = dialog!.querySelector<HTMLButtonElement>('[data-testid="v85-move-go"]')
    expect(go?.getAttribute('aria-label')).toBe('把「SPEC.yaml」移過去')
    await click(go)
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
    window.removeEventListener('sai:library', heard)
    expect(calls.filter((c) => c.method === 'POST')).toEqual([{ method: 'POST', url: expect.stringContaining('/v1/library/sources/a/region'), body: { region_id: 'dom_run' } }])
    expect(lib.refresh).toHaveBeenCalled()
    expect(heard).toHaveBeenCalled()
  })

  it('sends nothing when only the highlighted option changes, as arrow keys do on a closed menu', async () => {
    const calls: Call[] = []
    stub(calls)
    const lib = store()
    const el = await draw({ view: 'shelf', shelf: KEY }, lib)
    const dialog = await rowAction(el, 'a', 'move')
    const menu = dialog!.querySelector<HTMLElement>('[data-testid="v85-move-region"]')!
    const go = dialog!.querySelector<HTMLButtonElement>('[data-testid="v85-move-go"]')
    expect(go?.disabled).toBe(true)
    await choose(menu, '跑步')
    await act(async () => {
      menu.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
      await new Promise((r) => setTimeout(r, 0))
    })
    expect(calls.filter((c) => c.method === 'POST')).toEqual([])
    expect(lib.refresh).not.toHaveBeenCalled()
    expect(go?.disabled).toBe(false)
  })

  it('makes every region link a button the keyboard reaches and Enter opens', async () => {
    stub([])
    const el = await draw({}, store())
    const routed: string[] = []
    const onClick = (e: Event) => { const go = (e.target as HTMLElement).closest<HTMLElement>('[data-go]')?.dataset.go; if (go) routed.push(go) }
    document.addEventListener('click', onClick)
    const name = el.querySelector<HTMLElement>('[data-testid="v85-lib-region"] [data-testid="v85-region-name"]')!
    expect(name).toBeInstanceOf(HTMLButtonElement)
    name.focus()
    expect(document.activeElement).toBe(name)
    // A focused button turns Enter into a click; the engine routes that click.
    await act(async () => {
      if (!name.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))) return
      name.click()
    })
    document.removeEventListener('click', onClick)
    expect(routed).toEqual([`shelf:${KEY}`])
    expect(el.querySelectorAll('a[data-go]')).toHaveLength(0)
  })

  it('says so when the region is gone, and moves nothing', async () => {
    stub([], { moveFails: true })
    const lib = store()
    const el = await draw({ view: 'shelf', shelf: KEY }, lib)
    const dialog = await rowAction(el, 'a', 'move')
    await choose(dialog!.querySelector('[data-testid="v85-move-region"]'), '跑步')
    await click(dialog!.querySelector('[data-testid="v85-move-go"]'))
    expect(dialog!.textContent).toContain('那個區域已經不在了')
    expect(lib.refresh).not.toHaveBeenCalled()
  })

  it('opens 未歸屬 as its own page, by source folder, with no essence or claims and one line that says why', async () => {
    const calls: Call[] = []
    stub(calls)
    const el = await draw({ view: 'shelf', shelf: 'unplaced' }, store())
    expect(el.querySelector('.ttl')?.textContent).toBe('未歸屬')
    expect(el.querySelector('[data-testid="v85-essence"], [data-testid="v85-claims"], [data-testid="v85-region-on-map"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-unplaced-no-record"]')?.textContent).toContain('未歸屬不是一個區域')
    expect(calls.filter((c) => /\/v1\/(essence|claims|versions)/.test(c.url))).toEqual([])
    expect(el.querySelector('[data-testid="v85-lib-folder"]')?.getAttribute('data-folder')).toBe('下載/2026')
    const dialog = await rowAction(el, el.querySelector('[data-testid="v85-source-row"]')!.getAttribute('data-source-id')!, 'move')
    await click(dialog!.querySelector('[data-testid="v85-move-region"]'))
    expect([...document.querySelectorAll('[role="option"]')].map((o) => o.textContent)).toEqual(['系統', '跑步'])
  })

  it('says a region that is gone is not found', async () => {
    stub([])
    const el = await draw({ view: 'shelf', shelf: 'dom_gone' }, store())
    expect(el.textContent).toContain('找不到這個區域')
  })
})

describe('source page: answers that cite it', () => {
  const answer = (i: number, over: Partial<LibraryCitedBy> = {}): LibraryCitedBy => ({
    thread_id: `t${i}`, message_id: `m${i}`, title: `對話 ${i}`, created_at: `2026-11-${String(i).padStart(2, '0')}T08:30:00Z`, deleted: false, ...over,
  })
  const section = (el: HTMLElement) => el.querySelector('[data-n="lcite"]')!

  it('says so when no answer cites it', async () => {
    stub([], { citedBy: { count: 0, rows: [] } })
    const el = await draw({ view: 'src', source: 'a' }, store())
    expect(section(el).querySelector('h3')?.textContent).toBe('引用過它的回答 · 0 則')
    expect(section(el).textContent).toContain('還沒有回答引用這份。')
    expect(section(el).querySelector('[data-testid="v85-cited-by"]')).toBeNull()
  })

  it('lists each answer with its thread title and time, and a click opens that answer', async () => {
    stub([], { citedBy: { count: 3, rows: [answer(3), answer(2, { deleted: true, title: '' }), answer(1)] } })
    const onOpenAnswer = vi.fn()
    const el = await draw({ view: 'src', source: 'a' }, store(), vi.fn(), onOpenAnswer)
    expect(section(el).querySelector('h3')?.textContent).toBe('引用過它的回答 · 3 則')
    const rows = [...section(el).querySelectorAll('[data-testid="v85-cited-by"] li')]
    expect(rows).toHaveLength(3)
    expect(rows.map((li) => li.querySelector('button, .gone')?.textContent)).toEqual(['對話 3', '已刪除的對話', '對話 1'])
    expect(rows[0].querySelector('time')?.getAttribute('dateTime')).toBe('2026-11-03T08:30:00Z')
    expect(rows[0].querySelector('time')?.textContent).not.toBe('')
    expect(rows[1].querySelector('button')).toBeNull()
    expect(section(el).textContent).not.toContain('顯示最近')
    await click(rows[2].querySelector('button'))
    expect(onOpenAnswer).toHaveBeenCalledWith('t1', 'm1')
  })

  it('shows the latest 20 and says how many there are', async () => {
    const rows = Array.from({ length: 20 }, (_, i) => answer(25 - i))
    stub([], { citedBy: { count: 25, rows } })
    const el = await draw({ view: 'src', source: 'a' }, store())
    expect(section(el).querySelector('h3')?.textContent).toBe('引用過它的回答 · 25 則')
    expect(section(el).querySelectorAll('[data-testid="v85-cited-by"] li')).toHaveLength(20)
    expect(section(el).textContent).toContain('顯示最近 20 則，共 25 則')
    expect(section(el).querySelector('[data-mock], .v84r-todo')).toBeNull()
  })
})

describe('source page', () => {
  it('shows versions newest first, aliases, grown concepts, and hands the source to the conversation', async () => {
    stub([])
    const onAsk = vi.fn()
    const el = await draw({ view: 'src', source: 'a' }, store(), onAsk)
    expect(el.querySelector('.over')?.textContent).toBe('檔案庫')
    expect(el.querySelector('[data-testid="v85-source-region"] [data-go]')?.getAttribute('data-go')).toBe(`shelf:${KEY}`)
    expect(el.querySelector('[data-testid="v85-source-region"] [data-go]')?.textContent).toBe('系統')
    expect(el.querySelector('[data-testid="v85-source-also-in"]')?.textContent).toBe('跑步')
    expect(el.querySelector('[data-testid="v85-source-folder"]')?.textContent).toBe('specs')
    expect(el.textContent).toContain('同區域的其他來源')
    expect(byText(el, '.sec', '同區域的其他來源')?.querySelector('[data-testid="v85-source-row"]')?.getAttribute('data-source-id')).toBe('source.ingest.run1')
    expect(el.querySelector('.meta')?.textContent).toContain('第 2 版 · 被引用 12 次 · 已啟用')
    expect([...el.querySelectorAll('.lrev li')].map((li) => li.textContent)).toEqual(['第 2 版11/5 · 目前', '第 1 版10/1'])
    expect(el.querySelector('.lrev [data-go]')?.getAttribute('data-go')).toBe('src:a0')
    expect(byText(el, '.d-badge', '規格書')).toBeTruthy()
    expect(byText(el, '.d-badge-primary', '系統邊界')).toBeTruthy()
    await click(el.querySelector('[data-testid="v85-ask"]'))
    expect(onAsk).toHaveBeenCalledWith({ id: 'a', title: 'SPEC.yaml', summary: '開頭' })
    const rename = el.querySelector('[data-testid="v85-rename"]')
    expect(rename?.getAttribute('aria-label')).toBe('改名稱')
    expect(rename?.textContent).not.toContain('改名稱')
    expect(el.querySelector('[data-testid="v85-move"]')).toBeNull()
    expect(el.querySelector('[data-testid="lib-read-via-original"]')?.textContent).toContain('開啟原件')
  })

  it.each([[0, null], [3200, '3200']])('says the content is incomplete when scripts hold %i more characters', async (unread, shown) => {
    stub([], { unread })
    const note = (await draw({ view: 'src', source: 'a' }, store())).querySelector('[data-testid="v85-source-unread"]')
    if (shown) expect(note?.textContent).toContain(shown)
    else expect(note).toBeNull()
  })

  it('marks an unconfirmed concept, says what auto growth did, and sends a stopped step again only on 再試一次', async () => {
    const calls: Call[] = []
    stub(calls, { page: {
      concepts: [{ id: 'c1', title: '系統邊界', kind: 'CONCEPT', status: 'CONFIRMED' }, { id: 'c2', title: '節點', kind: 'CONCEPT', status: 'CANDIDATE' }],
      auto_growth: { growth: { state: 'uncertain', reason: 'interrupted', until: null }, refine: { state: 'pending', reason: 'token_budget', until: null } },
    } })
    const el = await draw({ view: 'src', source: 'a' }, store())
    expect([...el.querySelectorAll('[data-testid="v85-concept-unconfirmed"]')].map((b) => b.textContent)).toEqual(['節點不對對'])
    expect(el.querySelector('[data-testid="v85-auto"]')?.textContent).toContain('不確定有沒有完成。')
    expect(el.querySelector('[data-testid="v85-auto-refine"]')?.textContent).toBe('提煉：排隊中。 token 上限用完了。到設定重新開啟就會繼續。')
    expect(calls.filter((c) => c.url.endsWith('/auto-growth/retry'))).toEqual([])
    await click(el.querySelector('[data-testid="v85-auto-retry"]'))
    expect(calls.filter((c) => c.url.endsWith('/auto-growth/retry')).map((c) => c.body)).toEqual([{ source_id: 'a' }])
  })

  it('activates a staged source with one press and no grant', async () => {
    const calls: Call[] = []
    stub(calls, { page: { id: 'source.ingest.run1', active: false } })
    const el = await draw({ view: 'src', source: 'source.ingest.run1' }, store())
    expect(el.querySelector('[data-testid="v85-auto"]')).toBeNull()
    await click(el.querySelector('[data-testid="v85-activate-open"]'))
    expect(calls.filter((c) => c.url.includes('/activate')).map((c) => c.body)).toEqual([{}])
    expect(calls.some((c) => c.url.endsWith('/v1/library/grants'))).toBe(false)
  })

  it('renders the uploaded markdown and keeps the summary', async () => {
    stub([], { markdown: true, essence: saved })
    const el = await draw({ view: 'src', source: 'a' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    expect(el.querySelector('[data-n="lsum"]')?.textContent).toContain('Kernel 是契約。')
    expect(el.querySelector('.lmd h1')?.textContent).toBe('標題')
    expect(el.querySelector('.lmd strong')?.textContent).toBe('粗')
    expect(el.querySelector('[data-testid="v85-open-original"]')?.textContent).toBe('開啟原件')
  })

  it.each([
    ['CONVERSATION', 'Sai 記下的對話'],
    ['LOCAL_FILE', '在這台電腦上'],
  ])('says where a %s original came from', async (location, words) => {
    stub([], { location })
    const el = await draw({ view: 'src', source: 'a' }, store())
    expect(el.querySelector('.meta')?.textContent).toContain(words)
  })

  it('adds an alias through the runtime', async () => {
    const calls: Call[] = []
    stub(calls)
    const el = await draw({ view: 'src', source: 'a' }, store())
    await click(el.querySelector('[data-testid="v85-alias-add"]'))
    const input = el.querySelector<HTMLInputElement>('[data-testid="v85-alias-input"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, 'Spec')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { input.form?.requestSubmit(); await new Promise((r) => setTimeout(r, 0)) })
    expect(calls.find((c) => c.url.endsWith('/v1/library/sources/a/aliases'))?.body).toEqual({ alias: 'Spec' })
    expect(byText(el, '.d-badge', 'Spec')).toBeTruthy()
  })

  it('opens 提煉 consent listing provider and chain, then saves a refined draft', async () => {
    const calls: Call[] = []
    stub(calls)
    const el = await draw({ view: 'src', source: 'a' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    await click(el.querySelector('[data-testid="v85-refine-open"]'))
    const consent = el.querySelector('[data-testid="v85-refine-consent"]')
    expect(consent?.textContent).toContain('qwen')
    expect(consent?.textContent).toContain('qwen-a')
    const agree = el.querySelector<HTMLInputElement>('[data-testid="v85-refine-agree"]')!
    await act(async () => { agree.click() })
    await click(el.querySelector('[data-testid="v85-refine-send"]'))
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    const post = calls.find((c) => c.method === 'POST' && c.url.includes('/refine'))
    expect(post?.body).toMatchObject({ consent: { purpose: 'library_refine', provider: 'qwen' } })
    expect(el.querySelector('[data-testid="v85-open-refined"]')?.getAttribute('data-go')).toBe('refined:ref_1')
  })

  it('a refine run without an answer says so and offers no draft', async () => {
    stub([], { refineAnswer: { id: 'ref_failed', ok: false, status: 'FAILED', error: 'windows_failed', partial: true, body: { sections: [] } } })
    const el = await draw({ view: 'src', source: 'a' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    await click(el.querySelector('[data-testid="v85-refine-open"]'))
    await act(async () => { el.querySelector<HTMLInputElement>('[data-testid="v85-refine-agree"]')!.click() })
    await click(el.querySelector('[data-testid="v85-refine-send"]'))
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    expect(el.querySelector('[data-testid="v85-open-refined"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-refine-consent"] [role="alert"]')?.textContent).toBe('提煉失敗。')
  })

  it('skips a source with clear structure: plain reason, its outline, and 仍要提煉 with the call count', async () => {
    const calls: Call[] = []
    stub(calls, { refinePreview: {
      mode: 'skipped', calls: 0, override_calls: 2, windows: 2,
      rule: { headings: 12, tables: 4, chars: 2869, sections_per_1k: 5.58 },
      outline: [{ text: '一、結論先講', segment_id: 'segment.0002' }, { text: '二、現況', segment_id: 'segment.0005' }],
    } })
    const el = await draw({ view: 'src', source: 'a' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    await click(el.querySelector('[data-testid="v85-refine-open"]'))
    const skip = el.querySelector('[data-testid="v85-refine-skip"]')
    expect(skip?.textContent).toContain('這份來源不需要提煉')
    expect(skip?.textContent).toContain('12 個標題、4 個表格')
    expect([...el.querySelectorAll('[data-testid="v85-refine-outline"] li')].map((li) => li.getAttribute('data-segment-id')))
      .toEqual(['segment.0002', 'segment.0005'])
    expect(el.querySelector('[data-testid="v85-refine-consent"]')).toBeNull()
    const kept = calls.filter((c) => c.method === 'POST' && c.url.includes('/refine'))
    expect(kept).toHaveLength(1)
    expect((kept[0].body as { consent: Record<string, unknown> }).consent.override).toBeUndefined()
    const override = el.querySelector('[data-testid="v85-refine-override"]')
    expect(override?.textContent).toBe('仍要提煉')
    await click(override)
    expect(el.querySelector('[data-testid="v85-refine-consent"]')?.textContent).toContain('最多呼叫 2 次')
    await act(async () => { el.querySelector<HTMLInputElement>('[data-testid="v85-refine-agree"]')!.click() })
    await click(el.querySelector('[data-testid="v85-refine-send"]'))
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    const post = calls.filter((c) => c.method === 'POST' && c.url.includes('/refine')).at(-1)
    expect(post?.body).toMatchObject({ consent: { purpose: 'library_refine', override: true, calls: 2 } })
  })

  it('asks for the full call count when the server skips a source only after the consent', async () => {
    const calls: Call[] = []
    stub(calls, { refinePreview: { windows: 1, calls: 3 }, refineSkips: true })
    const el = await draw({ view: 'src', source: 'a' }, store())
    await click(el.querySelector('[data-testid="v85-refine-open"]'))
    await act(async () => { el.querySelector<HTMLInputElement>('[data-testid="v85-refine-agree"]')!.click() })
    await click(el.querySelector('[data-testid="v85-refine-send"]'))
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    await click(el.querySelector('[data-testid="v85-refine-override"]'))
    expect(el.querySelector('[data-testid="v85-refine-consent"]')?.textContent).toContain('最多呼叫 3 次')
    await act(async () => { el.querySelector<HTMLInputElement>('[data-testid="v85-refine-agree"]')!.click() })
    await click(el.querySelector('[data-testid="v85-refine-send"]'))
    const post = calls.filter((c) => c.method === 'POST' && c.url.includes('/refine')).at(-1)
    expect(post?.body).toMatchObject({ consent: { override: true, calls: 3 } })
  })
})

describe('deleting a source', () => {
  it('shows what is affected, writes nothing until the Owner confirms, and the cancel button has the focus', async () => {
    const calls: Call[] = []
    stub(calls)
    const lib = store()
    const el = await draw({ view: 'src', source: 'a' }, lib)
    const open = el.querySelector<HTMLButtonElement>('[data-testid="v85-delete-open"]')
    expect(open?.textContent).toBe('刪除')
    expect(open?.tagName).toBe('BUTTON')
    await click(open)
    const dialog = document.querySelector('[role="dialog"]')
    expect(dialog?.getAttribute('aria-modal')).toBe('true')
    expect(dialog?.textContent).toContain('要刪除「SPEC.yaml」嗎？')
    const confirm = document.querySelector('[data-testid="v85-delete-confirm"]')
    expect(confirm?.textContent).toContain('共 2 份')
    expect(document.querySelector('[data-testid="v85-delete-refined"]')?.textContent).toBe('1 份提煉稿不再顯示。')
    expect(document.querySelector('[data-testid="v85-delete-claims"]')?.textContent).toContain('3 筆主張的證據改為待複核')
    expect(document.querySelector('[data-testid="v85-delete-concepts"]')?.textContent).toContain('1 個概念保留')
    expect(confirm?.textContent).toContain('原件仍留在磁碟上')
    expect(document.activeElement?.getAttribute('data-testid')).toBe('v85-delete-cancel')
    expect(document.querySelector('[data-testid="v85-delete-send"]')?.className).toContain('d-btn-error')
    expect(calls.filter((c) => c.url.endsWith('/delete')).map((c) => c.method)).toEqual(['GET'])
    await click(document.querySelector('[data-testid="v85-delete-cancel"]'))
    expect(document.querySelector('[data-testid="v85-delete-confirm"]')).toBeNull()
    expect(document.activeElement?.getAttribute('data-testid')).toBe('v85-delete-open')
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/delete'))).toBe(false)
    await click(el.querySelector('[data-testid="v85-delete-open"]'))
    await click(document.querySelector('[data-testid="v85-delete-send"]'))
    expect(calls.find((c) => c.method === 'POST' && c.url.endsWith('/v1/library/sources/a/delete'))?.body).toEqual({ confirm: true })
    expect(el.querySelector('[data-testid="v85-source-deleted"]')?.textContent).toContain('已刪除「SPEC.yaml」。原件仍在磁碟上。')
    expect(el.querySelector('[data-testid="v85-source-deleted"] [data-go="doc:lib"]')).toBeTruthy()
    expect(lib.refresh).toHaveBeenCalled()
  })

  it('closes on Escape, writes nothing and returns the focus to 刪除', async () => {
    const calls: Call[] = []
    stub(calls)
    const el = await draw({ view: 'src', source: 'a' }, store())
    await click(el.querySelector('[data-testid="v85-delete-open"]'))
    const confirm = document.querySelector('[data-testid="v85-delete-confirm"]')
    expect(confirm?.textContent).toContain('對話也不再引用它')
    await act(async () => { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(document.querySelector('[data-testid="v85-delete-confirm"]')).toBeNull()
    expect(document.activeElement?.getAttribute('data-testid')).toBe('v85-delete-open')
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/delete'))).toBe(false)
  })
})

describe('refined page', () => {
  async function page(refined?: Record<string, unknown>) {
    stub([], { refined })
    const el = await draw({ view: 'refined', refined: 'ref_1' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    return el
  }

  it('lists the concepts of its source, the unconfirmed ones marked', async () => {
    const el = await page({ ...HEAVY, concepts: [{ id: 'c2', title: '節點', kind: 'CONCEPT', status: 'CANDIDATE' }] })
    expect(el.querySelector('[data-testid="v85-refined-concepts"] [data-testid="v85-concept-unconfirmed"]')?.textContent).toBe('節點不對對')
  })

  it('heavy: shows key points, section headings, a list and a table, each unit cited', async () => {
    const el = await page()
    expect(el.querySelector('[data-testid="v85-refined-page"]')).toBeTruthy()
    const points = el.querySelector('[data-testid="v85-refined-points"]')
    expect(points?.querySelector('h3')?.textContent).toBe('重點')
    expect(points?.querySelectorAll('li').length).toBe(3)
    expect(points?.textContent).toContain('證據不足')
    const headings = [...el.querySelectorAll('[data-testid="v85-refined-section"] h4')].map((h) => h.textContent)
    expect(headings).toEqual(['現況', '數字'])
    expect(el.querySelector('[data-testid="v85-refined-body"]')?.textContent).toContain('重排後的一句')
    expect(el.querySelectorAll('[data-testid="v85-refined-section"] [data-testid="v85-cite-1"]')).toHaveLength(1)
    expect(el.querySelector('[data-testid="v85-cite-0"]')).toBeNull()
    expect(el.querySelectorAll('[data-testid="v85-refined-list"] li').length).toBe(2)
    const table = el.querySelector('[data-testid="v85-refined-table"]')
    expect([...table!.querySelectorAll('th')].map((c) => c.textContent?.trim())).toEqual(['年度', '合計 [3]'])
    expect(table?.querySelectorAll('tbody tr').length).toBe(1)
    expect(el.querySelector('[data-testid="v85-refined-notes"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-refined-omitted"]')?.textContent).toContain('省略的一段')
    expect(el.querySelector('[data-testid="v85-refined-see-original"]')?.getAttribute('data-go')).toBe('src:a')
  })

  it('sparse: one paragraph, no key points section, no omitted', async () => {
    const el = await page({ ...HEAVY, key_points: [], omitted: [],
      body: { sections: [{ heading: null, blocks: [{ kind: 'paragraph', text: '只有一句。[1]', citations: [1], label: 'ok' }] }] } })
    expect(el.querySelector('[data-testid="v85-refined-points"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-refined-section"] h4')).toBeNull()
    expect(el.querySelector('[data-testid="v85-refined-body"]')?.textContent).toContain('只有一句')
    expect(el.querySelector('[data-testid="v85-refined-omitted"]')).toBeNull()
  })

  it('shows a model heading one level below its source heading, and an empty source heading stays a heading', async () => {
    const blocks = [{ kind: 'paragraph', text: '一句。 [1]', citations: [1], label: 'ok' }]
    const el = await page({ ...HEAVY, body: { sections: [
      { heading: '卡片', heading_from: 'source', blocks: [] },
      { heading: '軍形', heading_from: 'editor', under: '卡片', blocks },
      { heading: '卡片', heading_from: 'source', blocks },
      { heading: '結語', heading_from: 'source', blocks: [] },
    ] } })
    const shown = [...el.querySelectorAll('[data-testid="v85-refined-section"]')].map((s) => [...s.children].map((c) => `${c.tagName} ${c.textContent}`))
    expect(shown).toEqual([['H4 卡片'], ['H5 軍形', 'P 一句。 [1]'], ['H4 卡片（續）', 'P 一句。 [1]'], ['H4 結語']])
  })

  it('shows a key point with the heading and label it stands under', async () => {
    const el = await page({ ...HEAVY, key_points: [
      { text: '報一個不會覺得可惜的價格。', place: ['業配', '報價原則'], citations: [1], label: 'ok' },
      { text: '標籤／整句。', place: [], citations: [1], label: 'ok' },
    ] })
    const items = [...el.querySelectorAll('[data-testid="v85-refined-points"] li')].map((li) => li.textContent)
    expect(items).toEqual(['業配 › 報價原則：報一個不會覺得可惜的價格。 [1]', '標籤／整句。 [1]'])
  })

  it('empty: says the draft has no body', async () => {
    const el = await page({ ...HEAVY, key_points: [], body: { sections: [] }, references: [], omitted: [] })
    expect(el.querySelector('[data-testid="v85-refined-body"]')?.textContent).toContain('這份提煉稿沒有正文。')
  })

  it('an old refine/1 draft still reads its paragraphs', async () => {
    const el = await page({ ...HEAVY, v: 1, pipeline: 'refine/1', stale: true, key_points: undefined,
      body: { paragraphs: [{ text: '舊的一段。[1]', citations: [1], label: 'ok' }] } })
    expect(el.querySelector('[data-testid="v85-refined-body"]')?.textContent).toContain('舊的一段')
  })
})

describe('reorganize', () => {
  it('needs the consent tick before the grant and the job, and accepts one proposal at a time', async () => {
    const calls: Call[] = []
    const proposal: LibraryProposal = {
      id: 'p1', source_id: 'a', status: 'PENDING', reason: '在講 LOG 的分工。',
      from: { region_id: null, region_name: null, title: '對話 10/19' },
      to: { region_id: 'dom_1', region_name: '系統', new_region: null, title: '對話 10/19' },
    }
    const fresh: LibraryProposal = { ...proposal, id: 'p2', to: { region_id: null, region_name: null, new_region: '活文件', title: '對話 10/19' } }
    const none: LibraryProposal = { ...proposal, id: 'p3', to: { region_id: null, region_name: null, new_region: null, title: '對話 10/19' } }
    stub(calls)
    const lib = store({ proposals: [proposal, fresh, none] })
    const el = await draw({ view: 'reorg' }, lib)
    expect(el.querySelector('[data-testid="v85-reorg-disclosure"]')?.getAttribute('data-provider')).toBe('qwen')
    expect(el.querySelector<HTMLButtonElement>('[data-testid="v85-reorg-go"]')?.disabled).toBe(true)
    expect(calls.some((c) => c.url.endsWith('/v1/library/grants'))).toBe(false)
    const targets = [...el.querySelectorAll('[data-testid="v85-proposal-target"]')].map((n) => n.textContent)
    expect(targets).toEqual(['未歸屬→系統', '未歸屬→新區域：活文件', '沒有合適的區域，留在未歸屬。'])
    const row = el.querySelector('[data-testid="v85-proposal"]')
    await click(row?.querySelector('[data-testid="v85-proposal-accept"]'))
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/v1/library/proposals/p1/accept'))).toBe(true)
    expect(applied(lib, [proposal, fresh, none])).toEqual([fresh, none])
  })
  it('keeps both decisions when a second proposal is decided before the list redraws', async () => {
    const calls: Call[] = []
    const base: LibraryProposal = {
      id: 'p1', source_id: 'a', status: 'PENDING', reason: '',
      from: { region_id: null, region_name: null, title: 'A' },
      to: { region_id: 'dom_1', region_name: '系統', new_region: null, title: 'A' },
    }
    const rows = [base, { ...base, id: 'p2' }, { ...base, id: 'p3' }]
    stub(calls)
    const lib = store({ proposals: rows })
    const el = await draw({ view: 'reorg' }, lib)
    const [first, second] = el.querySelectorAll('[data-testid="v85-proposal"]')
    await click(first.querySelector('[data-testid="v85-proposal-accept"]'))
    await click(second.querySelector('[data-testid="v85-proposal-skip"]'))
    expect(applied(lib, rows).map((p) => p.id)).toEqual(['p3'])
  })
  it('says when the call count includes the call that names the new regions', async () => {
    stub([], { naming: 1 })
    const plan = (await draw({ view: 'reorg' }, store())).querySelector('[data-testid="v85-reorg-plan"]')
    expect(plan?.textContent).toContain('最多 4 次計費的模型呼叫')
    expect(plan?.textContent).toContain('這個次數包含開始時的 1 次呼叫')
  })
  it('names the most model calls, grants exactly that, and lists the sources a failed run left without a suggestion', async () => {
    const calls: Call[] = []
    const failed: LibraryJob = {
      id: 'job_1', v: 2, state: 'PARTIAL', reason: 'batches_failed', grant_id: 'grant_1', result: null,
      batches: [{ source_ids: ['a'], status: 'failed', reason: 'timed_out', calls: 1 }, { source_ids: ['b'], status: 'done', reason: null, calls: 1, missing: [] },
        { source_ids: ['c'], status: 'failed', reason: 'provider_error', error_code: 'AUTH_FAILED', calls: 1 }],
    }
    stub(calls, { job: failed })
    const el = await draw({ view: 'reorg' }, store())
    expect(el.querySelector('[data-testid="v85-reorg-plan"]')?.getAttribute('data-max-calls')).toBe('3')
    expect(el.querySelector('[data-testid="v85-reorg-plan"]')?.textContent).toContain('最多 3 次計費的模型呼叫')
    const agree = el.querySelector<HTMLInputElement>('[data-testid="v85-reorg-agree"]')
    await click(agree)
    await click(el.querySelector('[data-testid="v85-reorg-go"]'))
    expect(calls.find((c) => c.url.endsWith('/v1/library/grants'))?.body).toMatchObject({ max_calls: 3 })
    expect(el.querySelector('[data-testid="v85-reorg-job"]')?.getAttribute('data-done')).toBe('3')
    const row = el.querySelector('[data-testid="v85-reorg-without"] li')
    expect(row?.getAttribute('data-reason')).toBe('timed_out')
    expect(row?.textContent).toContain('模型逾時')
    const failedRow = el.querySelector('[data-testid="v85-reorg-without"] li[data-code="AUTH_FAILED"]')
    expect(failedRow?.textContent).toContain('金鑰被拒絕（AUTH_FAILED）')
    expect(el.querySelector('[data-testid="v85-reorg-settings-hint"]')?.textContent).toContain('設定')
  })
})

describe('organise screen opened while a run is going', () => {
  it('follows the running job and starts no second one', async () => {
    const calls: Call[] = []
    const running: LibraryJob = { id: 'job_9', v: 2, state: 'RUNNING', reason: null, grant_id: 'grant_9', batches: [{ source_ids: ['a'], status: 'pending', reason: null, calls: 0 }], result: null }
    stub(calls, { jobs: [running], job: running })
    const el = await draw({ view: 'reorg' }, store())
    expect(el.querySelector('[data-testid="v85-reorg-job"]')?.getAttribute('data-state')).toBe('RUNNING')
    expect(el.querySelector<HTMLButtonElement>('[data-testid="v85-reorg-go"]')?.disabled).toBe(true)
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/v1/library/jobs'))).toBe(false)
  })
  it('says a press joined the run another tab started, and revokes the grant it no longer needs', async () => {
    const calls: Call[] = []
    const other: LibraryJob = { id: 'job_9', v: 2, state: 'RUNNING', reason: null, grant_id: 'grant_9', batches: [{ source_ids: ['a'], status: 'pending', reason: null, calls: 0 }], result: null }
    stub(calls, { job: other })
    const el = await draw({ view: 'reorg' }, store())
    await click(el.querySelector('[data-testid="v85-reorg-agree"]'))
    await click(el.querySelector('[data-testid="v85-reorg-go"]'))
    expect(el.querySelector('[data-testid="v85-reorg-job"]')?.getAttribute('data-state')).toBe('RUNNING')
    expect(el.querySelector('[data-testid="v85-reorg-joined"]')?.textContent).toBe('這次按下接上了進行中的整理，不會重複計費。')
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/v1/library/grants/grant_1/revoke'))).toBe(true)
  })
  it('a press that starts its own run keeps its grant and says nothing about joining', async () => {
    const calls: Call[] = []
    stub(calls)
    const el = await draw({ view: 'reorg' }, store())
    await click(el.querySelector('[data-testid="v85-reorg-agree"]'))
    await click(el.querySelector('[data-testid="v85-reorg-go"]'))
    expect(el.querySelector('[data-testid="v85-reorg-job"]')).not.toBeNull()
    expect(el.querySelector('[data-testid="v85-reorg-joined"]')).toBeNull()
    expect(calls.some((c) => c.url.includes('/revoke'))).toBe(false)
  })
})

describe('asking again for a skipped source', () => {
  it('lists skipped sources, and 重新建議區域 asks again for that one only and recounts the run', async () => {
    const calls: Call[] = []
    stub(calls, { excluded: ['u1', 'a'] })
    const el = await draw({ view: 'reorg' }, store())
    const box = el.querySelector('[data-testid="v85-reorg-excluded"]')
    expect(box?.querySelector('summary')?.textContent).toContain('2 份')
    expect(el.querySelector('[data-testid="v85-reorg-disclosure"]')?.getAttribute('data-count')).toBe('1')
    const row = box?.querySelector('li[data-source-id="u1"]')
    expect(row?.textContent).toContain('收據.pdf')
    expect(row?.querySelector('button')?.textContent).toBe('重新建議區域')
    await click(row?.querySelector('[data-testid="v85-reorg-ask-again"]'))
    const ask = calls.filter((c) => c.url.endsWith('/v1/library/reorganize/ask-again'))
    expect(ask).toEqual([{ method: 'POST', url: expect.stringContaining('/ask-again'), body: { source_id: 'u1' } }])
    expect(el.querySelector('[data-testid="v85-reorg-disclosure"]')?.getAttribute('data-count')).toBe('2')
    expect([...el.querySelectorAll('[data-testid="v85-reorg-excluded"] li')].map((li) => li.getAttribute('data-source-id'))).toEqual(['a'])
  })
})

describe('intake', () => {
  it('lists the sources not yet activated and has no placement suggestions', async () => {
    stub([])
    const el = await draw({ view: 'intake' }, store())
    expect(el.querySelector('.greet')?.textContent).toBe('1 份新來源，等你看一眼')
    expect(el.querySelectorAll('[data-testid="v85-source-row"]')).toHaveLength(1)
    expect(el.querySelector('[data-testid="v85-intake-activate"]')?.textContent).toBe('全部啟用')
    expect(el.querySelector('[data-testid="v85-intake-mock"], [data-mock]')).toBeNull()
  })
})

describe('library on a language switch', () => {
  afterEach(async () => { await setAppLocale('zh-TW') })

  it('shows English labels, and a switch redraws the same screen in place', async () => {
    stub([])
    const el = await draw({}, store())
    const stats = el.querySelector('[data-testid="v85-lib-stats"]')
    expect(stats?.textContent).toContain('份來源')
    await act(async () => { await setAppLocale('en') })
    expect(el.querySelector('[data-testid="v85-lib-stats"]')).toBe(stats)
    expect(stats?.textContent).toBe('3 sources2 regions1 unplaced12 citations in answers')
    expect(el.querySelector('.greet')?.textContent).toBe('Your originals are all here.')
    expect(el.querySelector('[data-testid="v85-lib-need"]')?.textContent).toContain('1 new source is waiting')
  })

  it('shows a source that loads after a failed load and a language round trip', async () => {
    stub([])
    const answer = vi.mocked(fetch).getMockImplementation()!
    let fail = true
    vi.mocked(fetch).mockImplementation(async (input, init) =>
      fail && String(input).endsWith('/v1/library/sources/a') ? json({}, 500) as unknown as Response : answer(input, init))
    const el = await draw({ view: 'src', source: 'a' }, store())
    expect(el.querySelector('.lnone[role="alert"]')).toBeTruthy()
    fail = false
    for (const locale of ['en', 'zh-TW'] as const) {
      await act(async () => { await setAppLocale(locale) })
      await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
      expect(el.querySelector('.lnone[role="alert"]')).toBeNull()
      expect(el.querySelector('[data-testid="v85-lib-source-page"]')).toBeTruthy()
    }
  })
  it('shows loading, not the old failure, when the language comes back before its refetch answers', async () => {
    stub([])
    const answer = vi.mocked(fetch).getMockImplementation()!
    const held: (() => void)[] = []
    let mode: 'fail' | 'hold' | 'answer' = 'fail'
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      if (!String(input).endsWith('/v1/library/sources/a') || mode === 'answer') return answer(input, init)
      if (mode === 'fail') return json({}, 500) as unknown as Response
      await new Promise<void>((r) => { held.push(r) })
      return answer(input, init)
    })
    const el = await draw({ view: 'src', source: 'a' }, store())
    expect(el.querySelector('.lnone[role="alert"]')).toBeTruthy()
    mode = 'hold'
    await act(async () => { await setAppLocale('en') })
    await act(async () => { await setAppLocale('zh-TW') })
    expect(el.querySelector('.lnone[role="alert"]')).toBeNull()
    expect(el.querySelector('.lnone[role="status"]')?.textContent).toBe('正在讀取來源…')
    mode = 'answer'
    await act(async () => { held.forEach((r) => r()); await new Promise((r) => setTimeout(r, 0)) })
    expect(el.querySelector('[data-testid="v85-lib-source-page"]')).toBeTruthy()
  })
})

describe('提煉稿 actions and the Library layout', () => {
  const asIs = (id: string, stale = false) => ({ ...sources.find((x) => x.id === id)!, refined: { id: `ref_${id}`, stale, as_is: true } })

  it('home: each region is a heading card whose name opens its page, rows sit under it and the arrow folds them', async () => {
    stub([])
    const el = await draw({}, store())
    const block = el.querySelector('[data-testid="v85-lib-region"][data-region-id="dom_sys"]')!
    expect(block.querySelector('[data-testid="v85-region-name"]')?.getAttribute('data-go')).toBe(`shelf:${KEY}`)
    const arrow = block.querySelector<HTMLButtonElement>('[data-testid="v85-region-toggle"]')!
    expect(arrow.getAttribute('aria-expanded')).toBe('true')
    expect(arrow.getAttribute('aria-label')).toBe('收合或展開「系統」')
    expect(block.querySelectorAll('[data-testid="v85-region-rows"] [data-testid="v85-source-row"]').length).toBe(2)
    await click(arrow)
    expect(arrow.getAttribute('aria-expanded')).toBe('false')
    expect(block.querySelector('[data-testid="v85-region-rows"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-lib-unplaced"] [data-testid="v85-region-rows"]')).toBeTruthy()
  })

  it('region page: a row offers 不需提煉, and the whole region is marked in one call without any model', async () => {
    const calls: Call[] = []
    stub(calls)
    const heard = vi.fn()
    window.addEventListener('sai:library', heard)
    const el = await draw({ view: 'shelf', shelf: KEY }, store())
    const bulk = el.querySelector<HTMLButtonElement>('[data-testid="v85-region-keep-as-is"]')!
    expect(bulk.textContent).toBe('這個區域全部不需提煉（2 份）')
    await rowAction(el, 'a', 'keep-as-is')
    await click(bulk)
    window.removeEventListener('sai:library', heard)
    const posts = calls.filter((c) => c.method === 'POST')
    expect(posts).toEqual([
      { method: 'POST', url: expect.stringContaining('/v1/library/refined/as-is'), body: { source_ids: ['a'] } },
      { method: 'POST', url: expect.stringContaining('/v1/library/refined/as-is'), body: { source_ids: ['a', 'source.ingest.run1'] } },
    ])
    expect(calls.some((c) => c.url.includes('/sources/') && c.url.includes('/refine'))).toBe(false)
    expect(heard).toHaveBeenCalledTimes(2)
    expect(el.textContent).toContain('已標記 2 份不需提煉。')
  })

  it('region page: while a row 不需提煉 runs, the 「⋯」 keeps the focus and only the item is disabled', async () => {
    stub([])
    const real = globalThis.fetch
    let release = () => {}
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init?: RequestInit) =>
      String(input).includes('/v1/library/refined/as-is')
        ? new Promise((done) => { release = () => done(real(input, init)) })
        : real(input, init)))
    const el = await draw({ view: 'shelf', shelf: KEY }, store())
    const trigger = el.querySelector<HTMLButtonElement>('[data-source-id="a"] + .lacts [data-testid="v85-row-actions"]')!
    await rowAction(el, 'a', 'keep-as-is')
    expect(trigger.disabled).toBe(false)
    expect(document.activeElement).toBe(trigger)
    await click(trigger)
    const item = document.querySelector<HTMLButtonElement>('[role="menuitem"][data-action="keep-as-is"]')!
    expect(item.getAttribute('aria-disabled')).toBe('true')
    expect(document.activeElement).toBe(item)
    await act(async () => { release(); await new Promise((r) => setTimeout(r, 0)) })
  })

  it('region page: a marked source reads 不需提煉 and can be undone; a fully marked region has no bulk button', async () => {
    const calls: Call[] = []
    stub(calls)
    const marked = [asIs('a'), asIs('source.ingest.run1'), sources[2]]
    const el = await draw({ view: 'shelf', shelf: KEY }, store({ sources: marked }))
    expect(el.querySelector('[data-testid="v85-region-keep-as-is"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-rows-shared"]')?.textContent).toContain('不需提煉')
    await click(el.querySelector('[data-source-id="a"] + .lacts [data-testid="v85-row-actions"]'))
    const undo = document.querySelector('[role="menuitem"][data-action="keep-as-is-undo"]')
    expect(undo?.textContent).toBe('取消「不需提煉」')
    await click(undo)
    expect(calls.filter((c) => c.method === 'DELETE')).toEqual([{ method: 'DELETE', url: expect.stringContaining('/v1/library/refined/ref_a'), body: null }])
  })

  it('source page: the structure gate keeps the source as 不需提煉 by itself, next to 仍要提煉, and it can be undone', async () => {
    const calls: Call[] = []
    stub(calls, { refinePreview: { mode: 'skipped', calls: 0, override_calls: 1, rule: { headings: 4, tables: 1, chars: 900 }, outline: [] } })
    const lib = store()
    const el = await draw({ view: 'src', source: 'a' }, lib)
    await click(el.querySelector('[data-testid="v85-refine-open"]'))
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.url)).toEqual([expect.stringContaining('/sources/a/refine')])
    expect(lib.refresh).toHaveBeenCalled()
    const gate = el.querySelector('[data-testid="v85-refine-skip"]')!
    expect([...gate.querySelectorAll('.opts button')].map((b) => b.textContent)).toEqual(['仍要提煉', '取消「不需提煉」', '取消'])
    expect(gate.textContent).toContain('沒有呼叫模型')
    await click(gate.querySelector('[data-testid="v85-keep-as-is-undo"]'))
    expect(calls.filter((c) => c.method === 'DELETE').map((c) => c.url)).toEqual([expect.stringContaining('/v1/library/refined/ref_a')])
    expect(el.querySelector('[data-testid="v85-refine-skip"]')).toBeNull()
  })

  it('source page: a 過時 提煉稿 offers 重新提煉 (normal consent) and 刪除 after one confirmation', async () => {
    const calls: Call[] = []
    stub(calls, { refineResult: { ...HEAVY, stale: true, stale_reason: 'source_changed' } })
    const lib = store()
    const el = await draw({ view: 'src', source: 'a' }, lib)
    const stale = el.querySelector('[data-testid="v85-refined-stale"]')!
    expect(stale.textContent).toContain('可能過時')
    await click(stale.querySelector('[data-testid="v85-refined-again"]'))
    expect(el.querySelector('[data-testid="v85-refine-consent"]')?.textContent).toContain('最多呼叫 1 次')
    await click(stale.querySelector('[data-testid="v85-refined-remove"]'))
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
    await click(el.querySelector('[data-testid="v85-refined-remove-yes"]'))
    expect(calls.filter((c) => c.method === 'DELETE')).toEqual([{ method: 'DELETE', url: expect.stringContaining('/v1/library/refined/ref_1'), body: null }])
    expect(el.querySelector('[data-testid="v85-refined-stale"]')).toBeNull()
    expect(lib.refresh).toHaveBeenCalled()
  })

  it('refined page: an as-is draft says so; a 過時 refine/1 draft can be deleted and the page says it is gone', async () => {
    const calls: Call[] = []
    stub(calls, { refined: { ...HEAVY, mode: 'as_is', provider: null, model: null, key_points: [] } })
    let el = await draw({ view: 'refined', refined: 'ref_1' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    expect(el.querySelector('[data-testid="v85-refined-as-is"]')?.textContent).toBe('這份提煉稿是原文原樣，沒有呼叫模型。')
    expect(el.querySelector('[data-testid="v85-refined-stale"]')).toBeNull()
    act(() => root?.unmount())
    stub(calls, { refined: { ...HEAVY, v: 1, pipeline: 'refine/1', stale: true, body: { paragraphs: [{ text: '舊的一段。[1]', citations: [1], label: 'ok' }] } } })
    el = await draw({ view: 'refined', refined: 'ref_1' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    expect(el.querySelector('[data-testid="v85-refined-again"]')?.getAttribute('data-go')).toBe('src:a')
    await click(el.querySelector('[data-testid="v85-refined-remove"]'))
    await click(el.querySelector('[data-testid="v85-refined-remove-yes"]'))
    expect(calls.filter((c) => c.method === 'DELETE').length).toBe(1)
    expect(el.querySelector('[data-testid="v85-refined-removed"]')?.textContent).toContain('這份提煉稿已刪除。')

    act(() => root?.unmount())
    const served = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).includes('/v1/library/refined/') ? new Response(JSON.stringify({ ok: false, error: 'not_found' }), { status: 404 }) : served(input, init)))
    el = await draw({ view: 'refined', refined: 'ref_1' }, store())
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    expect(el.querySelector('[data-testid="v85-refined-removed"]')?.textContent).toContain('這份提煉稿已刪除。')
    expect(el.querySelector('[data-testid="v85-refined-removed"] [data-go]')?.getAttribute('data-go')).toBe('src:a')
  })
})
