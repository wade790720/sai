import type { GrowthOutcome } from '../../../lib/runtimeApi'

export type Feedback = 'useful' | 'notUseful' | null

/** Only the person's own confirmed ACCEPTED / REJECTED counts as their answer to "Useful?". */
export function feedbackOf(o: Pick<GrowthOutcome, 'outcome_type' | 'user_confirmed'> | null): Feedback {
  if (!o || !o.user_confirmed) return null
  return o.outcome_type === 'ACCEPTED' ? 'useful' : o.outcome_type === 'REJECTED' ? 'notUseful' : null
}
