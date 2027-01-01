import { type LibraryGrown, type LibraryJob, type LibraryPage, type LibraryProposal, type LibrarySource, type LibraryTree, parseLibraryTree, withPlace } from '../../features/sai-home/knowledge/library/model'
import { fetchJson, getRuntimeApiBase, httpError } from './http'

export interface RetrievalGrant {
  id: string
  expires_at: string
  max_tokens: number
  used_calls: number
  used_tokens_est: number
}

/** How far Sai's own retrieval server on this computer is from answering. `log` is the file that says why it failed. */
export interface RetrievalSetup {
  state: 'absent' | 'installing' | 'downloading' | 'starting' | 'failed' | 'ready'
  step?: 'check' | 'environment' | 'torch' | 'packages'
  reason?: string
  log?: string
}

/** What a semantic-retrieval grant would allow, and the state of the one the person gave (GET /v1/library/retrieval). */
export interface LibraryRetrieval {
  purpose: string
  provider: string
  models: string[]
  egress_host: string
  /** That host is this computer. */
  local?: boolean
  scope: { passages: number; chars: number }
  index: { rows: number; pending: number }
  grant: RetrievalGrant | null
  /** quota_exhausted, missing_key, timeout, unreachable or host_unreachable while hybrid retrieval is down. Null on a working hybrid grant. */
  fallback?: string | null
  /** Names what an install on this computer downloads; the consent sends it back. Null for a server on another host. */
  download?: string | null
  /** Null with no grant and for a server on another host. */
  setup?: RetrievalSetup | null
  /** Why turns stay lexical although a grant was given (expired, spent, the service changed, or it needs a download that the consent did not name); null otherwise. */
  problem: string | null
}

export async function runtimeLibraryRetrieval(): Promise<LibraryRetrieval> {
  return parseLibraryRetrieval(await fetchJson<unknown>('/v1/library/retrieval'))
}

/** Throws on a shape the consent card cannot show, so the card says it could not read instead of crashing. */
export function parseLibraryRetrieval(body: unknown): LibraryRetrieval {
  const rec = (v: unknown): Record<string, unknown> => (v !== null && typeof v === 'object' ? v as Record<string, unknown> : {})
  const str = (v: unknown) => typeof v === 'string'
  const num = (v: unknown) => typeof v === 'number' && Number.isFinite(v)
  const b = rec(body), scope = rec(b.scope), index = rec(b.index), g = rec(b.grant)
  const ok = str(b.purpose) && str(b.provider) && str(b.egress_host)
    && Array.isArray(b.models) && b.models.length >= 2 && b.models.every(str)
    && num(scope.passages) && num(scope.chars) && num(index.rows) && num(index.pending)
    && (b.problem === null || str(b.problem))
    && (!('fallback' in b) || b.fallback === null || str(b.fallback))
    && (b.grant === null || (str(g.id) && str(g.expires_at) && num(g.max_tokens) && num(g.used_tokens_est)))
  if (!ok) throw new Error('library retrieval: unexpected shape')
  return b as unknown as LibraryRetrieval
}

/** The consent is exactly what the preview showed; a 409 consent_mismatch means the service changed since. */
export async function runtimeLibraryRetrievalGrant(preview: LibraryRetrieval): Promise<RetrievalGrant> {
  const { purpose, provider, models, egress_host, download } = preview
  const body = await fetchJson<{ grant: RetrievalGrant }>('/v1/library/grants', {
    method: 'POST', body: JSON.stringify({ consent: { purpose, provider, models, egress_host, download } }),
  })
  return body.grant
}

export async function runtimeLibraryRetrievalRetry(): Promise<void> {
  await fetchJson('/v1/library/retrieval/retry', { method: 'POST', body: '{}' })
}

export async function runtimeLibraryGrantRevoke(id: string): Promise<void> {
  await fetchJson(`/v1/library/grants/${encodeURIComponent(id)}/revoke`, { method: 'POST', body: '{}' })
}

/** This Workspace's Library: region groups, then 未歸屬. */
export async function runtimeLibrary(): Promise<LibraryTree> {
  return parseLibraryTree(await fetchJson<unknown>('/v1/library'))
}

