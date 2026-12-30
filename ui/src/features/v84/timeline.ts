import type { ChangeRow } from '../../lib/runtimeApi'

export interface TimelineItem {
  id: string
  at: string
  kind: string
  /** Shown beside the kind; null when there is none or the person should not see it again. */
  name: string | null
  /** An engine route, or null when no screen shows this change. `district:<id>` carries a domain id. */
  go: string | null
  /** A file the person called Personal: counted, and shown without its name or a link. */
  personal?: boolean
}

/** What the screen can resolve right now. Each lookup returns undefined for what it does not hold. */
export interface TimelineLookup {
  concept(id: string): { name: string; go: string | null } | undefined
  domain(id: string): { name: string; go: string } | undefined
  source(id: string): { name: string; go: string } | undefined
}

const REJECTED = new Set(['concept_rejected', 'domain_rejected'])
const CONCEPT = new Set(['concept_created', 'concept_accepted', 'concepts_merged'])
const DOMAIN = new Set(['domain_created', 'domain_accepted'])

function find(r: ChangeRow, look: TimelineLookup) {
  if (CONCEPT.has(r.kind)) return look.concept(r.subject_id)
  if (DOMAIN.has(r.kind)) return look.domain(r.subject_id)
  if (r.kind === 'source_imported' || r.kind === 'library_restructured') return look.source(r.subject_id)
  if (r.kind === 'source_activated') { const s = r.refs.map(look.source).find(Boolean); return s && { name: '', go: s.go } }
  if (r.kind === 'personal_context_changed') return { name: '', go: 'doc:self' }
}

/** A rejected proposal is never named again, not even by its earlier rows, so every row of that subject stays nameless and unlinked. */
export function resolveChanges(rows: readonly ChangeRow[], look: TimelineLookup): TimelineItem[] {
  const rejected = new Set(rows.filter((r) => REJECTED.has(r.kind)).map((r) => r.subject_id))
  return rows.map((r) => {
    const found = rejected.has(r.subject_id) ? undefined : find(r, look)
    const item = { id: r.id, at: r.at, kind: r.kind, name: found?.name || null, go: found?.go ?? null }
    return r.personal ? { ...item, name: null, go: null, personal: true } : item
  })
}
