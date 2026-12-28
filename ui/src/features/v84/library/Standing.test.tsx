/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { StandingState } from '../../../lib/runtimeApi'
import { pausedBlock } from '../todayMoves'
import { LibraryHost, type LibraryContext } from './LibraryScreens'
import { routeKey, type LibraryRoute } from './model'
import type { LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Call = { method: string; url: string; body: Record<string, unknown> | null }
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body }) as unknown as Response
const ON: StandingState = { on: true, paused: false, problem: null, provider: 'qwen' }
const OFF: StandingState = { on: false, paused: false, problem: null, provider: null }
const CAP: StandingState = { on: true, paused: true, problem: { reason: 'token_budget', until: null }, provider: 'qwen' }
const REGION = { id: 'dom_sys', name: '系統' }
const source = {
  id: 'a', title: 'a.md', source_kind: 'FILE', summary: '', original: { uri: null, location: 'LOCAL_FILE', file: true, markdown: false },
  concepts: [], candidates: [], citation_count: 0, cited_by: [], primary_region: REGION, also_in: [], source_folder: '',
  active: true, imported_at: '2026-11-05T00:00:00Z', aliases: [], unread_chars: 0, revisions: [],
}
const refined = { v: 2, id: 'ref_1', sources: [{ id: 'a', content_hash: 'h1' }], pipeline: 'refine/2', mode: 'rebuild', provider: 'qwen', model: 'qwen-a', status: 'SUCCEEDED' }

/** `stops`: the first standing 整理成筆記 is the one that reaches the cap, and the grant is paused after it.
 * `reply`: answers a POST to a path ending so before the defaults do. */
function stub(calls: Call[], standing: StandingState, stops = false, reply: Record<string, [number, unknown]> = {}) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://sai.test')
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url: url.pathname, body: init?.body ? JSON.parse(String(init.body)) : null })
    const path = url.pathname
    if (path.endsWith('/v1/library/auto-growth/state')) return json({ ok: true, ...standing })
    const own = method === 'POST' ? Object.entries(reply).find(([end]) => path.endsWith(end)) : undefined
    if (own) return json(own[1][1], own[1][0])
    if (stops && path.endsWith('/v1/library/sources/a/refine') && method === 'POST') {
      standing = CAP
      return json({ ok: false, error: 'standing_stopped', reason: 'token_budget', until: null }, 409)
    }
    if (path.endsWith('/v1/library/sources/a/refine') && method === 'GET') {
      return json({ ok: true, preview: { ok: true, purpose: 'library_refine', provider: 'qwen', model: 'qwen-a', chain: ['qwen-a'], windows: 1, calls: 1, scope: 's', sources: [], mode: 'rebuild' }, result: null })
    }
    if (path.endsWith('/v1/library/sources/a/refine')) return json({ ...refined, ok: true })
    if (path.endsWith('/v1/library/sources/a/text')) return json({ ok: true, format: 'text', text: '', left_out: 0, cut: false })
    if (path.endsWith('/v1/library/sources/a')) return json({ source })
    if (path.endsWith('/v1/library/reorganize/preview')) {
      return json({ ok: true, purpose: 'library_reorg', provider: 'qwen', chain: ['qwen-a'], source_ids: ['a'], count: 1, head_chars: 300, scope: 's', batch_size: 8, batches: 1, retries_per_batch: 2, max_calls: 3 })
    }
    if (path.endsWith('/v1/library/grants')) return json({ grant: { id: 'grant_1' } }, 201)
    if (path.endsWith('/v1/library/jobs') && method === 'POST') return json({ job: { id: 'job_1', v: 2, state: 'RUNNING', reason: null, grant_id: 'grant_1', batches: [{ source_ids: ['a'], status: 'pending', reason: null, calls: 0 }], result: null } })
    if (path.endsWith('/v1/library/jobs')) return json({ jobs: [] })
    if (path.endsWith('/v1/essence') && method === 'POST') return json({ ok: true, summary: '摘要。', logic: [{ text: '一句。', source_ids: ['a'] }], evidence: [], conflicts: [], used: ['a'] })
    if (path.endsWith('/v1/essence')) return json({ essence: null, reach: { egress_hosts: ['127.0.0.1'], local: true } })
    return json({ ok: true, claims: [], versions: [] })
  }))
}

