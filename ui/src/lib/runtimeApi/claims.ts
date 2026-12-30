import type { EssenceConflict, SentenceEvidence } from '../../features/sai-home/knowledge/library/model'
import { fetchJson } from './http'
import { claimsChanged } from './claimsEvent'

export interface EssenceSentence {
  text: string
  source_ids: string[]
}

export interface EssenceResult {
  ok: boolean
  /** The main points as one narrative paragraph (Owner 2026-10-28). */
  summary?: string
  logic: EssenceSentence[]
  stances: { source_id: string; position: string }[]
  dropped: number
  logic_dropped?: number
  used: string[]
  error?: string | null
  /** When this result was made (it is saved and shown again later). */
  at?: string | null
  /** The question it answered; a saved result shows it so it is not mistaken for another question's. */
  question?: string
  /** A saved result whose sources, members or pipeline changed since (WS-E). */
  stale?: boolean
  stale_reason?: string | null
  /** One label per logic sentence, same order (LIBRARY-EVIDENCE-001). */
  evidence?: SentenceEvidence[]
  conflicts?: EssenceConflict[]
  /** Characters of source text sent to the model, and characters in the sources. */
  chars_read?: number
  chars_total?: number
  /** Sources that did not enter a finished batch. */
  unread?: { id: string; title?: string; reason?: string }[]
  partial?: boolean
  calls?: number
  /** As on a chat answer (`switchesOf`). Empty: the first model wrote it. Missing: saved before this was kept. */
  model_switches?: unknown
}

/** An essence target: chosen sources, or a region by id (SAI-383). */
export interface EssenceTarget {
  source_ids?: string[]
  region_id?: string
}

/** `standing`: the standing grant covers this run; it goes to the grant's provider only.
 * `egress_hosts`: the hosts the person agreed to. The runtime refuses the run when they changed since. */
export async function runtimeEssence(body: EssenceTarget & { question?: string; language?: string; standing?: boolean; egress_hosts?: string[] }): Promise<EssenceResult> {
  const result = await fetchJson<EssenceResult>('/v1/essence', { method: 'POST', body: JSON.stringify(body) })
  claimsChanged()
  return result
}

/** Every host an essence may be sent to, in order. `local`: all of them are this computer. */
export interface EssenceReach { egress_hosts: string[]; local: boolean }

export const runtimeEssenceReach = async (): Promise<EssenceReach> => (await fetchJson<{ reach: EssenceReach }>('/v1/essence')).reach

/** The last saved essence for a region or a source set, or null. Never calls a model. */
export async function runtimeEssenceSaved(target: EssenceTarget & { language?: string }): Promise<EssenceResult | null> {
  const params = new URLSearchParams()
  if (target.source_ids?.length) params.set('source_ids', target.source_ids.join(','))
  else if (target.region_id) params.set('region_id', target.region_id)
  if (target.language) params.set('language', target.language)
  const body = await fetchJson<{ essence: EssenceResult | null }>(`/v1/essence?${params.toString()}`)
  return body.essence ?? null
}

export interface SummaryVersion { id: string; n: number; text: string; why: string; source_ids: string[]; at: string }

/** Every version of one summary, oldest first. `subjectId` is the essence key, such as `region:<dom_id>`. */
export async function runtimeSummaryVersions(subjectId: string, language = ''): Promise<SummaryVersion[]> {
  const q = language ? `?language=${encodeURIComponent(language)}` : ''
  return (await fetchJson<{ versions: SummaryVersion[] }>(`/v1/versions/${encodeURIComponent(subjectId)}${q}`)).versions ?? []
}

export type ClaimStatus = 'candidate' | 'confirmed' | 'rejected' | 'retired' | 'archived'
/** split: this wording is not the same as the claim it is folded into. */
export type ClaimAction = 'confirm' | 'correct' | 'reject' | 'retire' | 'archive' | 'restore' | 'split'
export type ClaimBucket = 'support' | 'quote_only' | 'mismatch' | 'counter'

