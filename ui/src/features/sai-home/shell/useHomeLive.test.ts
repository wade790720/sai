import { expect, it } from 'vitest'
import type { AdjustmentProposal, RuntimeEvent, SelfItemView } from '../../../lib/runtimeApi'
import { describeEvents, pendingProposals, splitProjects, splitSelf } from './useHomeLive'

const item = (id: string, origin: string, lifecycle: string, needs_reconfirmation = false): SelfItemView =>
  ({ id, category: 'PROJECT', title: id, content: '', origin, lifecycle, needs_reconfirmation })

it('keeps projects touched in the last 30 days; older ones fold away; no timestamp counts as touched', () => {
  const at = (id: string, updated_at?: string) => ({ ...item(id, 'DECLARED', 'CONFIRMED'), updated_at })
  const now = Date.parse('2026-10-24T12:00:00Z')
  const { active, stale } = splitProjects([at('new', '2026-10-20T00:00:00Z'), at('old', '2026-09-01T00:00:00Z'), at('edge', '2026-09-24T12:00:00Z'), at('none')], now)
  expect(active.map((s) => s.id)).toEqual(['new', 'edge', 'none'])
  expect(stale.map((s) => s.id)).toEqual(['old'])
})

it('shows declared and confirmed Self items; candidates and stale confirmations stay guesses', () => {
  const { settled, guesses } = splitSelf([
    item('declared', 'DECLARED', 'CONFIRMED'),
    item('confirmed', 'INFERRED', 'CONFIRMED'),
    item('stale', 'INFERRED', 'CONFIRMED', true),
    item('inferred', 'INFERRED', 'CANDIDATE'),
    item('extracted', 'DECLARED', 'CANDIDATE'),
    item('observed', 'INFERRED', 'OBSERVED'),
  ])
  expect(settled.map((s) => s.id)).toEqual(['declared', 'confirmed'])
  expect(guesses.map((s) => s.id)).toEqual(['stale', 'inferred', 'extracted', 'observed'])
})

const ev = (event_type: string, i: number, safe_metadata?: Record<string, unknown>): RuntimeEvent =>
  ({ event_id: `e${i}`, run_id: 'r', event_type, timestamp: `2026-10-24T10:0${i}:00Z`, source: 's', sequence: i, safe_metadata })

it('describes the real growth, highlight, daily and skill events, newest first, and drops the rest', () => {
  const out = describeEvents([
    ev('core.run.completed', 1),
    ev('growth.candidates.created', 2, { count: 3 }),
    ev('growth.domain.formed', 3, { count: 1 }),
    ev('highlight.saved', 4),
    ev('daily.plan.confirmed', 5),
    ev('daily.review.saved', 6),
    ev('skill.used', 7, { count: 'x' }),
    ev('model.request.started', 8),
  ])
  expect(out.map((e) => [e.key, e.part, e.count])).toEqual([
    ['activity.skillUsed', 'skills', undefined],
    ['activity.reviewed', 'experience', undefined],
    ['activity.planConfirmed', 'experience', undefined],
    ['activity.highlighted', 'knowledge', undefined],
    ['activity.domainFormed', 'knowledge', 1],
    ['activity.grew', 'knowledge', 3],
    ['activity.answered', 'sources', undefined],
  ])
})

it('counts only the proposals still waiting for the person', () => {
  const p = (status: string) => ({ status }) as AdjustmentProposal
  expect(pendingProposals([p('PROPOSED'), p('APPROVED'), p('PROPOSED'), p('REJECTED'), p('APPLIED')])).toBe(2)
  expect(pendingProposals([])).toBe(0)
})
