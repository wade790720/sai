import { expect, it } from 'vitest'
import type { GrowthOutcome } from '../../../lib/runtimeApi'
import { currentOutcomes } from './model'

const o = (id: string, at: string, origin: GrowthOutcome['origin'], review_id: string | null = null): GrowthOutcome =>
  ({ id, run_id: origin === 'RUN' ? `run_${id}` : '', created_at: at, outcome_type: origin === 'RUN' ? 'SUCCESS' : 'REFLECTION', result: id, feedback: '', user_confirmed: true, origin, review_id })

it('keeps only the newest reflection per review and splits run outcomes out', () => {
  const { runs, reflections } = currentOutcomes([
    o('old', '2026-10-20T10:00:00+00:00', 'DAILY_REVIEW', 'drv_a'),
    o('run1', '2026-10-21T10:00:00+00:00', 'RUN'),
    o('new', '2026-10-22T10:00:00+00:00', 'DAILY_REVIEW', 'drv_a'),
    o('other', '2026-10-19T10:00:00+00:00', 'DAILY_REVIEW', 'drv_b'),
  ])
  expect(reflections.map((r) => r.id)).toEqual(['new', 'other'])
  expect(runs.map((r) => r.id)).toEqual(['run1'])
})

it('treats a reflection without a review id as its own entry', () => {
  const { reflections } = currentOutcomes([o('a', '2026-10-20', 'DAILY_REVIEW'), o('b', '2026-10-21', 'DAILY_REVIEW')])
  expect(reflections.map((r) => r.id)).toEqual(['b', 'a'])
})