export interface ClaimEvidenceView {
  id: string
  side: 'support' | 'counter'
  ref: { source_id: string; segment_id: string | null; quote: string; independence_key: string; source_rev: string | null; context?: string | null; origin: string }
  quote_check: { label?: string }
  support_label: 'ENTAILED' | 'CONTRADICTED' | 'NEUTRAL' | 'UNCHECKED'
  /** Which check set the label: a local check name (numbers, condition, ...), model or contrast. */
  set_by?: string | null
  /** The model's own answer on this quote; null until a model labels it. */
  model_label?: 'ENTAILED' | 'CONTRADICTED' | 'NEUTRAL' | 'UNCHECKED' | null
  model: string | null
  /** False: written for an earlier wording, kept as history and not counted. */
  current: boolean
  counted: ClaimBucket | null
  at: string
  source_check?: {
    state: 'current' | 'needs_review' | 'unknown'
    reason: 'not_latest' | 'hash_mismatch' | 'source_missing' | null
  }
}

export interface TopicClaim {
  id: string
  version: number
  text: string
  status: ClaimStatus
  review: 'none' | 'disputed'
  conditions: string[]
  support: ClaimEvidenceView[]
  counter: ClaimEvidenceView[]
  /** Only ENTAILED evidence; the other three are never support. */
  support_count: number
  /** The primary regions of the evidence sources, derived when read. Empty: 未歸屬. Missing: another store's row. */
  region_ids?: string[]
  quote_only_count: number
  mismatch_count: number
  counter_count: number
  at: string
  /** The listed claim that says the same (ADR-137). The row stays. */
  fold_into?: string | null
  /** The two evidence ids to ask the person about: a model read them, from two sources, as opposite. */
  question?: { said: string; against: string; at: string } | null
}

export interface ClaimIntegrity { skipped_lines: number; duplicate_ops: number; invalid_ops: number }

/** The claims with evidence in this region. A claim with evidence in two regions is in both lists. `hidden` counts the
 *  claims left out because Sai cannot read the import record of their source. */
export async function runtimeRegionClaims(regionId: string, all = false): Promise<{ claims: TopicClaim[]; integrity: ClaimIntegrity; hidden: number }> {
  return fetchJson(`/v1/claims?region_id=${encodeURIComponent(regionId)}${all ? '&status=all' : ''}`)
}

/** Library-wide claim list (SAI-320): every library claim, with no region filter. */
export async function runtimeLibraryClaims(all = false): Promise<{ claims: TopicClaim[]; integrity: ClaimIntegrity }> {
  return fetchJson(`/v1/claims?scope=library${all ? '&status=all' : ''}`)
}

export interface ClaimVersionRow { version: number; text: string; status: ClaimStatus; event: string; by: 'sai' | 'owner'; at: string }

/** Every version of one claim, oldest first. */
export async function runtimeClaimVersions(id: string): Promise<ClaimVersionRow[]> {
  return (await fetchJson<{ versions: ClaimVersionRow[] }>(`/v1/claims/${encodeURIComponent(id)}`)).versions ?? []
}

/** One Owner decision on the version the Owner saw, for library and Personal Context claims alike. 409 stale_version, bad_transition or duplicate_of when it no longer fits; 400 text_empty, text_too_long or not_supported_for_personal_context.
 *  `limitShown`: the mark beside a Personal Context item when it was confirmed. Without it the mark stays Sai's. */
