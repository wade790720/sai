/**
 * The Library's types. Pure: the runtime stays in runtimeApi.
 *
 * The Library and the star map share one classification: regions and placements (ADR-126).
 * A source's primary region is derived by the runtime; an unplaced source is in 未歸屬,
 * a display group that is never stored.
 */

/** A region (`DomainCandidate`, id `dom_…`) as the Library names it. */
export interface RegionRef {
  id: string
  name: string
}

/** One Library block: the sources whose primary region it is, in arrival order. */
export interface LibraryGroup {
  /** Document roots, so a source with several versions counts once. */
  count: number
  sourceIds: string[]
  refined: { done: number; total: number }
}

export interface RegionGroup extends LibraryGroup {
  region: RegionRef
}

/** GET /v1/library: region groups, most sources first, then the 未歸屬 group. */
export interface LibraryTree {
  regions: RegionGroup[]
  unplaced: LibraryGroup
}

/** Where a source sits: its primary region (null = 未歸屬) and the other regions it also appears in. */
export interface SourcePlace {
  primary_region: RegionRef | null
  also_in: RegionRef[]
  /** 來源資料夾: the folder it was imported from, a fact about the original. '' when there is none. */
  source_folder: string
}

export interface LibrarySource extends SourcePlace {
  id: string
  /** The display name: the Owner-approved one, else the source's own title. */
  title: string
  original_title?: string
  source_kind: string | null
  imported_at: string | null
  active: boolean
  citation_count: number
  /** The keys a Knowledge object cites this source by: its id, and for an upload its folder key. */
  refs?: string[]
  /** SAI-353: current refined document for this source, when one exists. */
  refined?: { id: string; stale: boolean; status?: string } | null
}

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)

function regionRef(value: unknown): RegionRef | null {
  return isRecord(value) && typeof value.id === 'string' && value.id ? { id: value.id, name: String(value.name ?? value.id) } : null
}

/** The response of GET /v1/library as the screens use it. Throws on a shape the screens cannot trust. */
export function parseLibraryTree(body: unknown): LibraryTree {
  if (!isRecord(body) || !Array.isArray(body.groups)) throw new Error('library tree: no groups')
  const regions: RegionGroup[] = []
  let unplaced: LibraryGroup = { count: 0, sourceIds: [], refined: { done: 0, total: 0 } }
  for (const row of body.groups) {
    if (!isRecord(row) || !Array.isArray(row.sources)) throw new Error('library tree: bad group')
    const refined = isRecord(row.refined) ? row.refined : {}
    const group: LibraryGroup = {
      count: Number(row.count) || 0,
      sourceIds: row.sources.flatMap((s) => (isRecord(s) && typeof s.id === 'string' ? [s.id] : [])),
      refined: { done: Number(refined.done) || 0, total: Number(refined.total) || 0 },
    }
    if (row.region_id === null || row.region_id === undefined) unplaced = group
    else if (typeof row.region_id === 'string' && row.region_id) regions.push({ ...group, region: { id: row.region_id, name: String(row.name ?? row.region_id) } })
    else throw new Error('library tree: bad region id')
  }
  return { regions, unplaced }
}

/** A source row or page from the runtime, with its place filled in so the screens never meet a missing field. */
export function withPlace<T extends object>(row: T): T & SourcePlace {
  const r = row as T & Partial<Record<keyof SourcePlace, unknown>>
  return {
    ...row,
    primary_region: regionRef(r.primary_region),
    also_in: Array.isArray(r.also_in) ? r.also_in.map(regionRef).filter((x): x is RegionRef => x !== null) : [],
    source_folder: typeof r.source_folder === 'string' ? r.source_folder : '',
  }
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

export interface LibraryPage extends SourcePlace {
  id: string
  title: string
  original_title?: string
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
  /** `markdown`: the stored upload is .md or .markdown, so the page can render it. */
  original: { uri: string | null; location: 'WEB' | 'LOCAL_FILE' | 'CONVERSATION' | null; file?: boolean; inline?: boolean; markdown?: boolean }
  concepts: LibraryGrown[]
  candidates: LibraryGrown[]
  citation_count: number
  figures: LibraryFigure[]
  active: boolean
  imported_at: string | null
  aliases?: string[]
}

export function searchQuery(raw: string): string {
  return raw.trim()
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

/** Where a placement suggestion starts or ends. region_id null with no new_region: no fitting region. */
export interface PlacementSpot {
  region_id: string | null
  region_name: string | null
  /** Only on `to`: a region Sai would form on accept. */
  new_region?: string | null
  title: string
}

/** A Sai placement suggestion (ADR-126). It changes nothing until the Owner accepts it. */
export interface LibraryProposal {
  id: string
  source_id: string
  from: PlacementSpot
  to: PlacementSpot
  reason: string
  status: 'PENDING' | 'ACCEPTED' | 'REJECTED' | 'SUPERSEDED'
}

/** What a suggestion changes, so the row says only that: the region, the name, or both. */
export function proposalChanges(proposal: Pick<LibraryProposal, 'from' | 'to'>): { region: boolean; title: boolean } {
  return {
    region: Boolean(proposal.to.new_region) || (proposal.to.region_id !== null && proposal.to.region_id !== proposal.from.region_id),
    title: proposal.from.title !== proposal.to.title,
  }
}