/** LIB-IDEAL-005: how Library search resolved the query (direct / token / rewrite). */
export interface LibrarySearchMeta {
  q: string
  terms: string[]
  fallback: string
  rewritten: boolean
}

type SourcesBody = { sources: LibrarySource[]; search: LibrarySearchMeta | null }

export async function runtimeLibrarySources(
  query: { q?: string; active?: boolean | 'shelf' } = {},
): Promise<SourcesBody> {
  const params = new URLSearchParams()
  if (query.q) params.set('q', query.q)
  if (query.active === true) params.set('active', '1')
  if (query.active === false || query.active === 'shelf') params.set('active', 'shelf')
  const qs = params.toString()
  const body = await fetchJson<{ sources: LibrarySource[]; search?: LibrarySearchMeta }>(`/v1/library/sources${qs ? `?${qs}` : ''}`)
  // A source kept as its original has a stored draft, which is no note: only 「只留原文」 and its undo read that draft.
  const sources = body.sources.map((s) => withPlace(s.refined?.as_is ? { ...s, refined: null, original_only: s.refined } : s))
  return { sources, search: body.search ?? null }
}

export async function runtimeLibrarySource(id: string): Promise<LibraryPage> {
  const body = await fetchJson<{ source: LibraryPage }>(`/v1/library/sources/${encodeURIComponent(id)}`)
  return withPlace(body.source)
}

export interface PassageSegment { id: string; text: string; page: number | null }

/** One stored segment of a source with the ones around it, in reading order. */
export async function runtimeLibraryPassage(id: string, segmentId: string): Promise<PassageSegment[]> {
  const path = `/v1/library/sources/${encodeURIComponent(id)}/passage?segment_id=${encodeURIComponent(segmentId)}`
  return (await fetchJson<{ segments: PassageSegment[] }>(path)).segments
}

/**
 * A source's original as text; an HTML file comes as Markdown. `cut`: a PDF past the reader's limit. `left_out`: header, footer and menu
 * lines import dropped. `pages_without_text`: PDF pages nothing was read from, 50 at most. `kept_at_import`: the stored file is gone.
 * `too_big_to_draw`: why Markdown or HTML comes as plain text; empty when it is drawn. `hidden_text`: some of the HTML is text the page
 * does not show.
 */
export interface SourceText { text: string; format: 'text' | 'markdown' | 'pdf' | 'image'; left_out: number; cut: boolean; pages_without_text: number[]; kept_at_import: boolean; hidden_text: boolean; too_big_to_draw: '' | 'length' | 'table' }

export async function runtimeLibraryText(id: string): Promise<SourceText> {
  return fetchJson<SourceText>(`/v1/library/sources/${encodeURIComponent(id)}/text`)
}

export interface RefinePreview {
  ok: boolean
  error?: string | null
  purpose: string
  provider: string | null
  model: string | null
  egress_host?: string | null
  /** That host is this computer. */
  local?: boolean
  chain: string[]
  source_id: string
  title?: string
  content_hash?: string
  windows: number
  chars: number
  calls: number
  scope: string
  sources: { id: string; content_hash: string | null }[]
  /** skipped: the source already has clear structure, so no draft and no call unless the person overrides. */
  mode?: 'rebuild' | 'skipped'
  override?: boolean
  override_calls?: number
  rule?: { headings: number; tables: number; chars: number; sections_per_1k: number }
  outline?: RefineOutlineItem[]
}

export interface RefineOutlineItem {
  text: string
  segment_id: string
  page?: number | null
}

export interface RefinedParagraph {
  text: string
  citations: number[]
  label: 'ok' | 'INSUFFICIENT'
  reason?: string | null
}

export type RefinedBlock =
  | ({ kind: 'paragraph' } & RefinedParagraph)
  | { kind: 'list'; ordered: boolean; items: RefinedParagraph[] }
  | { kind: 'table'; header_rows: number; rows: (Omit<RefinedParagraph, 'text'> & { cells: string[] })[] }

export interface RefinedSection {
  heading: string | null
  heading_from?: 'source' | 'editor' | null
  under?: string
  label?: 'INSUFFICIENT'
  reason?: string | null
  blocks: RefinedBlock[]
}

