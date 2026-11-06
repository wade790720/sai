import type { Citation } from '../../../lib/runtimeApi'

/** The "related to you" layer of one answer (metadata.relate). */
export type RelatedItem = Citation & { why?: string; supports?: string }
export type Relate = {
  ran: boolean
  reason?: string | null
  related: RelatedItem[]
  none: boolean
}

/**
 * The layer of a message, or null when it has none. A row saved before the
 * PERSONAL / WORLD split was removed also carries question_type and manual;
 * both are ignored.
 */
export function relateOf(raw: unknown): Relate | null {
  const r = raw as Partial<Relate> | null | undefined
  if (!r || typeof r.ran !== 'boolean') return null
  return { ran: r.ran, reason: r.reason ?? null, none: r.none !== false,
           related: Array.isArray(r.related) ? r.related.filter((x) => x && x.cite_id) : [] }
}
