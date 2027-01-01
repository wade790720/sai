/** ADR-126: the Library and the star map share one classification. 未歸屬 is a display group, never stored. */

export interface RegionRef {
  id: string
  name: string
}

export interface LibraryGroup {
  count: number
  sourceIds: string[]
  refined: { done: number; total: number }
  /** A region whose name comes from a Personal file, until the person renames it: no model reads the name. */
  nameFromPersonal?: boolean
}

export interface RegionGroup extends LibraryGroup {
  region: RegionRef
}

export interface LibraryTree {
  regions: RegionGroup[]
  unplaced: LibraryGroup
  /** The import records Sai cannot read. Their documents are hidden until it can. */
  unreadFiles?: string[]
}

export interface SourcePlace {
  primary_region: RegionRef | null
  also_in: RegionRef[]
  source_folder: string
}

export interface LibrarySource extends SourcePlace {
  id: string
  title: string
  original_title?: string
  source_kind: string | null
  imported_at: string | null
  active: boolean
  /** The person turned it off: still in the Library, not used. */
  off?: boolean
  citation_count: number
  refs?: string[]
  /** The note (筆記). `as_is`: the source as it is, which is no note; `runtimeLibrarySources` moves it to `original_only`. */
  refined?: { id: string; stale: boolean; status?: string; as_is?: boolean } | null
  /** The draft of a source that keeps only its original (只留原文). */
  original_only?: LibrarySource['refined']
}

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)

function regionRef(value: unknown): RegionRef | null {
  return isRecord(value) && typeof value.id === 'string' && value.id ? { id: value.id, name: String(value.name ?? value.id) } : null
}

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
    else if (typeof row.region_id === 'string' && row.region_id) regions.push({ ...group, region: { id: row.region_id, name: String(row.name ?? row.region_id) }, ...(row.name_from_personal === true && { nameFromPersonal: true }) })
    else throw new Error('library tree: bad region id')
  }
  const unread = Array.isArray(body.unread_files) ? body.unread_files.map(String) : []
  return { regions, unplaced, ...(unread.length > 0 && { unreadFiles: unread }) }
}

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
  revision?: number
  relation?: { from: string; to: string; type: string }
}

export interface LibraryRevision {
  id: string
  revision: number
  content_hash: string | null
  imported_at: string | null
  current: boolean
  restored_from?: string
}

export interface LibraryCitedBy { thread_id: string; message_id: string; title: string; created_at: string; deleted: boolean }

export interface AutoGrowthStep {
  state: 'pending' | 'done' | 'skipped' | 'uncertain' | 'failed' | null
  reason: string | null
  until: string | null
  /** Only on the growth step of a source read in parts (ADR-141). */
  parts?: { read: number; total: number }
}