export interface RefinedDocument {
  concepts?: LibraryGrown[]
  v: number
  id: string
  sources: { id: string; content_hash: string | null }[]
  source_id?: string
  content_hash?: string
  pipeline: string
  provider: string | null
  /** Written on this computer. Missing in a document stored before the runtime kept it. */
  local?: boolean | null
  model: string | null
  chain?: string[]
  at?: string
  status: string
  ok?: boolean
  error?: string | null
  partial?: boolean
  /** skipped: no model call (clear structure); the reply carries rule, outline and the id of the as-is draft kept for it. */
  /** as_is: 「只留原文」, the source as it is, no model call. The person sees no note for it. */
  mode?: 'rebuild' | 'skipped' | 'as_is'
  refined_id?: string | null
  rule?: RefinePreview['rule']
  outline?: RefineOutlineItem[]
  /** place: the source heading and label a key point stands under (refine/6). */
  key_points?: (RefinedParagraph & { place?: string[] })[]
  /** refine/2 and later: sections. refine/1 rows (stale) keep paragraphs. */
  body?: { sections?: RefinedSection[]; paragraphs?: RefinedParagraph[] }
  editor_notes?: { status: string }
  references: { n: number; source_id: string; segment_id: string; text: string; page?: number | null; heading?: string | null }[]
  omitted: { segment_id: string; text: string; page?: number | null; heading?: string | null }[]
  stale?: boolean
  stale_reason?: string | null
  counts?: Record<string, number>
}

export async function runtimeLibraryRefineGet(id: string): Promise<{ preview: RefinePreview; result: RefinedDocument | null }> {
  const body = await fetchJson<{ preview: RefinePreview; result: RefinedDocument | null }>(
    `/v1/library/sources/${encodeURIComponent(id)}/refine`,
  )
  return { preview: body.preview, result: body.result ?? null }
}

/** `override`: 「仍要整理成筆記」 on a source the gate skipped; the consent then names the full call count. */
/** `standing`: the standing grant covers this run, so no consent for this source is sent. */
export async function runtimeLibraryRefine(id: string, preview: RefinePreview, override = false, standing = false): Promise<RefinedDocument> {
  if (standing) {
    return fetchJson<RefinedDocument>(`/v1/library/sources/${encodeURIComponent(id)}/refine`, {
      method: 'POST',
      body: JSON.stringify({ standing: true, ...(override ? { override: true } : {}) }),
    })
  }
  const consent = {
    purpose: preview.purpose,
    provider: preview.provider,
    egress_host: preview.egress_host,
    model: preview.model,
    chain: preview.chain,
    scope: preview.scope,
    windows: preview.windows,
    calls: override ? preview.override_calls ?? preview.calls : preview.calls,
    sources: preview.sources,
    ...(override ? { override: true } : {}),
  }
  return fetchJson<RefinedDocument>(`/v1/library/sources/${encodeURIComponent(id)}/refine`, {
    method: 'POST',
    body: JSON.stringify({ consent }),
  })
}

export async function runtimeLibraryRefined(id: string): Promise<RefinedDocument> {
  const body = await fetchJson<{ refined: RefinedDocument }>(`/v1/library/refined/${encodeURIComponent(id)}`)
  return body.refined
}

export interface KeepAsIsResult {
  marked: number
  /** Per source: the as-is draft id, or why it was not marked (has_refined, no_text, not_found). */
  sources: Record<string, { ok: boolean; id: string | null; error: string | null }>
}

/** 「只留原文」: each source keeps only its original. No model call, so no consent. */
export async function runtimeLibraryKeepAsIs(sourceIds: string[]): Promise<KeepAsIsResult> {
  return fetchJson<KeepAsIsResult>('/v1/library/refined/as-is', {
    method: 'POST',
    body: JSON.stringify({ source_ids: sourceIds }),
  })
}

/** Hides one note (also the undo of 「只留原文」). Returns the one the source shows now, if any. */
export async function runtimeLibraryRefinedDelete(id: string): Promise<{ refined: RefinedDocument | null }> {
  const body = await fetchJson<{ refined: RefinedDocument | null }>(`/v1/library/refined/${encodeURIComponent(id)}`, { method: 'DELETE' })
  return { refined: body.refined ?? null }
}

