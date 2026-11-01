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

/** What the lower layer shows: the list, an empty line, an error, the ask button, or nothing. */
export type RelateView = 'list' | 'empty' | 'error' | 'ask' | 'hidden'

export function relateOf(raw: unknown): Relate | null {
  const r = raw as Partial<Relate> | null | undefined
  if (!r || (r.question_type !== 'PERSONAL' && r.question_type !== 'WORLD')) return null
  return { question_type: r.question_type, ran: Boolean(r.ran), reason: r.reason ?? null, none: r.none !== false,
           related: Array.isArray(r.related) ? r.related.filter((x) => x && x.cite_id) : [], manual: Boolean(r.manual) }
}

export function relateView(r: Relate): RelateView {
  if (r.related.length) return 'list'
  // V1-5-FIX-003: an automatic run with no result stays hidden, so it cannot
  // contradict the highlights line. A manual run says what the Librarian did.
  // A WORLD answer that already cites library sources does not offer the second layer.
  if (!r.manual) {
    return r.question_type === 'WORLD' && !r.ran && r.reason !== 'world_already_cited' ? 'ask' : 'hidden'
  }
  // An empty catalogue is an answer (nothing to compare), not a failure: retrying does not help.
  return r.reason && r.reason !== 'empty_catalogue' ? 'error' : 'empty'
}
