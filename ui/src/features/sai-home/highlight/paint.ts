import type { ExcerptIntent } from '../../../lib/runtimeApi'

// One highlight name per intent: a ::highlight() rule styles every range of a name alike.
export const MARK = { INSIGHT: 'sai-hl', DISAGREE: 'sai-hl-disagree', QUESTION: 'sai-hl-question', APPLY: 'sai-hl-apply' } as const satisfies Record<ExcerptIntent, string>
export type HlName = (typeof MARK)[ExcerptIntent] | 'sai-hl-pending' | 'sai-hl-flash'
export function paint(name: HlName, ranges: Range[]) {
  if (typeof CSS === 'undefined' || !('highlights' in CSS)) return
  if (!ranges.length) return void CSS.highlights.delete(name)
  const h = new Highlight(...ranges)
  if (name === 'sai-hl-pending' || name === 'sai-hl-flash') h.priority = 1
  CSS.highlights.set(name, h)
}
export const paintMarks = (byName: Map<HlName, Range[]>) => Object.values(MARK).forEach((n) => paint(n, byName.get(n) ?? []))