/** The stored upload of one library source, as a file. */
export async function runtimeLibraryOriginal(id: string, base = getRuntimeApiBase()): Promise<{ blob: Blob; name: string }> {
  const res = await fetch(`${base}/v1/library/sources/${encodeURIComponent(id)}/original`)
  if (!res.ok) throw await httpError(res)
  const disposition = res.headers.get('Content-Disposition') ?? ''
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1]
  let name = 'original'
  try { if (encoded) name = decodeURIComponent(encoded) } catch { /* keep the fallback name */ }
  return { blob: await res.blob(), name }
}

/** Owner 2026-10-28: the Owner's own display name for a source. The original title stays. */
export async function runtimeLibraryRename(id: string, title: string): Promise<void> {
  await fetchJson(`/v1/library/sources/${encodeURIComponent(id)}/title`, { method: 'POST', body: JSON.stringify({ title }) })
}

/** What deleting a source affects (GET), or the delete itself once the Owner confirms (POST). */
export interface LibraryDeleteImpact {
  source_id: string
  already_deleted: boolean
  title?: string
  ids?: string[]
  refined?: number
  claims?: number
  concepts?: number
  deleted?: string[]
}

export async function runtimeLibraryDelete(id: string, confirm = false, same: string[] = []): Promise<LibraryDeleteImpact> {
  return fetchJson<LibraryDeleteImpact>(`/v1/library/sources/${encodeURIComponent(id)}/delete`,
    confirm ? { method: 'POST', body: JSON.stringify({ confirm: true, ...(same.length ? { same } : {}) }) } : undefined)
}

/** 停用: the source stays in the Library, and Sai no longer uses it. `runtimeActivateStaged` turns it on again. `same` as for a delete. */
export async function runtimeLibraryDeactivate(id: string, same: string[] = []): Promise<void> {
  await fetchJson(`/v1/library/sources/${encodeURIComponent(id)}/deactivate`, { method: 'POST', body: JSON.stringify(same.length ? { same } : {}) })
}

/** What one organize call would send, and to which provider (ADR-081). Sends nothing. */
export interface ReorgPreview {
  ok: boolean
  error?: string | null
  purpose: string
  /** The engine in use now: the one the next chat turn would use. */
  provider: string | null
  egress_host?: string | null
  /** That host is this computer. */
  local?: boolean
  model?: string | null
  /** ADR-087: the consent covers this provider, any model in this chain. */
  chain?: string[]
  source_ids: string[]
  count: number
  head_chars: number
  scope: string
  /** One run is cut into batches of batch_size sources; each batch is one model call plus up to retries_per_batch. */
  batch_size: number
  batches: number
  retries_per_batch: number
  /** How many calls name the new regions: one for each job of this run, or 0. */
  naming_calls?: number
  /** The most model calls this run may make: naming_calls + batches x (1 + retries_per_batch). The grant is for this many, or fewer when the person says so. */
  max_calls: number
  /** Batches of a stopped run that this press sends again although their request may already be charged. */
  resend_batches?: number
  /** How many of the sources this press sends a model was asked about before without giving a suggestion. */
  asked_before?: number
  /** How many requests left before with a source of this press. The consent names it: a larger number refuses the press. */
  asked_times?: number
  /** Unassigned sources no run can send now: a request with them is out, or the file of their collection cannot be read. */
  busy?: number
  /** Sources of this run whose file cannot be read now. The same job sends them later. */
  unread?: number
  /** Sources asked before that wait until every other source was asked once. */
  later?: number
  /** Sources behind the limit of one run that no job of `held` has. A later press takes them. */
  over?: number
  /** The stopped job whose saved answers only have to be written: a press or its retry sends nothing. */
  saved_job?: string | null
  /** Sources another unfinished organise job holds. This run leaves them out, and every count above covers only the rest. */
  held?: { source_id: string; job_id: string; job_state: LibraryJob['state']; retryable?: boolean; resend_batches?: number; asked_before?: number; asked_times?: number }[]
  /** Sources whose suggestion the Owner rejected: organise runs leave them out until asked again or changed. */
  excluded_ids?: string[]
}

