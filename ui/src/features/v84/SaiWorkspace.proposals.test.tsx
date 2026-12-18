/**
 * @vitest-environment happy-dom
 */
import { act, useLayoutEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, useNavigate, type NavigateFunction } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../i18n'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const LETTER = { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} }
const domain = (id: string, label: string) => ({ id, label, lifecycle: 'CANDIDATE', observation_count: 1, explicit_user_named: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const placed = (knowledge_ref: string, domain_ref: string) => ({ id: `p.${knowledge_ref}.${domain_ref}`, knowledge_ref, domain_ref, lifecycle: 'CANDIDATE', observation_count: 1, explicit: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const concept = (id: string, name: string, status = 'CANDIDATE') => ({ id, kind: 'CONCEPT', status, governable: true, title: id, display_title: name, payload: { id: `concept.${id}`, canonical_name: name }, metadata: {}, created_at: '' })
const relation = (id: string, source: string, target: string) => ({ id, kind: 'RELATION', status: 'CANDIDATE', governable: true, title: id, payload: { source_ref: source, target_ref: target, relation_type: 'SUPPORTS' }, metadata: {}, created_at: '' })

function serve(world: () => { candidates: unknown[]; graph?: unknown }, onReject?: (url: string) => unknown) {
  const reads = { universe: 0 }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (onReject && url.endsWith('/reject')) return onReject(url)
    if (url.includes('/v1/universe')) { reads.universe++; return json({ ok: true, totals: {}, growth_enabled: false, candidates: world().candidates }) }
    if (url.includes('/v1/world/graph')) return json({ ok: true, graph: world().graph ?? { domains: [], placements: [], links: [] } })
    if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
    if (url.endsWith('/v1/library')) return json({ groups: [] })
    if (url.includes('/v1/library/sources')) return json({ sources: [] })
    if (url.includes('/v1/letter/today')) return json({ ok: true, letter: LETTER })
    if (url.includes('/v1/conversations')) return json({ threads: [] })
    return json({})
  }))
  return reads
}

async function until(pred: () => boolean, host: HTMLElement) {
  for (let i = 0; i < 120; i++) { if (pred()) return; await act(async () => { await new Promise((r) => setTimeout(r, 50)) }) }
  throw new Error(`timed out: ${(host.textContent ?? '').replace(/\s+/g, ' ').slice(0, 180)}`)
}

async function mount() {
  vi.stubEnv('DEV', false)
  const { SaiWorkspace } = await import('./SaiWorkspace')
  const nav: { to: NavigateFunction | null } = { to: null }
  const Nav = () => { const to = useNavigate(); useLayoutEffect(() => { nav.to = to }); return null }
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter><Nav /><SaiWorkspace /></MemoryRouter>) })
  await until(() => host.querySelector<HTMLElement>('.v84-workspace')?.dataset.map === 'current' && host.querySelector('#v84r-today') !== null, host)
  const deepLink = async (route: string) => {
    history.replaceState(null, '', `/?go=${encodeURIComponent(route)}`)
    await act(async () => { nav.to!('/') })
  }
  return { host, deepLink, waitFor: (pred: () => boolean) => until(pred, host), unmount: async () => { await act(async () => { root.unmount() }); host.remove() } }
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
  history.replaceState(null, '', '/')
})

describe('今天 lists the proposals search lists (SAI-661)', () => {
  const rows = (host: HTMLElement) => [...host.querySelectorAll('#v84r-today .srcs li')]

  it('names each concept and link, links every row to its item, and leaves out decided and other kinds', async () => {
    serve(() => ({ candidates: [
      concept('c1', '八角框架'), concept('c2', '聯想', 'CONFIRMED'), relation('r1', 'concept.c1', 'c2'),
      { id: 'ev', kind: 'EVIDENCE', status: 'CANDIDATE', governable: true, title: 'ev', payload: { target_ref: 'c1', summary: '證據' }, metadata: {}, created_at: '' },
    ] }))
    const m = await mount()
    expect(rows(m.host).map((li) => li.querySelector('a')?.textContent)).toEqual(['八角框架', '八角框架與聯想的關聯'])
    expect(rows(m.host)[1].querySelector('a')?.getAttribute('data-go')).toBe('link:r1')
    expect(m.host.querySelector('#pstat')?.textContent).toContain('有 2 項知識等你確認')
    await act(async () => { rows(m.host)[0].querySelector<HTMLElement>('a')!.click() })
    await m.waitFor(() => m.host.querySelector('#tdoc h1')?.textContent === '八角框架')
    await m.unmount()
  }, 30_000)

  it('shows the first eight and counts the rest, and the orb counts them all', async () => {
    serve(() => ({ candidates: Array.from({ length: 11 }, (_, i) => concept(`c${i}`, `概念${i}`)) }))
    const m = await mount()
    expect(rows(m.host).length).toBe(8)
    expect(m.host.querySelector('#v84r-today')?.textContent).toContain('還有 3 項。')
    expect(m.host.querySelector('#pstat')?.textContent).toContain('有 11 項知識等你確認')
    await m.unmount()
  }, 30_000)
})