export async function runtimeClaimAct(id: string, action: ClaimAction, version: number, text?: string, limitShown?: boolean | null): Promise<TopicClaim> {
  const body = action === 'correct' ? { version, text } : { version, body_limit_shown: limitShown ?? undefined }
  const claim = (await fetchJson<{ claim: TopicClaim }>(`/v1/claims/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify(body) })).claim
  claimsChanged()
  return claim
}

export interface SupportCheckPreview {
  ok: boolean
  error: 'no_model' | 'nothing_to_check' | null
  purpose: string
  provider: string | null
  egress_host?: string | null
  /** That host is this computer. */
  local?: boolean
  models: string[]
  evidence: number
  /** Of `evidence`: full supports from before the model saw the text around a quote. */
  asked_again: number
  /** Claims of the region that are not sent: a source was taken away, and Sai cannot tell that the wording owes it nothing. */
  held_back: number
  calls: number
  /** Upper bound, one token per character. Sai has no price table, so `price` stays null. */
  tokens_est: number
  price: null
  scope: string
}

/** support: the semantic check of the region's quotes, and which related claims say the same. contradiction: claims and other claims' quotes that may disagree. */
export type ClaimCheckKind = 'support' | 'contradiction'

/** What one asked item came to: the label its claim now carries from this answer. */
export type ClaimCheckOutcome = 'supports' | 'not_supported' | 'opposite' | 'same' | 'different' | 'unclear' | 'no_answer'

export interface ClaimCheckResultRow { claim_id: string; text: string; quote: string; model_label: string | null; outcome: ClaimCheckOutcome }

/** One finished check, kept server side (claim_checks.jsonl, v 1) so it survives a reload. */
export interface ClaimCheckRecord {
  v: number
  kind: 'support' | 'contradictions'
  region_id: string
  at: string
  provider: string
  model: string
  calls: number
  planned_calls: number
  asked: number
  labelled: number
  results: ClaimCheckResultRow[]
  /** Set when a call failed; answers before it are written. After EMPTY_ANSWER or not_json the later calls were still made, any other failure ended the run. */
  error: string | null
  /** Items still waiting for an answer when the run ended. Rows before SAI-729 lack it. */
  not_checked?: number
  /** The Owner cancelled it: `calls` of `planned_calls` were asked and written, the rest not sent. Rows before SAI-490 lack it. */
  cancelled?: boolean
}

export interface ClaimCheckJob {
  id: string
  state: 'running' | 'done' | 'failed' | 'cancelled'
  /** Model calls finished, of `total`. */
  done: number
  total: number
  started_at: string
  elapsed_s: number
  check: ClaimCheckRecord | null
  error: string | null
}

export interface ClaimCheckState { preview: SupportCheckPreview; last: ClaimCheckRecord | null; job: ClaimCheckJob | null }

/** What a check of this region would send, the last finished check and a running job. Calls no model. */
export async function runtimeClaimCheckState(regionId: string, kind: ClaimCheckKind = 'support'): Promise<ClaimCheckState> {
  const got = await fetchJson<Partial<ClaimCheckState> & { preview: SupportCheckPreview }>(`/v1/claims/${kind}-check?region_id=${encodeURIComponent(regionId)}`)
  return { preview: got.preview, last: got.last ?? null, job: got.job ?? null }
}

/** Starts the check as a job under the consent built from the preview the Owner saw. 409 check_running when one runs. */
export async function runtimeStartClaimCheck(regionId: string, shown: SupportCheckPreview, kind: ClaimCheckKind = 'support'): Promise<ClaimCheckJob> {
  const consent = { purpose: shown.purpose, provider: shown.provider, egress_host: shown.egress_host, models: shown.models, scope: shown.scope }
  return (await fetchJson<{ job: ClaimCheckJob }>(`/v1/claims/${kind}-check/jobs`, { method: 'POST', body: JSON.stringify({ region_id: regionId, consent }) })).job
}

/** The job's status. A finished job has written its labels, so the claims are read again. */
export async function runtimeClaimCheckJob(jobId: string, kind: ClaimCheckKind = 'support'): Promise<ClaimCheckJob> {
  const job = (await fetchJson<{ job: ClaimCheckJob }>(`/v1/claims/${kind}-check/jobs/${encodeURIComponent(jobId)}`)).job
  if (job.state !== 'running') claimsChanged()
  return job
}

/** Stops the job before its next call. The call in flight finishes and is kept, so the job may still be running. */
export async function runtimeCancelClaimCheck(jobId: string, kind: ClaimCheckKind = 'support'): Promise<ClaimCheckJob> {
  return (await fetchJson<{ job: ClaimCheckJob }>(`/v1/claims/${kind}-check/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST', body: '{}' })).job
}
