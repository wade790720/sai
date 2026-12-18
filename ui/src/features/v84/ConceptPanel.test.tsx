/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../i18n'
import type { Excerpt, KnowledgeCandidate, PersonalWorldGraph } from '../../lib/runtimeApi'
import { buildKnowledgeIndex } from '../sai-home/knowledge/model'

const inspect = vi.fn()
let highlights: Excerpt[] = []
vi.mock('../../lib/runtimeApi', () => ({
  runtimeAttachPlacement: vi.fn(async () => ({})),
  runtimeDetachPlacement: vi.fn(async () => ({})),
  runtimeKnowledgeMerge: vi.fn(async () => ({ keep: 'b', drop: ['a'], citation_count: 0 })),
  runtimeConfirmCandidate: vi.fn(async () => ({})),
  runtimeRejectCandidate: vi.fn(async () => ({})),
}))
vi.mock('../sai-home/highlight/useHighlights', () => ({
  useHighlights: () => ({ items: highlights, loaded: true, inspect, reloadConcepts: vi.fn(async () => undefined) }),
}))

import { runtimeAttachPlacement, runtimeConfirmCandidate, runtimeDetachPlacement, runtimeKnowledgeMerge, runtimeRejectCandidate } from '../../lib/runtimeApi'
import { ConceptPanel } from './ConceptPanel'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const concept = (id: string, title: string): KnowledgeCandidate =>
  ({ id, kind: 'CONCEPT', status: 'CANDIDATE', title, created_at: '2026-10-01T00:00:00Z', payload: { id: `concept.${id}` } })
const domain = (id: string, label: string) =>
  ({ id, label, lifecycle: 'CANDIDATE', observation_count: 1, explicit_user_named: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const placement = (knowledge_ref: string, domain_ref: string) =>
  ({ id: `p.${knowledge_ref}.${domain_ref}`, knowledge_ref, domain_ref, lifecycle: 'CANDIDATE', observation_count: 1, explicit: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const index = (domains: ReturnType<typeof domain>[], placements: ReturnType<typeof placement>[], concepts = [concept('a', '定價'), concept('b', '訂價策略')]) =>
  buildKnowledgeIndex({ universe: { candidates: concepts }, graph: { domains, placements } as unknown as Pick<PersonalWorldGraph, 'domains' | 'placements'>, highlights: [], unplacedLabel: '未歸屬' })
const canon = new Map([['a', 'a'], ['concept.a', 'a'], ['b', 'b'], ['concept.b', 'b']])

let host: HTMLDivElement
let root: Root
const onChanged = vi.fn()
const onHold = vi.fn()
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const text = () => document.body.textContent ?? ''
const button = (name: string) => [...document.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === name || b.getAttribute('aria-label') === name)
async function render(ix: ReturnType<typeof index>, cid = 'a') {
  host = document.createElement('div')
  host.className = 'v84r v84-workspace'
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root.render(<ConceptPanel cid={cid} ix={ix} canon={canon} notice={null} onChanged={onChanged} onHold={onHold} />) })
}
async function pick(name: string, label: string) {
  const trigger = document.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!
  await act(async () => { trigger.click() })
  const row = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent?.includes(label))!
  await act(async () => { row.click() })
  await flush()
}

beforeEach(async () => {
  await setAppLocale('zh-TW')
  highlights = []
  vi.clearAllMocks()
})
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = '' })

