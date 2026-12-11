/**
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
  /** SAI-353: current refined document for this source, when one exists. `as_is`: the 提煉稿 is the source as it is (「不需提煉」). */
  refined?: { id: string; stale: boolean; status?: string; as_is?: boolean } | null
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

/** One answer that cites a source. A deleted thread still counts, with no title. */
export interface LibraryCitedBy { thread_id: string; message_id: string; title: string; created_at: string; deleted: boolean }

/** What the auto growth queue did with one step of a source. State null: never queued. */
export interface AutoGrowthStep {
  state: 'pending' | 'done' | 'skipped' | 'uncertain' | 'failed' | null
  reason: string | null
  until: string | null
}

export interface LibraryPage extends SourcePlace {
  id: string
  auto_growth?: { growth: AutoGrowthStep; refine: AutoGrowthStep }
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
  /** Characters of text that stay in the page's scripts; 0 when that is a small part. */
  unread_chars?: number
  /** An image source: the text a vision model transcribed, the route that read it, and its description (never cited). */
  ocr?: { provider: string | null; model: string | null; egress_host: string | null; description: string; uncertain: string; text: string
    /** A scanned PDF, one entry per page in order; a page with no text has an empty one. */
    pages?: readonly { page: number; text: string }[] } | null
  summary: string
  /** `file`: the uploaded bytes are stored, so the page can open them (GET .../original). `markdown`: the stored upload is .md or .markdown, so the page can render it. */
  original: { uri: string | null; location: 'WEB' | 'LOCAL_FILE' | 'CONVERSATION' | null; file?: boolean; inline?: boolean; markdown?: boolean }
  concepts: LibraryGrown[]
  candidates: LibraryGrown[]
  citation_count: number
  /** The newest answers citation_count counts (at most 20): where they are, never their text. */
  cited_by?: LibraryCitedBy[]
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

/** One batch of an organise run: a few sources, one model call plus bounded retries, and its result. */
export interface ReorgBatch {
  source_ids: string[]
  status: 'pending' | 'sent' | 'answered' | 'done' | 'failed' | 'ambiguous'
  reason: string | null
  calls: number
  model?: string | null
  seconds?: number
  error_code?: string
  /** Sources the answer left out or whose suggestion failed validation. */
  missing?: string[]
  /** Sources that changed or were placed by the Owner after the consent, so they were not sent. */
  skipped?: string[]
}

/** LIBRARY-JOBS-001. A job as the runtime shows it (the model's raw answer is not sent). */
export interface LibraryJob {
  id: string
  state: 'PENDING' | 'RUNNING' | 'WAITING_APPROVAL' | 'SUCCEEDED' | 'PARTIAL' | 'FAILED' | 'CANCELLED'
  reason: string | null
  grant_id: string
  provider_call?: { status: string; provider: string; model: string }
  v?: number
  batches?: ReorgBatch[]
  result: { proposals: number; counts?: Record<string, number>; batches_done?: number; batches_failed?: number } | null
}

/** A job that is still moving: the screen polls it. */
export function jobActive(job: Pick<LibraryJob, 'state'> | null): boolean {
  return job !== null && (job.state === 'PENDING' || job.state === 'RUNNING')
}

/** Batches finished (done or failed) out of all batches of an organise run. */
export function batchProgress(job: Pick<LibraryJob, 'batches'>): { done: number; total: number } {
  const batches = job.batches ?? []
  return { done: batches.filter((b) => b.status === 'done' || b.status === 'failed').length, total: batches.length }
}

const JOB_REASONS = ['grant_revoked', 'grant_expired', 'calls_used_up', 'provider_unavailable',
  'egress_host_changed', 'token_budget', 'cost_budget', 'provider_error', 'provider_mismatch', 'not_json',
  'write_failed', 'cancelled', 'model_chain_used_up', 'timed_out', 'no_free_quota', 'batches_failed', 'outdated_job',
  'request_sent_no_answer', 'request_outcome_unknown']

/** A job's or a batch's reason as a translation key under library.job.reason. */
export function jobReasonKey(reason: string | null | undefined): string {
  const text = reason ?? ''
  if (text.startsWith('request_sent_no_answer') || text.startsWith('request_outcome_unknown') || text === 'ambiguous') return 'ambiguous'
  return JOB_REASONS.find((key) => text === key || text.startsWith(`${key}:`)) ?? 'other'
}

/** Every source of a run that has no suggestion yet, with why: its batch failed or did not run,
 * the answer left it out, or it changed after the consent. Pressing organise again covers them. */
export function sourcesWithoutSuggestion(job: Pick<LibraryJob, 'batches' | 'reason'>): { id: string; reason: string; code?: string }[] {
  const out: { id: string; reason: string; code?: string }[] = []
  for (const b of job.batches ?? []) {
    if (b.status === 'done') {
      for (const id of b.missing ?? []) out.push({ id, reason: 'no_answer' })
      for (const id of b.skipped ?? []) out.push({ id, reason: 'source_changed' })
    } else {
      const why = b.status === 'failed' || b.status === 'ambiguous' ? b.reason : job.reason
      const reason = why ? jobReasonKey(why) : 'not_run'
      for (const id of b.source_ids) out.push(b.error_code ? { id, reason, code: b.error_code } : { id, reason })
    }
  }
  return out
}

const PROVIDER_ERRORS = ['BILLING_REQUIRED', 'AUTH_FAILED', 'QUOTA_EXHAUSTED', 'RATE_LIMITED', 'INVALID_MODEL',
  'TIMEOUT', 'NETWORK', 'PROVIDER_ERROR', 'MALFORMED', 'NOT_CONFIGURED']

/** The provider's error code as a translation key under library.job.errorCode. */
export function providerErrorKey(code: string | null | undefined): string {
  return code && PROVIDER_ERRORS.includes(code) ? code : 'UNKNOWN'
}

/** Errors only the Owner can fix in Settings: the key or the account. */
export function needsSettings(code: string | null | undefined): boolean {
  return code === 'AUTH_FAILED' || code === 'BILLING_REQUIRED'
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
