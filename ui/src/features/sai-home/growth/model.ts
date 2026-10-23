import type { GrowthOutcome } from '../../../lib/runtimeApi'

/**
 * Outcomes as they stand now, newest first. Changing a review's learned
 * sentence appends a new REFLECTION outcome for the same review (daily.py
 * save_review), so only the newest one per review is current.
 */
export function currentOutcomes(outcomes: GrowthOutcome[]): { runs: GrowthOutcome[]; reflections: GrowthOutcome[] } {
  const sorted = [...outcomes].sort((a, b) => b.created_at.localeCompare(a.created_at))
  const seen = new Set<string>()
  const reflections = sorted.filter((o) => {
    if (o.origin !== 'DAILY_REVIEW') return false
    const key = o.review_id ?? o.id
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  return { runs: sorted.filter((o) => o.origin !== 'DAILY_REVIEW'), reflections }
}
