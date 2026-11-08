/**
 * Library catalog (KNOWLEDGE-LIBRARY-002). Pure: the runtime stays in runtimeApi.
 *
 * A shelf is domain, then topic, then the source. A topic label may contain
 * slashes (`a/b/c` is one topic). The catalog the person sees is those two levels.
 */

export interface LibraryTopic {
  topic: string
  count: number
  /** Johnny.Decimal-style code (21), once the Owner accepted a shelf there. */
  code?: number | null
  /** The claim store's topic id; null while the topic has no claim yet (ADR-112). */
  topic_id?: string | null
}

export interface LibraryDomain {
  domain: string
  code?: number | null
  count: number
  topics: LibraryTopic[]
  /** Sources directly under the domain, without a topic (Owner 2026-10-28). */
  direct_sources?: { id: string; title: string; code?: string | null }[]
}

export interface LibraryTree {
  domains: LibraryDomain[]
}

export interface LibrarySource {
  id: string
  /** The display name: the Owner-approved one, else the source's own title. */
  title: string
  original_title?: string
  code?: string | null
  source_kind: string | null
  imported_at: string | null
  active: boolean
  citation_count: number
  domain: string
  topic: string
  /** The keys a Knowledge object cites this source by: its id, and for an upload its folder key. */
  refs?: string[]
}

export interface LibraryGrown {
  id: string
  title: string
  kind: string
  status: string
  /** A relation candidate: two names and a type, shown as a sentence. */
  relation?: { from: string; to: string; type: string }
}

/** Owner 2026-10-28: a relation reads as words, not as "concept.x RELATED_TO concept.y". */
export function grownLabel(item: LibraryGrown, t: (key: string, options?: Record<string, unknown>) => string): string {
  if (!item.relation) return item.title
  const { from, to, type } = item.relation
  return t(`library.relation.${type}`, { from, to, defaultValue: t('library.relation.RELATED_TO', { from, to }) })
}

export interface LibraryFigure {
  src: string | null
  path: string | null
}

export interface LibraryRevision {
  id: string
  revision: number
  content_hash: string | null
  imported_at: string | null
  /** The version this page shows. */
  current: boolean
  restored_from?: string
}

export interface LibraryPage {
  id: string
  title: string
  original_title?: string
  code?: string | null
  /** Another source with the same bytes: the two count as one source. */
  same_bytes_as?: string | null
  /** LIB-IDEAL-002: every version of this source, oldest first; empty when there is one. */
  revisions?: LibraryRevision[]
  /** This version has the bytes of that older version again (a restore). */
  restored_from?: string | null
  /** Other files with the same bytes; this source is their first copy. */
  same_content?: { id: string; title: string; path: string }[]
  source_kind: string | null
  summary: string
  /** `file`: the uploaded bytes are stored, so the page can open them (GET .../original). */
  original: { uri: string | null; location: 'WEB' | 'LOCAL_FILE' | null; file?: boolean; inline?: boolean }
  concepts: LibraryGrown[]
  candidates: LibraryGrown[]
  citation_count: number
  figures: LibraryFigure[]
  domain: string | null
  topic: string | null
  by: string | null
  active: boolean
  imported_at: string | null
  aliases?: string[]
}

export interface ShelfChoice {
  domain: string
  topic: string
}

/** The shelf Sai uses when a source has no domain placement. The label is data, not a translation. */
export const UNCLASSIFIED = '未分類'

/** The catalog is two levels. A slash inside a topic stays inside that one row. */
export function catalogLevels(tree: LibraryTree): { domain: string; topic: string }[] {
  const rows: { domain: string; topic: string }[] = []
  for (const domain of tree.domains) {
    for (const topic of domain.topics) rows.push({ domain: domain.domain, topic: topic.topic })
  }
  return rows
}

/** Domain, then topic, then the source. Null when that shelf is not in the tree. */
export function stepsToSource(tree: LibraryTree, source: { domain: string; topic: string; id: string }): string[] | null {
  const domain = tree.domains.find((item) => item.domain === source.domain)
  const topic = domain?.topics.find((item) => item.topic === source.topic)
  if (!domain || !topic) return null
  return [domain.domain, topic.topic, source.id]
}