describe('區域 on the concept page', () => {
  it('adds the concept to another 區域 with the same runtime call, then re-reads the map on this concept', async () => {
    await render(index([domain('d1', '商業'), domain('d2', '人')], [placement('a', 'd1')]))
    expect(text()).toContain('商業')
    await pick('加入其他區域', '人')
    expect(runtimeAttachPlacement).toHaveBeenCalledWith('a', 'd2')
    expect(onChanged).toHaveBeenCalledWith('a', '已加入「人」。')
    expect(document.querySelector('[data-testid="v84-concept-updating"]')?.textContent).toBe('正在更新星圖…')
    expect(document.querySelector('[data-testid="v84-concept-done"]')).toBeNull()
    expect(onHold).toHaveBeenLastCalledWith(false)
  })

  it('removing the last 區域 says the concept is now 未歸屬', async () => {
    await render(index([domain('d1', '商業'), domain('d2', '人')], [placement('a', 'd1')]))
    await act(async () => { button('從「商業」移出')!.click() })
    await flush()
    expect(runtimeDetachPlacement).toHaveBeenCalledWith('p.a.d1', expect.any(String))
    expect(onChanged).toHaveBeenCalledWith('a', '已從「商業」移出。這個概念現在是未歸屬。')
  })

  it('a failed change says so and does not re-read', async () => {
    vi.mocked(runtimeAttachPlacement).mockRejectedValueOnce(new Error('503'))
    await render(index([domain('d1', '商業'), domain('d2', '人')], [placement('a', 'd1')]))
    await pick('加入其他區域', '人')
    expect(document.querySelector('[role="alert"]')?.textContent).toBe('區域沒有改到。請再試一次。')
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('with one 區域 that already holds it, there is nothing to add; an unplaced concept says 未歸屬', async () => {
    await render(index([domain('d1', '商業')], [placement('a', 'd1')], [concept('a', '定價')]))
    expect(document.querySelector('[data-testid="v84-concept-no-target"]')?.textContent).toBe('沒有其他區域可以加入。')
    expect(text()).toContain('沒有其他概念可以合併。')
    act(() => root.unmount()); host.remove()
    await render(index([domain('d1', '商業')], []))
    expect(document.querySelector('[data-testid="v84-concept-unplaced"]')).not.toBeNull()
  })

  it("a concept with no placement lists its sources' 區域 with nothing to remove, and adding it elsewhere says it leaves them (SAI-554)", async () => {
    const domains = [domain('d1', '商業'), domain('d2', '人'), domain('d3', '法律')]
    const at = (placements: ReturnType<typeof placement>[], derived: string[]) => buildKnowledgeIndex({ universe: { candidates: [concept('a', '定價')] },
      graph: { domains, placements, knowledge_nodes: [{ id: 'a', derived_region_ids: derived }] } as unknown as PersonalWorldGraph, highlights: [], unplacedLabel: '未歸屬' })
    const rows = () => [...document.querySelectorAll('[data-testid="v84-concept-regions"] li')].map((li) => li.textContent)
    await render(at([], ['d1', 'd2']))
    expect(rows()).toEqual(['商業它的來源在這裡', '人它的來源在這裡'])
    expect(document.querySelector('[data-testid="v84-concept-unplaced"]')).toBeNull()
    expect(button('移出')).toBeUndefined()
    await act(async () => { document.querySelector<HTMLButtonElement>('button[aria-label="加入其他區域"]')!.click() })
    expect([...document.querySelectorAll('[role="option"]')].map((o) => o.textContent)).toEqual(['商業', '人', '法律'])
    await act(async () => { [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent === '法律')!.click() })
    await flush()
    expect(runtimeAttachPlacement).toHaveBeenCalledWith('a', 'd3')
    expect(onChanged).toHaveBeenCalledWith('a', '已加入「法律」。它不再依來源顯示在「商業」、「人」。')
    act(() => root.unmount()); host.remove()
    await render(at([placement('a', 'd3')], []))
    expect(rows()).toEqual(['法律移出'])
  })

  it('picking a 區域 the concept shows in through its sources makes it its own in one step (SAI-558)', async () => {
    const domains = [domain('d1', '商業'), domain('d2', '人')]
    const at = (derived: string[]) => buildKnowledgeIndex({ universe: { candidates: [concept('a', '定價')] },
      graph: { domains, placements: [], knowledge_nodes: [{ id: 'a', derived_region_ids: derived }] } as unknown as PersonalWorldGraph, highlights: [], unplacedLabel: '未歸屬' })
    await render(at(['d1', 'd2']))
    await pick('加入其他區域', '商業')
    expect(runtimeAttachPlacement).toHaveBeenCalledWith('a', 'd1')
    expect(onChanged).toHaveBeenCalledWith('a', '「商業」現在是它自己的區域。它不再依來源顯示在「人」。')
    act(() => root.unmount()); host.remove()
    vi.clearAllMocks()
    await render(at(['d1']))
    await pick('加入其他區域', '商業')
    expect(runtimeAttachPlacement).toHaveBeenCalledWith('a', 'd1')
    expect(onChanged).toHaveBeenCalledWith('a', '「商業」現在是它自己的區域。')
  })
})

describe('確認 and 拒絕 on the concept page (SAI-661)', () => {
  const decide = () => [...document.querySelectorAll('[data-testid="v84-concept-decide"] button')].map((b) => b.textContent)

  it('confirms the wording shown, then re-reads the map on this concept', async () => {
    const ix = index([domain('d1', '商業')], [placement('a', 'd1')])
    ix.concept.get('a')!.revision = 3
    await render(ix)
    expect(decide()).toEqual(['確認這個概念', '拒絕這個概念'])
    await act(async () => { button('確認這個概念')!.click() })
    await flush()
    expect(runtimeConfirmCandidate).toHaveBeenCalledWith('a', 3)
    expect(onChanged).toHaveBeenCalledWith('a', '已確認「定價」。')
  })

  it('rejects, then opens the 區域 it was in, since the concept leaves the map', async () => {
    await render(index([domain('d1', '商業')], [placement('a', 'd1')]))
    await act(async () => { button('拒絕這個概念')!.click() })
    await flush()
    expect(runtimeRejectCandidate).toHaveBeenCalledWith('a', expect.any(String))
    expect(onChanged).toHaveBeenCalledWith('a', '已拒絕「定價」。', 'district:d1')
  })

  it('a confirm on wording changed elsewhere re-reads and says so; another failure says so and re-reads nothing', async () => {
    vi.mocked(runtimeConfirmCandidate).mockRejectedValueOnce(Object.assign(new Error('409'), { status: 409 }))
    await render(index([domain('d1', '商業')], [placement('a', 'd1')]))
    await act(async () => { button('確認這個概念')!.click() })
    await flush()
    expect(onChanged).toHaveBeenCalledWith('a', '這個概念剛在別處改過，這裡已更新。請再決定一次。')
    act(() => root.unmount()); host.remove()
    vi.clearAllMocks()
    vi.mocked(runtimeRejectCandidate).mockRejectedValueOnce(new Error('503'))
    await render(index([domain('d1', '商業')], [placement('a', 'd1')]))
    await act(async () => { button('拒絕這個概念')!.click() })
    await flush()
    expect(document.querySelector('[data-testid="v84-concept-decide"] [role="alert"]')?.textContent).toBe('沒有完成。請再試一次。')
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('a reject on a concept already decided elsewhere re-reads and says so, opening its 區域 if it left the map', async () => {
    vi.mocked(runtimeRejectCandidate).mockRejectedValueOnce(Object.assign(new Error('409'), { status: 409, code: 'already_decided' }))
    await render(index([domain('d1', '商業')], [placement('a', 'd1')]))
    await act(async () => { button('拒絕這個概念')!.click() })
    await flush()
    expect(onChanged).toHaveBeenCalledWith('a', '這個概念已在別處決定，這裡已更新。', 'district:d1')
    expect(document.querySelector('[data-testid="v84-concept-decide"] [role="alert"]')).toBeNull()
  })

  it('a confirmed concept has neither button', async () => {
    await render(index([domain('d1', '商業')], [placement('a', 'd1')], [{ ...concept('a', '定價'), status: 'CONFIRMED' }, concept('b', '訂價策略')]))
    expect(document.querySelector('[data-testid="v84-concept-decide"]')).toBeNull()
  })
})

describe('merge on the concept page', () => {
  it('asks first, says which concept stays, then keeps the picked one and opens it', async () => {
    await render(index([domain('d1', '商業')], [placement('a', 'd1'), placement('b', 'd1')]))
    await pick('合併到…', '訂價策略')
    expect(runtimeKnowledgeMerge).not.toHaveBeenCalled()
    const dialog = document.querySelector('[data-testid="v84-concept-merge-dialog"]')!
    expect(dialog.textContent).toContain('「定價」會併入「訂價策略」。')
    expect(dialog.textContent).toContain('留下的是「訂價策略」。')
    expect(onHold).toHaveBeenLastCalledWith(true)
    await act(async () => { document.querySelector<HTMLButtonElement>('[data-testid="v84-concept-merge-confirm"]')!.click() })
    await flush()
    expect(runtimeKnowledgeMerge).toHaveBeenCalledWith('b', ['a'])
    expect(onChanged).toHaveBeenCalledWith('b', '已併入「訂價策略」。')
    expect(document.querySelector('[data-testid="v84-concept-merge-dialog"]')).toBeNull()
  })

  it('a failed merge stays in the dialog with the reason', async () => {
    vi.mocked(runtimeKnowledgeMerge).mockRejectedValueOnce(new Error('409'))
    await render(index([domain('d1', '商業')], [placement('a', 'd1'), placement('b', 'd1')]))
    await pick('合併到…', '訂價策略')
    await act(async () => { document.querySelector<HTMLButtonElement>('[data-testid="v84-concept-merge-confirm"]')!.click() })
    await flush()
    expect(document.querySelector('[data-testid="v84-concept-merge-dialog"] [role="alert"]')?.textContent).toBe('合併沒有完成。請再試一次。')
    expect(onChanged).not.toHaveBeenCalled()
  })
})

describe('highlights on the concept page', () => {
  it("lists the concept's highlights, and a row opens it", async () => {
    highlights = [
      { id: 'h1', quote: '先定價再談折扣', created_at: '2026-11-01T00:00:00Z', filing: { concept_ref: 'concept.a', status: null, origin: null } },
      { id: 'h2', quote: '別的', created_at: '2026-11-01T00:00:00Z', filing: { concept_ref: 'b', status: null, origin: null } },
    ] as unknown as Excerpt[]
    await render(index([domain('d1', '商業')], [placement('a', 'd1')]))
    const rows = document.querySelectorAll('[data-testid="v84-concept-highlights"] li')
    expect(rows.length).toBe(1)
    expect(rows[0].textContent).toContain('先定價再談折扣')
    await act(async () => { rows[0].querySelector('button')!.click() })
    expect(inspect).toHaveBeenCalledWith('h1')
  })

  it('says so when the concept has none', async () => {
    await render(index([domain('d1', '商業')], [placement('a', 'd1')]))
    expect(document.querySelector('[data-testid="v84-concept-no-highlights"]')?.textContent).toBe('這個概念還沒有重點。')
  })
})
