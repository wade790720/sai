import { RuntimeHttpError, type Excerpt } from '../../../lib/runtimeApi'

/** A concept the person can file a highlight under. `confirmed` false = still Sai's guess. */
export interface ConceptOption { id: string; label: string; confirmed: boolean; domain?: string }

export type PickKind = 'unfiled' | 'sai' | 'recent' | 'match'
export interface PickRow { key: string; id: string | null; label: string; kind: PickKind; confirmed: boolean; group?: string }

export const RECENT_MAX = 5
export const MATCH_MAX = 8

const norm = (s: string) => s.normalize('NFKC').toLowerCase().trim()

/** The concepts of the person's newest highlights, newest first, each once. */
export function recentConcepts(items: Excerpt[], concepts: ConceptOption[], max = RECENT_MAX): ConceptOption[] {
  const byId = new Map(concepts.map((c) => [c.id, c]))
  const out: ConceptOption[] = []
  const seen = new Set<string>()
  for (const ex of [...items].sort((a, b) => b.created_at.localeCompare(a.created_at))) {
    const id = ex.filing.concept_ref
    if (!id || seen.has(id)) continue
    seen.add(id)
    out.push(byId.get(id) ?? filedAs(ex)!)
    if (out.length >= max) break
  }
  return out
}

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
 * The rows of the File-under picker. Always "Unfiled" first. With no query:
 * Sai's suggestion, then recently used. With a query: up to MATCH_MAX matches
 * by label (best match, then confirmed, then shorter), grouped by domain; unknown domain last.
 */
export function pickerRows({ concepts, suggestion, recent, query }: {
  concepts: ConceptOption[]
  suggestion: ConceptOption | null
  recent: ConceptOption[]
  query: string
}): PickRow[] {
  const rows: PickRow[] = [{ key: 'unfiled', id: null, label: '', kind: 'unfiled', confirmed: true }]
  const q = norm(query)
  if (!q) {
    if (suggestion) rows.push({ key: `sai:${suggestion.id}`, id: suggestion.id, label: suggestion.label, kind: 'sai', confirmed: suggestion.confirmed })
    for (const c of recent) {
      if (c.id !== suggestion?.id) rows.push({ key: `recent:${c.id}`, id: c.id, label: c.label, kind: 'recent', confirmed: c.confirmed })
    }
    return rows
  }
  const top = concepts
    .map((c) => ({ c, r: rank(c.label, q) }))
    .filter((x) => x.r >= 0)
    .sort((a, b) => a.r - b.r || Number(b.c.confirmed) - Number(a.c.confirmed) || a.c.label.length - b.c.label.length || a.c.label.localeCompare(b.c.label))
    .slice(0, MATCH_MAX)
    .map((x) => x.c)
  // Domains in the order their best match appears; concepts with no known domain at the end.
  const order = [...new Set(top.map((c) => c.domain ?? ''))].sort((a, b) => Number(a === '') - Number(b === ''))
  for (const d of order) {
    for (const c of top.filter((x) => (x.domain ?? '') === d)) {
      rows.push({ key: `match:${c.id}`, id: c.id, label: c.label, kind: 'match', confirmed: c.confirmed, group: d || undefined })
    }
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