export function toggleCollapsed(closed: ReadonlySet<string>, domain: string): Set<string> {
  const next = new Set(closed)
  if (next.has(domain)) next.delete(domain)
  else next.add(domain)
  return next
}

export function shelfDomains(tree: LibraryTree): string[] {
  return tree.domains.map((domain) => domain.domain)
}

export function shelfTopics(tree: LibraryTree, domain: string): string[] {
  const found = tree.domains.find((item) => item.domain === domain)
  return found ? found.topics.map((topic) => topic.topic) : []
}

/** A move needs a domain; an empty topic means directly under the domain (Owner 2026-10-28). It has to be a different shelf. */
export function shelfMove(
  current: { domain: string | null; topic: string | null },
  next: { domain: string; topic: string },
): ShelfChoice | null {
  const domain = next.domain.trim()
  const topic = next.topic.trim()
  if (!domain) return null
  if (domain === (current.domain ?? '') && topic === (current.topic ?? '')) return null
  return { domain, topic }
}

/** The other sources on this source's shelf. */
export function sameTopicOthers(
  sources: readonly LibrarySource[],
  page: { id: string; domain: string | null; topic: string | null },
): LibrarySource[] {
  if (!page.domain || !page.topic) return []
  return sources.filter((source) => source.id !== page.id && source.domain === page.domain && source.topic === page.topic)
}

export function searchQuery(raw: string): string {
  return raw.trim()
}

/** The calendar day of an ISO timestamp, or nothing when it is not one. */
export function importedDay(iso: string | null): string {
  if (!iso) return ''
  const day = iso.slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : ''
}

/** LIBRARY-EVIDENCE-001. What a local quote check found; never "verified true". */
export type EvidenceLabel = 'SUPPORTED' | 'INFERRED' | 'INSUFFICIENT'

export interface EvidenceCheck {
  source_id: string
  quote: string | null
  ok: boolean
  reason: string | null
  /** LIB-IDEAL-002: where a passing quote is, in that source version. page is set for a PDF only. */
  segment_id?: string | null
  page?: number | null
}

/** "第 2 頁 · 段 3"-style locator text; empty when the check has no locator. */
export function quoteLocator(check: Pick<EvidenceCheck, 'segment_id' | 'page'>, t: (key: string, options?: Record<string, unknown>) => string): string {
  const parts: string[] = []
  if (check.page) parts.push(t('library.locator.page', { page: check.page }))
  const ordinal = Number((check.segment_id ?? '').replace(/^segment\./, ''))
  if (ordinal > 0) parts.push(t('library.locator.segment', { segment: ordinal }))
  return parts.join(' · ')
}

export interface SentenceEvidence {
  label: EvidenceLabel
  kind: 'stated' | 'inferred'
  basis: string
  checks: EvidenceCheck[]
}

export interface EssenceConflict {
  about: string
  status: 'CONFLICTED' | 'UNCONFIRMED'
  basis: string
  sides: (EvidenceCheck & { position: string })[]
}

/** The check's English reason as a translation key under library.evidence.reason. */
export function reasonKey(reason: string | null): string {
  const text = (reason ?? '').toLowerCase()
  if (!text) return 'other'
  if (text.includes('no supporting quote given')) return 'noQuote'
  if (text.includes('no usable supporting quote')) return 'tooShort'
  if (text.includes('is not in')) return 'notInSource'
  if (text.includes('figures not in')) return 'figures'
  if (text.includes('framed')) return 'framed'
  return 'other'
}

/** LIBRARY-JOBS-001. A job as the runtime shows it (the model's raw answer is not sent). */
export interface LibraryJob {
  id: string
  state: 'PENDING' | 'RUNNING' | 'WAITING_APPROVAL' | 'SUCCEEDED' | 'PARTIAL' | 'FAILED' | 'CANCELLED'
  reason: string | null
  grant_id: string
  phases: Record<string, { status: string; attempts: number; error: string | null }>
  provider_call: { status: string; provider: string; model: string }
  result: { proposals: number; counts?: Record<string, number> } | null
}

export const JOB_PHASES = ['catalogue', 'provider_call', 'write_proposals'] as const

