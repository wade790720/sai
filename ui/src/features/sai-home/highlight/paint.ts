import type { ExcerptIntent } from '../../../lib/runtimeApi'

// Marks are painted with the CSS Custom Highlight API: no DOM is inserted into
// rendered Markdown, so React's own tree is never touched. One registry per
// intent, because a ::highlight() rule cannot read a per-range colour.
// Insight keeps the plain `sai-hl` name: it is the base amber.
export const MARK = { INSIGHT: 'sai-hl', DISAGREE: 'sai-hl-disagree', QUESTION: 'sai-hl-question', APPLY: 'sai-hl-apply' } as const satisfies Record<ExcerptIntent, string>
export type HlName = (typeof MARK)[ExcerptIntent] | 'sai-hl-pending' | 'sai-hl-flash'
export function paint(name: HlName, ranges: Range[]) {
  if (typeof CSS === 'undefined' || !('highlights' in CSS)) return
  if (!ranges.length) return void CSS.highlights.delete(name)
  const h = new Highlight(...ranges)
  // The new selection and the "open at source" flash draw over the saved marks.
  if (name === 'sai-hl-pending' || name === 'sai-hl-flash') h.priority = 1
  CSS.highlights.set(name, h)
}
export const paintMarks = (byName: Map<HlName, Range[]>) => Object.values(MARK).forEach((n) => paint(n, byName.get(n) ?? []))