const lib = {
  tree: { regions: [{ region: REGION, count: 1, sourceIds: ['a'], refined: { done: 0, total: 1 } }], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } },
  sources: [{ id: 'a', title: 'a.md', source_kind: 'FILE', imported_at: '2026-11-05T00:00:00Z', active: true, citation_count: 0, primary_region: REGION, also_in: [], source_folder: '' }],
  proposals: [], essences: new Map(), failed: false, refresh: vi.fn(), setProposals: vi.fn(), setEssence: vi.fn(), notePage: vi.fn(),
  source: () => undefined, imports: {} as LibraryStore['imports'],
} as unknown as LibraryStore
const ctx: LibraryContext = { lib, atlas: new Set(), onAsk: vi.fn(), onOpenAnswer: vi.fn() }

let root: Root | null = null
const host = document.createElement('div')
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
async function show(route: Partial<LibraryRoute>, shown = ctx) {
  await setAppLocale('zh-TW')
  document.body.appendChild(host)
  root ??= createRoot(document.createElement('div'))
  await act(async () => { root?.render(<LibraryHost host={host} route={{ view: 'src', shelf: null, source: null, domain: null, ...route } as LibraryRoute} ctx={shown} onDrawn={() => undefined} />) })
  await settle()
  await settle()
}
async function click(selector: string) {
  await act(async () => { host.querySelector<HTMLElement>(selector)?.click() })
  await settle()
}
const posted = (calls: Call[], path: string) => calls.filter((c) => c.method === 'POST' && c.url.endsWith(path)).map((c) => c.body)

