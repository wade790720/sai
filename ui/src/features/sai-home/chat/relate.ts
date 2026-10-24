import type { Citation } from '../../../lib/runtimeApi'

/** RUNTIME-ANSWER-THEN-RELATE-001: the "related to you" layer of one answer (metadata.relate). */
export type RelatedItem = Citation & { why?: string; supports?: string }
export type Relate = {
  question_type: 'PERSONAL' | 'WORLD'
  ran: boolean
  reason?: string | null
  related: RelatedItem[]
  none: boolean
  manual?: boolean
}

/** What the lower layer shows: the list, an empty line, the ask button, or nothing. */
export type RelateView = 'list' | 'empty' | 'ask' | 'hidden'

export function relateOf(raw: unknown): Relate | null {
  const r = raw as Partial<Relate> | null | undefined
  if (!r || (r.question_type !== 'PERSONAL' && r.question_type !== 'WORLD')) return null
  return { question_type: r.question_type, ran: Boolean(r.ran), reason: r.reason ?? null, none: r.none !== false,
           related: Array.isArray(r.related) ? r.related.filter((x) => x && x.cite_id) : [], manual: Boolean(r.manual) }
}

export function relateView(r: Relate): RelateView {
  if (r.related.length) return 'list'
  // Spec §6: PERSONAL says the data was not used; a WORLD answer shows only its top layer,
  // with the button when the Librarian did not run (§5: WORLD runs only on a strong hit or on request).
  if (r.question_type === 'PERSONAL' || r.manual) return 'empty'
  return r.ran ? 'hidden' : 'ask'
}
