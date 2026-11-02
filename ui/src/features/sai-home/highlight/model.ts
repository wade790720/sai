import { compareLabels } from '../../../i18n/collate'
import { RuntimeHttpError, type Excerpt } from '../../../lib/runtimeApi'

/** A concept the person can file a highlight under. `confirmed` false = still Sai's guess. */
export interface ConceptOption { id: string; label: string; confirmed: boolean; domainId?: string }
export interface DomainOption { id: string; label: string }

export type PickKind = 'unfiled' | 'sai' | 'match' | 'new'
/** `new` = the "+ New concept" row of one domain group (`domainId` unset: no domain). */
export interface PickRow { key: string; id: string | null; label: string; kind: PickKind; confirmed: boolean; group?: string; domainId?: string }

export const MATCH_MAX = 8

const norm = (s: string) => s.normalize('NFKC').toLowerCase().trim()

/**
 * The concept a saved highlight is filed under, as the runtime last named it.
 * Only for a concept not in the list: its lifecycle is unknown, so it is not called a guess.
 */
export const filedAs = (ex: Excerpt): ConceptOption | null =>
  ex.filing.concept_ref ? { id: ex.filing.concept_ref, label: ex.filing.label || ex.filing.concept_ref, confirmed: true } : null

/** 0 = label starts with the query, 1 = a word starts with it, 2 = it is inside, -1 = no match. */
function rank(label: string, q: string): number {
  const l = norm(label)
  if (l.startsWith(q)) return 0
  if (l.split(/[\s\-_/·.,()]+/).some((w) => w.startsWith(q))) return 1
  return l.includes(q) ? 2 : -1
}

/**
 * The rows of the File-under picker (KNOWLEDGE-FILE-PICKER): always "Unfiled"
 * first, Sai's suggestion when there is no query, then every domain as a
 * heading with its concepts under it and a "+ New concept" row, concepts with
 * no domain last. A query keeps up to MATCH_MAX matches (best match, then
 * confirmed, then shorter) in the domains they belong to; when nothing
 * matches, every domain is listed so the new concept can still be placed.
 */
export function pickerRows({ concepts, domains, suggestion, query }: {
  concepts: ConceptOption[]
  domains: DomainOption[]
  suggestion: ConceptOption | null
  query: string
}): PickRow[] {
  const rows: PickRow[] = [{ key: 'unfiled', id: null, label: '', kind: 'unfiled', confirmed: true }]
  const q = norm(query)
  if (!q && suggestion) rows.push({ key: `sai:${suggestion.id}`, id: suggestion.id, label: suggestion.label, kind: 'sai', confirmed: suggestion.confirmed })
  const shown = q
    ? concepts
        .map((c) => ({ c, r: rank(c.label, q) }))
        .filter((x) => x.r >= 0)
        .sort((a, b) => a.r - b.r || Number(b.c.confirmed) - Number(a.c.confirmed) || a.c.label.length - b.c.label.length || compareLabels(a.c.label, b.c.label))
        .slice(0, MATCH_MAX)
        .map((x) => x.c)
    : [...concepts].sort((a, b) => compareLabels(a.label, b.label))
  const known = new Set(domains.map((d) => d.id))
  const groups: { id?: string; label?: string; items: ConceptOption[] }[] = [
    ...[...domains].sort((a, b) => compareLabels(a.label, b.label)).map((d) => ({ id: d.id, label: d.label, items: shown.filter((c) => c.domainId === d.id) })),
    { items: shown.filter((c) => !c.domainId || !known.has(c.domainId)) },
  ]
  for (const g of q && shown.length ? groups.filter((x) => x.items.length) : groups) {
    for (const c of g.items) rows.push({ key: `match:${c.id}`, id: c.id, label: c.label, kind: 'match', confirmed: c.confirmed, group: g.label, domainId: g.id })
    rows.push({ key: `new:${g.id ?? ''}`, id: null, label: '', kind: 'new', confirmed: true, group: g.label, domainId: g.id })
  }
  return rows
}

/**
 * Which saiHighlight string explains a failed highlight save. A 404 with the
 * generic code means this runtime has no highlight route (an older Sai);
 * no HTTP answer at all means Sai is not reachable.
 */
export function saveErrorKey(err: unknown): string {
  if (!(err instanceof RuntimeHttpError)) return 'error.unreachable'
  const { status, code } = err
  if (status === 404 && (!code || code === 'not_found')) return 'error.updateSai'
  if (status === 409) return 'error.conflict'
  if (status >= 500) return 'error.save'
  switch (code) {
    case 'quote_not_in_message':
    case 'quote_not_in_transcript':
      return 'error.refused'
    case 'thread_not_found':
    case 'message_not_found':
    case 'transcript_not_found':
      return 'error.sourceGone'
    case 'quote_required':
    case 'quote_too_long':
    case 'note_too_long':
    case 'note_must_be_text':
    case 'unknown_concept':
    case 'message_role_not_supported':
    case 'invalid_link_ids':
    case 'link_not_found':
      return `error.code.${code}`
    default:
      // invalid_intent, anchor_*, invalid_* and any new code: the request itself was malformed.
      return 'error.invalid'
  }
}

/**
 * Calls `reload` each time the person comes back to this tab. Highlights saved from the browser
 * extension land while Sai sits in the background; without this the map keeps the list it loaded first.
 * Returns the cleanup.
 */
export function onPageReturn(reload: () => void, doc: Document = document): () => void {
  const handler = () => { if (doc.visibilityState === 'visible') reload() }
  doc.addEventListener('visibilitychange', handler)
  return () => doc.removeEventListener('visibilitychange', handler)
}