describe('a proposal made after the page read its data (SAI-661)', () => {
  it.each([
    ['concept:t2', (host: HTMLElement) => host.querySelector('#tdoc h1')?.textContent === '新概念'],
    ['link:r2', (host: HTMLElement) => host.querySelector('#mapside h2')?.textContent === '定價模型 → 新概念'],
  ])('%s re-reads the data and opens the item', async (route, shown) => {
    let made = false
    const graph = { domains: [domain('d1', '定價')], placements: [placed('c1', 'd1'), placed('t2', 'd1')], links: [] }
    const c1 = { ...concept('c1', '定價模型'), payload: { id: 'concept.pricing', canonical_name: '定價模型' } }
    const t2 = { ...concept('t2', '新概念'), payload: { id: 'concept.new', canonical_name: '新概念' } }
    const reads = serve(() => ({ candidates: made ? [c1, t2, relation('r2', 'concept.pricing', 'concept.new')] : [c1], graph }))
    const m = await mount()
    const before = reads.universe
    made = true
    await m.deepLink(route)
    await m.waitFor(() => shown(m.host))
    expect(reads.universe).toBe(before + 1)
    await m.unmount()
  }, 30_000)
})

describe('a link decided elsewhere (SAI-661)', () => {
  it('a 409 on 拒絕這條連結 re-reads the map and shows the link as it is now, not an error', async () => {
    let decided = false
    const graph = { domains: [domain('d1', '定價')], placements: [placed('c1', 'd1'), placed('t2', 'd1')], links: [] }
    const c1 = { ...concept('c1', '定價模型'), payload: { id: 'concept.pricing', canonical_name: '定價模型' } }
    const t2 = { ...concept('t2', '新概念'), payload: { id: 'concept.new', canonical_name: '新概念' } }
    const r2 = relation('r2', 'concept.pricing', 'concept.new')
    const reads = serve(() => ({ candidates: [c1, t2, decided ? { ...r2, status: 'REJECTED' } : r2], graph }), () => {
      decided = true
      return { ok: false, status: 409, json: async () => ({ ok: false, error: 'already_decided', status: 'REJECTED' }) }
    })
    const m = await mount()
    await m.deepLink('link:r2')
    await m.waitFor(() => m.host.querySelector('#mapside [data-kreject]') !== null)
    const before = reads.universe
    await act(async () => { m.host.querySelector<HTMLButtonElement>('#mapside [data-kreject]')!.click() })
    await m.waitFor(() => reads.universe === before + 1 && m.host.querySelector('#map .clink[data-k="r2"]') === null)
    expect(m.host.querySelector('#mapside')?.textContent).not.toContain('沒有拒絕成功')
    await m.unmount()
  }, 30_000)
})

describe('a concept decided elsewhere that left the map (SAI-661)', () => {
  it('a 409 on 拒絕這個概念 opens its former 區域 and says it was decided elsewhere', async () => {
    let decided = false
    const graph = { domains: [domain('d1', '定價')], placements: [placed('c1', 'd1'), placed('t2', 'd1')], links: [] }
    const c1 = { ...concept('c1', '定價模型'), payload: { id: 'concept.pricing', canonical_name: '定價模型' } }
    const t2 = { ...concept('t2', '新概念'), payload: { id: 'concept.new', canonical_name: '新概念' } }
    const reads = serve(() => ({ candidates: [c1, decided ? { ...t2, status: 'REJECTED' } : t2], graph }), () => {
      decided = true
      return { ok: false, status: 409, json: async () => ({ ok: false, error: 'already_decided', status: 'REJECTED' }) }
    })
    const m = await mount()
    await m.deepLink('concept:t2')
    const reject = () => [...m.host.querySelectorAll<HTMLButtonElement>('[data-testid="v84-concept-decide"] button')].find((b) => b.textContent === '拒絕這個概念')
    await m.waitFor(() => reject() !== undefined)
    const before = reads.universe
    await act(async () => { reject()!.click() })
    await m.waitFor(() => reads.universe === before + 1 && m.host.querySelector('#stage')?.className === 'lv-district' && m.host.querySelector('#mapside h2')?.textContent === '定價')
    expect(document.body.textContent).toContain('這個概念已在別處決定，這裡已更新。')
    await m.unmount()
  }, 30_000)
})