export interface LibraryPage extends SourcePlace {
  id: string
  auto_growth?: { growth: AutoGrowthStep; refine: AutoGrowthStep; organize?: AutoGrowthStep }
  title: string
  original_title?: string
  same_bytes_as?: string | null
  /** LIB-IDEAL-002: every version of this source, oldest first; empty when there is one. */
  revisions?: LibraryRevision[]
  restored_from?: string | null
  same_content?: { id: string; title: string; path: string }[]
  source_kind: string | null
  unread_chars?: number
  ocr?: { provider: string | null; model: string | null; egress_host: string | null; local?: boolean; description: string; uncertain: string; text: string
    pages?: readonly { page: number; text: string }[] } | null
  summary: string
  original: { uri: string | null; location: 'WEB' | 'LOCAL_FILE' | 'CONVERSATION' | null; file?: boolean; markdown?: boolean }
  concepts: LibraryGrown[]
  candidates: LibraryGrown[]
  citation_count: number
  cited_by?: LibraryCitedBy[]
  active: boolean
  off?: boolean
  /** The newest version, when this is an older version that is off, or a copy of one. */
  newer?: string | null
  /** Set with `newer` when this one has a path of its own: 重新啟用 puts it in use as the file there. */
  beside?: boolean
  /** The person called its content Personal. 重新啟用 cannot put it in use. */
  personal?: boolean
  /** Files with the size or the text of this one, when one of the two came from Google Drive before Sai kept its SHA-256. Sai cannot tell whether they are the same file. */
  maybe_copies?: { id: string; title: string; off: boolean; imported_at: string | null }[]
  /** On a source that is off: the files in use with the same text, which 停用 left because their bytes differ. */
  same_text?: { id: string; title: string; imported_at: string | null }[]
  text_quality?: { low_quality: boolean } | null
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

export interface ReorgBatch {
  source_ids: string[]
  status: 'pending' | 'sent' | 'answered' | 'done' | 'failed' | 'ambiguous'
  reason: string | null
  calls: number
  model?: string | null
  seconds?: number
  error_code?: string
  missing?: string[]
  skipped?: string[]
  /** The skipped ones whose file could not be read. */
  unread?: string[]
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
  inputs?: { sources?: { id: string }[] }
  /** The titles Sai knows of its sources, also of those the Library does not list now. */
  titles?: Record<string, string>
  /** A retry can still be paid by the job's own grant; without it only a new consent goes on with the job. */
  retryable?: boolean
  /** Batches a retry sends again although their request may already be charged. */
  resend_batches?: number
  /** Sources a retry sends that a model was asked about before without giving a suggestion. */
  asked_before?: number
  /** How many requests left before with a source that a retry sends. */
  asked_times?: number
  result: { proposals: number; counts?: Record<string, number>; batches_done?: number; batches_failed?: number } | null
}

export function jobActive(job: Pick<LibraryJob, 'state'> | null): boolean {
  return job !== null && (job.state === 'PENDING' || job.state === 'RUNNING')
}

export function batchProgress(job: Pick<LibraryJob, 'batches'>): { done: number; total: number } {
  const batches = job.batches ?? []
  return { done: batches.filter((b) => b.status === 'done' || b.status === 'failed').length, total: batches.length }
}

/** How many sources of a job wait for a file: those not sent yet, and those whose answer is not written yet. */
export function waitingForFile(job: Pick<LibraryJob, 'batches' | 'reason'>): { unsent: number; answered: number } {
  const count = (status: ReorgBatch['status']) => (job.batches ?? []).filter((b) => b.status === status)
    .reduce((sum, b) => sum + b.source_ids.filter((id) => !b.skipped?.includes(id)).length, 0)
  return { unsent: job.reason === 'file_unreadable' ? count('pending') : 0, answered: count('answered') }
}

/** Reasons of a job that goes on by itself once it can. */
export const JOB_WAITS = ['file_unreadable', 'waits_for_model']

const JOB_REASONS = ['grant_revoked', 'grant_expired', 'calls_used_up', 'provider_unavailable',
  'egress_host_changed', 'token_budget', 'cost_budget', 'provider_error', 'provider_mismatch', 'not_json',
  'write_failed', 'cancelled', 'model_chain_used_up', 'timed_out', 'no_free_quota', 'batches_failed', 'outdated_job',
  'request_sent_no_answer', 'request_outcome_unknown', 'read_failed', 'file_unreadable', 'waits_for_model', 'world_reset']

export function jobReasonKey(reason: string | null | undefined): string {
  const text = reason ?? ''
  if (text.startsWith('request_sent_no_answer') || text.startsWith('request_outcome_unknown') || text === 'ambiguous') return 'ambiguous'
  return JOB_REASONS.find((key) => text === key || text.startsWith(`${key}:`)) ?? 'other'
}

export function sourcesWithoutSuggestion(job: Pick<LibraryJob, 'batches' | 'reason' | 'inputs'>): { id: string; reason: string; code?: string }[] {
  const out: { id: string; reason: string; code?: string }[] = []
  const batches = job.batches ?? []
  const named = job.inputs?.sources?.map((s) => s.id)
  // A later press can send a source that an earlier batch left out.
  const last = new Map(batches.flatMap((b) => b.source_ids.map((id) => [id, b] as const)))
  const ended = (b: ReorgBatch, ids: string[] = []) => ids.filter((id) => (last.get(id) ?? b) === b)
  for (const b of batches) {
    if (b.status === 'done') {
      for (const id of ended(b, b.missing)) out.push({ id, reason: 'no_answer' })
      for (const id of ended(b, b.skipped)) {
        out.push({ id, reason: b.unread?.includes(id) ? 'file_lost' : named && !named.includes(id) ? 'not_in_run' : 'source_changed' })
      }
    } else {
      const why = b.status === 'failed' || b.status === 'ambiguous' ? b.reason : job.reason
      const key = why ? jobReasonKey(why) : 'not_run'
      // What the job stopped for was another batch: this one never went out.
      const reason = b.status === 'answered' && key !== 'cancelled' ? 'answer_waits'
        : b.status === 'pending' && ['ambiguous', 'batches_failed'].includes(key) ? 'not_run' : key
      for (const id of b.source_ids) out.push(b.error_code ? { id, reason, code: b.error_code } : { id, reason })
    }
  }
  return out
}

const PROVIDER_ERRORS = ['BILLING_REQUIRED', 'AUTH_FAILED', 'QUOTA_EXHAUSTED', 'RATE_LIMITED', 'INVALID_MODEL',
  'TIMEOUT', 'NETWORK', 'CERTIFICATE_FILE', 'PROVIDER_ERROR', 'MALFORMED', 'NOT_CONFIGURED']

export function providerErrorKey(code: string | null | undefined): string {
  return code && PROVIDER_ERRORS.includes(code) ? code : 'UNKNOWN'
}

export function needsSettings(code: string | null | undefined): boolean {
  return code === 'AUTH_FAILED' || code === 'BILLING_REQUIRED'
}

export interface PlacementSpot {
  region_id: string | null
  region_name: string | null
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