/** A job that is still moving: the screen polls it. */
export function jobActive(job: Pick<LibraryJob, 'state'> | null): boolean {
  return job !== null && (job.state === 'PENDING' || job.state === 'RUNNING')
}

/** The phase a running job is in, for the progress line. */
export function jobPhase(job: Pick<LibraryJob, 'phases'>): string {
  return JOB_PHASES.find((name) => job.phases[name]?.status !== 'SUCCEEDED') ?? 'write_proposals'
}

const JOB_REASONS = ['grant_revoked', 'grant_expired', 'calls_used_up', 'sources_changed', 'provider_unavailable',
  'egress_host_changed', 'token_budget', 'cost_budget', 'provider_error', 'provider_mismatch', 'not_json',
  'write_failed', 'cancelled', 'model_chain_used_up']

/** The job's reason as a translation key under library.job.reason. */
export function jobReasonKey(job: Pick<LibraryJob, 'reason' | 'provider_call'>): string {
  if (job.provider_call?.status === 'ambiguous') return 'ambiguous'
  const reason = job.reason ?? ''
  return JOB_REASONS.find((key) => reason === key || reason.startsWith(`${key}:`)) ?? 'other'
}

const PROVIDER_ERRORS = ['BILLING_REQUIRED', 'AUTH_FAILED', 'QUOTA_EXHAUSTED', 'RATE_LIMITED', 'INVALID_MODEL',
  'TIMEOUT', 'NETWORK', 'PROVIDER_ERROR', 'MALFORMED', 'NOT_CONFIGURED']

/** The provider's error code as a translation key under library.job.errorCode. */
export function providerErrorKey(code: string | null): string {
  return code && PROVIDER_ERRORS.includes(code) ? code : 'UNKNOWN'
}

/** Retry is offered when the Owner can do something: a failed, waiting or uncertain job. */
export function jobRetryable(job: (Pick<LibraryJob, 'state'> & { reason?: string | null }) | null): boolean {
  return job !== null && (job.state === 'FAILED' || job.state === 'PARTIAL' || job.state === 'WAITING_APPROVAL')
    && !jobNeedsNewRun(job)
}

/** Stopped because the sources changed after consent. Its grant covers the old sources, so no retry
 * can work (ADR-083); the Owner agrees again and starts a new job. */
export function jobNeedsNewRun(job: (Pick<LibraryJob, 'state'> & { reason?: string | null }) | null): boolean {
  return job !== null && job.state === 'WAITING_APPROVAL' && job.reason === 'sources_changed'
}

export interface ShelfSpot {
  domain: string
  topic: string
  title: string
}

/** A Sai suggestion (LIBRARY-REORG-001). It changes nothing until the Owner accepts it. */
export interface LibraryProposal {
  id: string
  source_id: string
  from: ShelfSpot
  to: ShelfSpot
  reason: string
  status: 'PENDING' | 'ACCEPTED' | 'REJECTED' | 'SUPERSEDED'
}

/** `21 · 護理` when a code exists, else the plain label. */
export function withCode(code: number | string | null | undefined, label: string): string {
  return code === null || code === undefined || code === '' ? label : `${code} · ${label}`
}

/** What a proposal changes, so the row says only that: the shelf, the name, or both. */
export function proposalChanges(proposal: Pick<LibraryProposal, 'from' | 'to'>): { shelf: boolean; title: boolean } {
  return {
    shelf: proposal.from.domain !== proposal.to.domain || proposal.from.topic !== proposal.to.topic,
    title: proposal.from.title !== proposal.to.title,
  }
}

/** Remove decided proposals from the list the person sees. */
export function withoutDecided(list: readonly LibraryProposal[], decided: ReadonlySet<string>): LibraryProposal[] {
  return list.filter((item) => !decided.has(item.id))
}

/**
 * The note under the source list when it is empty. A search with no hits says
 * so. An empty shelf says nothing here: the tree already says it, with the hint.
 */
export function sourceListNote(query: string, shelfEmpty: boolean): 'library.noMatch' | 'library.empty' | null {
  if (query) return 'library.noMatch'
  return shelfEmpty ? null : 'library.empty'
}