export async function runtimeLibraryReorgPreview(): Promise<ReorgPreview> {
  return fetchJson<ReorgPreview>('/v1/library/reorganize/preview')
}

/** The next organise run includes this rejected source again. */
export async function runtimeLibraryAskAgain(sourceId: string): Promise<void> {
  await fetchJson('/v1/library/reorganize/ask-again', { method: 'POST', body: JSON.stringify({ source_id: sourceId }) })
}

/** ADR-087: the consent names the purpose, the provider, its model chain, the exact source set and how often it was sent before. */
function libraryConsent(preview: ReorgPreview) {
  const engine = preview.chain ? { chain: preview.chain } : { model: preview.model ?? null }
  return { purpose: preview.purpose, provider: preview.provider, egress_host: preview.egress_host, ...engine, scope: preview.scope, asked_times: preview.asked_times }
}

/** LIBRARY-JOBS-001: an Owner grant for one organize run, from the preview the Owner saw, for at most `maxCalls` calls.
 * `standing`: the standing grant gives it, so no consent for this run is sent. */
export async function runtimeLibraryGrant(preview: ReorgPreview, maxCalls: number, standing = false): Promise<{ id: string }> {
  const consent = standing ? { standing: true, scope: preview.scope, asked_times: preview.asked_times } : libraryConsent(preview)
  const body = await fetchJson<{ grant: { id: string } }>('/v1/library/grants', {
    method: 'POST', body: JSON.stringify({ consent, max_calls: maxCalls, ttl_hours: 24 }),
  })
  return body.grant
}

export async function runtimeLibraryJobStart(grantId: string): Promise<LibraryJob> {
  const body = await fetchJson<{ job: LibraryJob }>('/v1/library/jobs', { method: 'POST', body: JSON.stringify({ grant_id: grantId }) })
  return body.job
}

export async function runtimeLibraryJob(id: string): Promise<LibraryJob> {
  const body = await fetchJson<{ job: LibraryJob }>(`/v1/library/jobs/${encodeURIComponent(id)}`)
  return body.job
}

export async function runtimeLibraryJobs(): Promise<LibraryJob[]> {
  const body = await fetchJson<{ jobs: LibraryJob[] }>('/v1/library/jobs')
  return body.jobs
}

export async function runtimeLibraryJobCancel(id: string): Promise<LibraryJob> {
  const body = await fetchJson<{ job: LibraryJob }>(`/v1/library/jobs/${encodeURIComponent(id)}/cancel`, { method: 'POST', body: '{}' })
  return body.job
}

/** Goes on with a stopped job under its own grant. A batch whose outcome is unknown is sent, and charged, again.
 * `askedTimes`: the number the screen showed; 409 consent_mismatch when it grew since. */
export async function runtimeLibraryJobRetry(id: string, askedTimes?: number): Promise<LibraryJob> {
  const body = await fetchJson<{ job: LibraryJob }>(`/v1/library/jobs/${encodeURIComponent(id)}/retry`, { method: 'POST', body: JSON.stringify({ asked_times: askedTimes }) })
  return body.job
}

export async function runtimeLibraryProposals(): Promise<LibraryProposal[]> {
  const body = await fetchJson<{ proposals: LibraryProposal[] }>('/v1/library/proposals')
  return body.proposals
}

/** Accepts one new-region group of the weekly review: the region is formed and every source of the group placed there. No title is applied. */
export async function runtimeLibraryAcceptGroup(name: string): Promise<{ region_id: string | null; placed: string[]; stale: string[] }> {
  return fetchJson('/v1/library/proposals/groups/accept', { method: 'POST', body: JSON.stringify({ name }) })
}

/** Moves a source to an existing region: one Owner placement. 404 region_not_found when the region is gone. */
export async function runtimeLibraryMoveRegion(id: string, regionId: string): Promise<void> {
  await fetchJson(`/v1/library/sources/${encodeURIComponent(id)}/region`, { method: 'POST', body: JSON.stringify({ region_id: regionId }) })
}