afterEach(() => {
  act(() => root?.unmount())
  root = null
  host.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('整理成筆記 on a source page', () => {
  it('starts at once under the standing grant, with no consent box', async () => {
    const calls: Call[] = []
    stub(calls, ON)
    await show({ view: 'src', source: 'a' })
    await click('[data-testid="v85-refine-open"]')
    expect(host.querySelector('[data-testid="v85-refine-consent"]')).toBeNull()
    expect(host.querySelector('[data-testid="v85-refine-agree"]')).toBeNull()
    expect(posted(calls, '/v1/library/sources/a/refine')).toEqual([{ standing: true }])
    expect(host.querySelector('[data-testid="v85-open-refined"]')?.getAttribute('data-go')).toBe('refined:ref_1')
  })

  it('keeps its consent for this run when the switch is off', async () => {
    const calls: Call[] = []
    stub(calls, OFF)
    await show({ view: 'src', source: 'a' })
    await click('[data-testid="v85-refine-open"]')
    expect(host.querySelector('[data-testid="v85-refine-agree"]')).toBeTruthy()
    expect(posted(calls, '/v1/library/sources/a/refine')).toEqual([])
  })

  it('shows one paused line with the reason and sends nothing when the cap is reached', async () => {
    const calls: Call[] = []
    stub(calls, CAP)
    await show({ view: 'src', source: 'a' })
    await click('[data-testid="v85-refine-open"]')
    const line = host.querySelector('[data-testid="v85-standing-paused"]')
    expect(line?.textContent).toBe('自動整理已暫停：這 30 天的 token 上限用完了。 到設定繼續')
    expect(line?.querySelector('[data-go="doc:settings"]')).toBeTruthy()
    expect(host.querySelector('[data-testid="v85-refine-agree"]')).toBeNull()
    expect(posted(calls, '/v1/library/sources/a/refine')).toEqual([])
  })
})

describe('整理成筆記 that reaches the cap', () => {
  it('shows the paused line in place of an error', async () => {
    const calls: Call[] = []
    stub(calls, ON, true)
    await show({ view: 'src', source: 'a' })
    await click('[data-testid="v85-refine-open"]')
    await settle()
    expect(posted(calls, '/v1/library/sources/a/refine')).toEqual([{ standing: true }])
    expect(host.querySelector('[data-testid="v85-standing-paused"]')?.textContent).toBe('自動整理已暫停：這 30 天的 token 上限用完了。 到設定繼續')
    expect(host.querySelector('[data-testid="v85-refine-standing"]')).toBeNull()
  })
})

describe('整理 and 跨書整理 under the standing grant', () => {
  it('organise has no consent tick and asks the runtime for a grant from the standing one', async () => {
    const calls: Call[] = []
    stub(calls, ON)
    await show({ view: 'reorg' })
    expect(host.querySelector('[data-testid="v85-reorg-agree"]')).toBeNull()
    expect(host.querySelector('[data-testid="v85-reorg-disclosure"]')?.textContent).toContain('不再另外詢問')
    await click('[data-testid="v85-reorg-go"]')
    expect(posted(calls, '/v1/library/grants')).toEqual([{ consent: { standing: true, scope: 's' }, max_calls: 3, ttl_hours: 24 }])
  })

  it('organise keeps its consent tick when the switch is off', async () => {
    stub([], OFF)
    await show({ view: 'reorg' })
    expect(host.querySelector('[data-testid="v85-reorg-agree"]')).toBeTruthy()
  })

  it('a region essence starts at once', async () => {
    const calls: Call[] = []
    stub(calls, ON)
    await show({ view: 'shelf', shelf: routeKey(REGION.id) })
    await click('[data-testid="v85-essence-ask"]')
    expect(host.querySelector('[data-testid="v85-essence-consent"]')).toBeNull()
    expect(posted(calls, '/v1/essence')).toEqual([{ region_id: REGION.id, language: 'zh-TW', standing: true }])
  })
})

describe('a grant that does not cover the run when it is sent', () => {
  it('整理成筆記 falls back to the consent for this run', async () => {
    const calls: Call[] = []
    stub(calls, ON, false, { '/v1/library/sources/a/refine': [409, { ok: false, error: 'standing_uncovered', reason: 'source_not_active' }] })
    await show({ view: 'src', source: 'a' })
    await click('[data-testid="v85-refine-open"]')
    expect(host.querySelector('[data-testid="v85-refine-agree"]')).toBeTruthy()
    expect(host.querySelector('[role="alert"]')).toBeNull()
  })

  it('整理 falls back to the consent tick', async () => {
    const calls: Call[] = []
    stub(calls, ON, false, { '/v1/library/grants': [409, { ok: false, error: 'standing_off' }] })
    await show({ view: 'reorg' })
    await click('[data-testid="v85-reorg-go"]')
    expect(host.querySelector('[data-testid="v85-reorg-agree"]')).toBeTruthy()
  })

  it('整理 runs under the grant again once the source is active again, on the same screen', async () => {
    const calls: Call[] = []
    stub(calls, ON, false, { '/v1/library/grants': [409, { ok: false, error: 'standing_uncovered' }] })
    const withSource = (active: boolean): LibraryContext => ({ ...ctx, lib: { ...lib, sources: lib.sources!.map((s) => ({ ...s, active })) } })
    const agree = () => host.querySelector('[data-testid="v85-reorg-agree"]')
    await show({ view: 'reorg' }, withSource(true))
    expect(agree()).toBeNull()
    await click('[data-testid="v85-reorg-go"]')
    expect(agree()).toBeTruthy()
    await show({ view: 'reorg' }, withSource(false))
    expect(agree()).toBeTruthy()
    await show({ view: 'reorg' }, withSource(true))
    expect(agree()).toBeNull()
  })

  it('跨書整理 falls back to the consent for this run', async () => {
    const calls: Call[] = []
    stub(calls, ON, false, { '/v1/essence': [200, { ok: false, error: 'standing_uncovered', reason: 'source_not_active' }] })
    await show({ view: 'shelf', shelf: routeKey(REGION.id) })
    await click('[data-testid="v85-essence-ask"]')
    expect(host.querySelector('[data-testid="v85-essence-agree"]')).toBeTruthy()
    expect(host.querySelector('[data-testid="v85-essence-error"]')).toBeNull()
  })

  it('an essence whose outcome is unknown says so', async () => {
    stub([], ON, false, { '/v1/essence': [200, { ok: false, error: 'uncertain' }] })
    await show({ view: 'shelf', shelf: routeKey(REGION.id) })
    await click('[data-testid="v85-essence-ask"]')
    expect(host.querySelector('[data-testid="v85-essence-error"]')?.textContent).toBe('這次可能已經送出，結果不明，token 已經算進上限。Sai 不會自己重送，要再整理請再按一次。')
  })

  it('the paused region page can be closed', async () => {
    stub([], CAP)
    await show({ view: 'shelf', shelf: routeKey(REGION.id) })
    await click('[data-testid="v85-essence-ask"]')
    expect(host.querySelector('[data-testid="v85-standing-paused"]')).toBeTruthy()
    await act(async () => { [...host.querySelectorAll<HTMLElement>('button')].find((b) => b.textContent === '取消')?.click() })
    await settle()
    expect(host.querySelector('[data-testid="v85-standing-paused"]')).toBeNull()
    expect(host.querySelector('[data-testid="v85-essence-ask"]')).toBeTruthy()
  })
})

describe('Today', () => {
  it('has one paused line with the reason only while the grant is paused', async () => {
    await setAppLocale('zh-TW')
    expect(pausedBlock(CAP)).toContain('自動整理已暫停：這 30 天的 token 上限用完了。')
    expect(pausedBlock(CAP)).toContain('data-go="doc:settings"')
    expect([pausedBlock(ON), pausedBlock(OFF), pausedBlock(null)]).toEqual(['', '', ''])
  })
})
