/**
 * Sai Core local runtime client.
 *
 * Browser → local runtime → SaiCore → ModelRouter
 * Never send provider credentials from the browser.
 *
 * Default: page origin in built UI; http://127.0.0.1:8787 in Vite development.
 * Override: VITE_SAI_API — an absolute origin, or a same-origin path such as
 * `/api` that the dev proxy (vite.config.ts) or the hosting server forwards.
 * Start: python -m sai.runtime.server --live-prefer
 */

import {
  noteRuntimeReachable,
  noteRuntimeUnreachable,
} from './runtimeConnection'

import { filenameHeader, type AttachmentReceipt, type EgressRoute } from '../features/home/attachments/model'
import type { Collection, Route } from '../features/sai-home/collection/model'
import { parseLibraryTree, withPlace, type EssenceConflict, type LibraryJob, type LibraryPage, type LibraryProposal, type LibrarySource, type LibraryTree, type SentenceEvidence } from '../features/sai-home/knowledge/library/model'
export type { AttachmentReceipt, EgressRoute } from '../features/home/attachments/model'

const DEFAULT_BASE = import.meta.env.DEV ? 'http://127.0.0.1:8787' : window.location.origin

const BASE = (
  import.meta.env.VITE_SAI_API?.trim() || DEFAULT_BASE
).replace(/\/$/, '')

const SANDBOX_KEY = 'sai.sandbox'

/** The stored sandbox port, or null when storage is missing, blocked or holds no valid port. */
export function readSandboxPort(storage: Pick<Storage, 'getItem'> | undefined): number | null {
  try {
    const raw = storage?.getItem(SANDBOX_KEY)
    const n = raw ? Number(raw) : NaN
    return Number.isInteger(n) && n > 0 && n < 65536 ? n : null
  } catch {
    return null
  }
}

function pageStorage(): Storage | undefined {
  try {
    return globalThis.localStorage
  } catch {
    return undefined
  }
}

// Read once per page load: another tab entering or leaving the sandbox must not move this tab's calls.
let currentSandboxPort = readSandboxPort(pageStorage())

/** The sandbox runtime's port while this tab is in sandbox mode (ADR-069), else null. Fixed for the page load. */
export function sandboxPort(): number | null {
  return currentSandboxPort
}

/** Enter (port) or leave (null) sandbox mode for this viewer. The caller reloads the page. */
export function setSandboxPort(port: number | null): void {
  currentSandboxPort = port
  try {
    if (port) localStorage.setItem(SANDBOX_KEY, String(port))
    else localStorage.removeItem(SANDBOX_KEY)
  } catch {
    /* storage blocked: sandbox mode cannot be kept, the person's runtime stays */
    currentSandboxPort = null
  }
}

/** True when a `storage` event from another tab changed sandbox mode away from this tab's mode. */
export function sandboxChangedElsewhere(key: string | null, storage: Pick<Storage, 'getItem'> | undefined): boolean {
  return (key === SANDBOX_KEY || key === null) && readSandboxPort(storage) !== currentSandboxPort
}

// Another tab switched modes: reload so this tab follows instead of writing to the wrong runtime.
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('storage', (e) => {
    if (sandboxChangedElsewhere(e.key, pageStorage())) window.location.reload()
  })
}

/** A localStorage key for per-person UI state: sandbox mode keeps its own copy, so nothing crosses modes. */
export function modeKey(key: string): string {
  return sandboxPort() === null ? key : `sai.sandbox:${key}`
}

/** Every runtime call goes through this: the sandbox while sandbox mode is on, the person's runtime otherwise. */
export function getRuntimeApiBase(): string {
  const port = sandboxPort()
  return port ? `http://127.0.0.1:${port}` : BASE
}

export function isRuntimeApiConfigured(): boolean {
  return Boolean(BASE)
}

export type RuntimeSelectedContext = {
  type: string
  id: string
  label: string
  summary?: string
  metadata?: Record<string, unknown>
}

export type RuntimeEvent = {
  event_id: string
  run_id: string
  request_id?: string
  event_type: string
  timestamp: string
  source: string
  status?: string
  entity_ref?: { type: string; id: string }
  safe_metadata?: Record<string, unknown>
  sequence: number
}

export type RuntimeChatResponse = {
  ok: boolean
  response: {
    run_id: string
    text: string
    status: string
    provider?: string
    model?: string
    capability?: string
    degraded?: boolean
    development_fallback?: boolean
    warnings?: string[]
    errors?: string[]
    metadata?: Record<string, unknown>
  }
  events?: RuntimeEvent[]
  run_summary?: Record<string, unknown>
  /** RUNTIME-DURABILITY-001: present when the send carried a client_turn_id. */
  turn?: TurnState
}

/** Where one logical send stands (RUNTIME-DURABILITY-001) — ids and states only. */
export type TurnState = {
  client_turn_id: string
  turn_id: string
  thread_id: string
  user_message_id: string
  assistant_message_id: string | null
  run_id: string | null
  state: 'USER_PERSISTED' | 'POST_TURN_PENDING' | 'POST_TURN_FAILED' | 'COMPLETE'
  post_turn_status: 'not_started' | 'not_applicable' | 'queued' | 'running' | 'succeeded' | 'failed' | 'missing' | 'enqueue_failed'
  reconciliation_needed: boolean
  cognition_job_id: string | null
  cognition_job_reused: boolean
  replayed: boolean
}

/** A runtime answer that was not 2xx. `status` and the runtime's stable
 *  `code` let callers tell a definite refusal (4xx) from an unknown outcome. */
export class RuntimeHttpError extends Error {
  status: number
  code: string | null

  constructor(status: number, code: string | null) {
    super(`runtime HTTP ${status}`)
    this.status = status
    this.code = code
  }
}

/**
 * Which common:errors.* line explains a failed request (UIUX-FIX-COPY-001).
 * No HTTP answer means Sai is not reachable; an answer names what went wrong.
 */
export function failureKey(err: unknown): 'errors.unreachable' | 'errors.forbidden' | 'errors.notFound' | 'errors.failed' {
  if (!(err instanceof RuntimeHttpError)) return 'errors.unreachable'
  if (err.status === 403) return 'errors.forbidden'
  if (err.status === 404) return 'errors.notFound'
  return 'errors.failed'
}

async function httpError(res: Response): Promise<RuntimeHttpError> {
  let code: string | null = null
  try {
    code = ((await res.json()) as { error?: string }).error ?? null
  } catch {
    /* not JSON */
  }
  return new RuntimeHttpError(res.status, code)
}

async function fetchJson<T>(path: string, init?: RequestInit, base = getRuntimeApiBase()): Promise<T> {
  try {
    const res = await fetch(`${base}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers || {}),
      },
    })
    // Any HTTP response means the browser reached the runtime process.
    noteRuntimeReachable()
    if (!res.ok) {
      throw await httpError(res)
    }
    return res.json() as Promise<T>
  } catch (err) {
    if (err instanceof Error && err.message.startsWith('runtime HTTP ')) {
      throw err
    }
    noteRuntimeUnreachable()
    throw err
  }
}

export async function runtimeStatus(): Promise<Record<string, unknown>> {
  return fetchJson('/v1/status')
}

export async function runtimeChat(
  input: string,
  opts?: {
    capability?: string
    selected_context?: RuntimeSelectedContext
    locale?: string
    /** Force ModelRouter provider, e.g. "openai" | "anthropic" | "mock" */
    provider?: string
    metadata?: Record<string, unknown>
    /** Append to an existing conversation thread; omit to start a new one. */
    thread_id?: string
    /** RUNTIME-CHAT-003A: scoped handles of uploads to read with this turn. */
    attachment_ids?: string[]
    /** RUNTIME-CHAT-003D: the image routes the person approved for this turn. */
    vision_consent?: EgressRoute[]
    /** RUNTIME-DURABILITY-001: one id per intentional send, reused only to retry that send. */
    client_turn_id?: string
    /** LIVING-004B (I3): the one-shot Research switch, for this send only. */
    research_mode?: boolean
    /** LIVING-004C: the per-run web-search grant (the person chose it for this send). */
    search_consent?: SearchConsentGrant
  },
): Promise<RuntimeChatResponse> {
  const metadata = { ...(opts?.metadata || {}) }
  if (opts?.provider) metadata.provider = opts.provider
  return fetchJson('/v1/chat', {
    method: 'POST',
    body: JSON.stringify({
      input,
      capability: opts?.capability,
      selected_context: opts?.selected_context,
      locale: opts?.locale,
      provider: opts?.provider,
      thread_id: opts?.thread_id,
      attachment_ids: opts?.attachment_ids?.length ? opts.attachment_ids : undefined,
      vision_consent: opts?.vision_consent,
      client_turn_id: opts?.client_turn_id,
      research_mode: opts?.research_mode ? true : undefined,
      search_consent: opts?.search_consent,
      metadata,
    }),
  })
}

/** RUNTIME-DURABILITY-001: the runtime's own answer to "did my send arrive?".
 *  Throws RuntimeHttpError 404 when it did not (in this thread's scope). */
export async function runtimeTurn(clientTurnId: string, threadId?: string | null): Promise<TurnState> {
  const q = threadId ? `?thread_id=${encodeURIComponent(threadId)}` : ''
  return (await fetchJson<{ turn: TurnState }>(`/v1/turns/${encodeURIComponent(clientTurnId)}${q}`)).turn
}

/* --- attachments (RUNTIME-CHAT-003A/003D) -------------------------------- */

/** Raw bytes to the local runtime: stored, not read (reading is the chat turn). */
export async function runtimeUploadAttachment(file: Blob, name: string, signal?: AbortSignal): Promise<AttachmentReceipt> {
  let res: Response
  try {
    res = await fetch(`${getRuntimeApiBase()}/v1/attachments`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream', 'X-Sai-Filename': filenameHeader(name) },
      body: file,
      signal,
    })
  } catch (err) {
    noteRuntimeUnreachable()
    throw err
  }
  noteRuntimeReachable()
  if (!res.ok) throw await httpError(res)
  return ((await res.json()) as { attachment: AttachmentReceipt }).attachment
}

/** INTAKE-COLLECTION-001: one collection (folder, zip or multi-file drop). Types in features/sai-home/collection/model. */
export async function runtimeCreateCollection(name: string): Promise<Collection> {
  return (await fetchJson<{ collection: Collection }>('/v1/collections', { method: 'POST', body: JSON.stringify({ name }) })).collection
}

/** One file of a collection, through the attachment upload path. `path` is its place inside the collection, never a disk path. */
export async function runtimeUploadCollectionFile(collectionId: string, path: string, file: Blob, signal?: AbortSignal, source?: 'instagram'): Promise<void> {
  let res: Response
  try {
    res = await fetch(`${getRuntimeApiBase()}/v1/attachments`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/octet-stream', 'X-Sai-Collection': collectionId, 'X-Sai-Path': encodeURIComponent(path),
        ...(source ? { 'X-Sai-Source': source } : {}),
      },
      body: file,
      signal,
    })
  } catch (err) {
    noteRuntimeUnreachable()
    throw err
  }
  noteRuntimeReachable()
  if (!res.ok) throw await httpError(res)
}

const collectionPost = async (id: string, action: string, body: object): Promise<Collection> =>
  (await fetchJson<{ collection: Collection }>(`/v1/collections/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify(body) })).collection

export const runtimeCollectionInventory = (id: string) => collectionPost(id, 'inventory', {})
/**
 * Inventory if still open, then activate every Knowledge file. Personal files stay unconfirmed.
 * `grantId` (INTAKE-GROWTH-CONSENT-001 / LIB-ACTIVATE-GROWTH-GRANT-001): grow under that grant; omit to shelf with no growth.
 */
export async function runtimeReleaseCollection(
  id: string, grantId?: string,
): Promise<{ collection: Collection; failed: { path: string; error: string }[]; growth?: { ran: boolean; no_change_reason?: string }[] }> {
  return fetchJson(`/v1/collections/${encodeURIComponent(id)}/release`, {
    method: 'POST', body: JSON.stringify(grantId ? { grant_id: grantId } : {}),
  })
}
export const runtimeConfirmCollection = (id: string, routes: Record<string, Route>) => collectionPost(id, 'confirm', { routes })
/** Activation is the Owner's step (LIVING-003): all Knowledge files, or one folder. */
export async function runtimeActivateCollection(id: string, folder?: string, grantId?: string): Promise<{ collection: Collection; activated: string[] }> {
  const body = { ...(folder === undefined ? {} : { folder }), ...(grantId ? { grant_id: grantId } : {}) }
  return fetchJson(`/v1/collections/${encodeURIComponent(id)}/activate`, { method: 'POST', body: JSON.stringify(body) })
}

/**
 * LIB-ACTIVATE-GROWTH-GRANT-001 (ADR-087): what growing from these staged runs would send, and to which
 * provider. Sends nothing. Without a grant made from this preview, activation grows no Knowledge.
 */
export interface ActivateGrowthPreview {
  ok: boolean
  error?: string | null
  purpose: string
  provider: string | null
  model?: string | null
  /** ADR-087: the grant covers this provider, any model in this chain. */
  chain: string[]
  /** Staging run ids with the content hash the grant covers. */
  sources: { id: string; content_hash: string }[]
  run_ids: string[]
  count: number
  /** One growth request per source. */
  max_calls: number
  /** Token cap for the whole grant: count × tokens_per_source by default; the Owner may lower it. Older runtimes omit it. */
  max_tokens?: number
  tokens_per_source?: number
  /** 'free_quota' when Sai has no price for this provider (no price table: shown as 免費額度 / Free quota). */
  money?: 'free_quota' | string
  /** Money cap and the Owner's price, when a preview carries them (the grant passes them on). */
  max_cost_usd?: number | null
  price_per_mtok_usd?: number | null
  scope: string
}

export async function runtimeActivateGrowthPreview(runIds: string[]): Promise<ActivateGrowthPreview> {
  return fetchJson<ActivateGrowthPreview>('/v1/library/activate-growth/preview', { method: 'POST', body: JSON.stringify({ run_ids: runIds }) })
}

/** An Owner grant for growing from exactly these sources, from the preview the Owner saw. */
export const ACTIVATE_GROWTH_TOKENS_PER_SOURCE = 30_000

export async function runtimeActivateGrowthGrant(
  preview: ActivateGrowthPreview, opts?: { max_tokens?: number },
): Promise<{ id: string }> {
  const consent = { purpose: preview.purpose, provider: preview.provider, chain: preview.chain, scope: preview.scope, sources: preview.sources }
  // The same budget numbers the consent card showed: calls, token cap, 24 hours (and money, when the preview has it).
  const budget = {
    max_calls: preview.max_calls,
    max_tokens: opts?.max_tokens ?? preview.max_tokens ?? preview.count * ACTIVATE_GROWTH_TOKENS_PER_SOURCE,
    ttl_hours: 24,
    ...(preview.max_cost_usd != null && preview.price_per_mtok_usd != null
      ? { max_cost_usd: preview.max_cost_usd, price_per_mtok_usd: preview.price_per_mtok_usd } : {}),
  }
  const body = await fetchJson<{ grant: { id: string } }>('/v1/library/grants', { method: 'POST', body: JSON.stringify({ consent, ...budget }) })
  return body.grant
}

export interface RetrievalGrant {
  id: string
  expires_at: string
  max_tokens: number
  used_calls: number
  used_tokens_est: number
}

/** What a semantic-retrieval grant would allow, and the state of the one the person gave (GET /v1/library/retrieval). */
export interface LibraryRetrieval {
  purpose: string
  provider: string
  models: string[]
  egress_host: string
  /** The host is Sai's own retrieval server, not a model vendor. */
  self_hosted: boolean
  scope: { passages: number; chars: number }
  index: { rows: number; pending: number }
  grant: RetrievalGrant | null
  /** quota_exhausted, missing_key, or timeout while hybrid retrieval is down. Null on a working hybrid grant. */
  fallback?: string | null
  /** Why turns stay lexical although a grant was given (expired, spent, or the service changed); null otherwise. */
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
    && typeof b.self_hosted === 'boolean'
    && (b.grant === null || (str(g.id) && str(g.expires_at) && num(g.max_tokens) && num(g.used_tokens_est)))
  if (!ok) throw new Error('library retrieval: unexpected shape')
  return b as unknown as LibraryRetrieval
}

/** The consent is exactly what the preview showed; a 409 consent_mismatch means the service changed since. */
export async function runtimeLibraryRetrievalGrant(preview: LibraryRetrieval): Promise<RetrievalGrant> {
  const { purpose, provider, models, egress_host } = preview
  const body = await fetchJson<{ grant: RetrievalGrant }>('/v1/library/grants', {
    method: 'POST', body: JSON.stringify({ consent: { purpose, provider, models, egress_host } }),
  })
  return body.grant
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

export async function runtimeLibrarySources(
  query: { q?: string; active?: boolean | 'shelf' } = {},
): Promise<{ sources: LibrarySource[]; search: LibrarySearchMeta | null }> {
  const params = new URLSearchParams()
  if (query.q) params.set('q', query.q)
  if (query.active === true) params.set('active', '1')
  if (query.active === false || query.active === 'shelf') params.set('active', 'shelf')
  const qs = params.toString()
  const body = await fetchJson<{ sources: LibrarySource[]; search?: LibrarySearchMeta }>(
    `/v1/library/sources${qs ? `?${qs}` : ''}`,
  )
  return { sources: body.sources.map(withPlace), search: body.search ?? null }
}

export async function runtimeLibrarySource(id: string): Promise<LibraryPage> {
  const body = await fetchJson<{ source: LibraryPage }>(`/v1/library/sources/${encodeURIComponent(id)}`)
  return withPlace(body.source)
}

export interface RefinePreview {
  ok: boolean
  error?: string | null
  purpose: string
  provider: string | null
  model: string | null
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
  label?: 'INSUFFICIENT'
  reason?: string | null
  blocks: RefinedBlock[]
}

export interface RefinedDocument {
  v: number
  id: string
  sources: { id: string; content_hash: string | null }[]
  source_id?: string
  content_hash?: string
  pipeline: string
  provider: string | null
  model: string | null
  chain?: string[]
  at?: string
  status: string
  ok?: boolean
  partial?: boolean
  /** skipped: no model call (clear structure); the reply carries rule, outline and the id of the 不需提煉 draft kept for it. */
  /** as_is: 「不需提煉」, the source as it is, no model call. */
  mode?: 'rebuild' | 'skipped' | 'as_is'
  refined_id?: string | null
  rule?: RefinePreview['rule']
  outline?: RefineOutlineItem[]
  key_points?: RefinedParagraph[]
  /** refine/2: sections. refine/1 rows (stale) keep paragraphs. */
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

/** `override`: 「仍要提煉」 on a source the gate skipped; the consent then names the full call count. */
export async function runtimeLibraryRefine(id: string, preview: RefinePreview, override = false): Promise<RefinedDocument> {
  const consent = {
    purpose: preview.purpose,
    provider: preview.provider,
    model: preview.model,
    chain: preview.chain,
    scope: preview.scope,
    windows: preview.windows,
    calls: override ? preview.override_calls ?? preview.windows : preview.calls,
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
  /** Per source: the as-is 提煉稿 id, or why it was not marked (has_refined, no_text, not_found). */
  sources: Record<string, { ok: boolean; id: string | null; error: string | null }>
}

/** 「不需提煉」: each source becomes its own 提煉稿 as is. No model call, so no consent. */
export async function runtimeLibraryKeepAsIs(sourceIds: string[]): Promise<KeepAsIsResult> {
  return fetchJson<KeepAsIsResult>('/v1/library/refined/as-is', {
    method: 'POST',
    body: JSON.stringify({ source_ids: sourceIds }),
  })
}

/** Hides one 提煉稿 (also the undo of 「不需提煉」). Returns the draft the source shows now, if any. */
export async function runtimeLibraryRefinedDelete(id: string): Promise<{ refined: RefinedDocument | null }> {
  const body = await fetchJson<{ refined: RefinedDocument | null }>(`/v1/library/refined/${encodeURIComponent(id)}`, { method: 'DELETE' })
  return { refined: body.refined ?? null }
}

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
}

/** An essence target: chosen sources, or a region by id (SAI-383). */
export interface EssenceTarget {
  source_ids?: string[]
  region_id?: string
}

export async function runtimeEssence(body: EssenceTarget & { question?: string; language?: string }): Promise<EssenceResult> {
  const result = await fetchJson<EssenceResult>('/v1/essence', { method: 'POST', body: JSON.stringify(body) })
  claimsChanged()
  return result
}

/** The last saved essence for a region or a source set, or null. Never calls a model. */
export async function runtimeEssenceSaved(target: EssenceTarget & { language?: string }): Promise<EssenceResult | null> {
  const params = new URLSearchParams()
  if (target.source_ids?.length) params.set('source_ids', target.source_ids.join(','))
  else if (target.region_id) params.set('region_id', target.region_id)
  // Only a result in the screen language comes back.
  if (target.language) params.set('language', target.language)
  const body = await fetchJson<{ essence: EssenceResult | null }>(`/v1/essence?${params.toString()}`)
  return body.essence ?? null
}

/** The stored upload of one library source. `inline` is false for types that must download (HTML and others). */
export async function runtimeLibraryOriginal(id: string, base = getRuntimeApiBase()): Promise<{ blob: Blob; name: string; inline: boolean }> {
  const res = await fetch(`${base}/v1/library/sources/${encodeURIComponent(id)}/original`)
  noteRuntimeReachable()
  if (!res.ok) throw await httpError(res)
  const disposition = res.headers.get('Content-Disposition') ?? ''
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1]
  let name = 'original'
  try { if (encoded) name = decodeURIComponent(encoded) } catch { /* keep the fallback name */ }
  return { blob: await res.blob(), name, inline: disposition.toLowerCase().startsWith('inline') }
}

/** One-way folder copy of originals, plus the zip of the same shape. */
export interface ArchiveStatus {
  enabled: boolean
  path: string
  default_path: string
  path_is_default: boolean
  /** The ledger was damaged and its folder could not be read: the person must choose a folder again. */
  needs_path?: boolean
  last_error: string
  /** Files the person changed at the path Sai uses now. */
  modified: string[]
  /** Files the person changed that stay at an old path after their source moved or was withdrawn. */
  kept?: string[]
  blocked: string[]
}

export async function runtimeArchive(): Promise<ArchiveStatus> {
  return fetchJson<ArchiveStatus>('/v1/library/archive')
}

export async function runtimeSetArchive(change: { enabled?: boolean; path?: string }): Promise<ArchiveStatus> {
  return fetchJson<ArchiveStatus>('/v1/library/archive', { method: 'POST', body: JSON.stringify(change) })
}

export async function runtimeArchiveZip(): Promise<Blob> {
  const res = await fetch(`${getRuntimeApiBase()}/v1/library/archive.zip`)
  noteRuntimeReachable()
  if (!res.ok) throw await httpError(res)
  return res.blob()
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

export async function runtimeLibraryDelete(id: string, confirm = false): Promise<LibraryDeleteImpact> {
  return fetchJson<LibraryDeleteImpact>(`/v1/library/sources/${encodeURIComponent(id)}/delete`,
    confirm ? { method: 'POST', body: JSON.stringify({ confirm: true }) } : undefined)
}

export async function runtimeLibraryAlias(id: string, alias: string): Promise<{ id: string; alias: string; source_id: string }> {
  const body = await fetchJson<{ alias: { id: string; alias: string; source_id: string } }>(
    `/v1/library/sources/${encodeURIComponent(id)}/aliases`,
    { method: 'POST', body: JSON.stringify({ alias }) },
  )
  return body.alias
}

/** LIBRARY-REORG-001. `consent` is the Owner's press of the button that says what is sent. */
/** What one organize call would send, and to which provider (ADR-081). Sends nothing. */
export interface ReorgPreview {
  ok: boolean
  error?: string | null
  purpose: string
  /** The engine in use now: the one the next chat turn would use. */
  provider: string | null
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
  /** The most model calls this run may make: batches x (1 + retries_per_batch). The grant is made for exactly this. */
  max_calls: number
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

/** ADR-087: the consent names the purpose, the provider, its model chain and the exact source set. */
function libraryConsent(preview: ReorgPreview) {
  const engine = preview.chain ? { chain: preview.chain } : { model: preview.model ?? null }
  return { purpose: preview.purpose, provider: preview.provider, ...engine, scope: preview.scope }
}

/** LIBRARY-JOBS-001: an Owner grant for one organize run, from the preview the Owner saw: exactly the calls it named. */
export async function runtimeLibraryGrant(preview: ReorgPreview): Promise<{ id: string }> {
  const consent = libraryConsent(preview)
  const body = await fetchJson<{ grant: { id: string } }>('/v1/library/grants', {
    method: 'POST', body: JSON.stringify({ consent, max_calls: preview.max_calls, ttl_hours: 24 }),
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

/** Owner retry. `grantId` attaches a new grant (for example when the old one has no calls left). */
export async function runtimeLibraryJobRetry(id: string, grantId?: string): Promise<LibraryJob> {
  const body = await fetchJson<{ job: LibraryJob }>(`/v1/library/jobs/${encodeURIComponent(id)}/retry`, {
    method: 'POST', body: JSON.stringify(grantId ? { grant_id: grantId } : {}),
  })
  return body.job
}

/** DOMAIN-REPORT-P0-001: what one Domain report would use and send. Sends nothing. */
export interface DomainReportPreview {
  purpose: 'domain_report'
  domain_id: string
  domain: string
  question: string
  question_auto: boolean
  providers: { provider: string; models: string[]; egress_host: string }[]
  scope: string
  search: { provider: string | null; egress_host: string | null; max_searches: number; window: string; available: boolean }
  budget: { max_calls: number; max_tokens: number; max_cost_usd: number; deadline_minutes: number }
  sends: string
  /** Non-empty: the report cannot start (for example SEARCH_UNAVAILABLE). */
  blocked: string[]
}

export interface DomainReportSource { cite_id: string; title: string; url: string; publisher?: string; published_at?: string | null }
export interface DomainReportClaim {
  claim_id: string
  text: string
  verdict_zh: string
  cite_ids: string[]
  supporting: { cite_id: string; quote: string }[]
  challenging: { cite_id: string; quote: string }[]
}
export interface DomainReportSummary { id: string; domain_id: string; version: number; job_id: string; question: string; created_at: string; mock: boolean }
export interface DomainReport extends DomainReportSummary { markdown: string; claims: DomainReportClaim[]; sources: DomainReportSource[] }

export async function runtimeDomainReportPreview(domainId: string, question: string): Promise<DomainReportPreview> {
  const body = await fetchJson<{ preview: DomainReportPreview }>('/v1/domain-reports/preview', {
    method: 'POST', body: JSON.stringify({ domain_id: domainId, question }),
  })
  return body.preview
}

/** The grant repeats what the Owner saw; a 409 means the preview changed. Cost cap only with a stated price. */
export async function runtimeDomainReportStart(p: DomainReportPreview, pricePerMtok?: number): Promise<LibraryJob> {
  const consent = { purpose: p.purpose, domain_id: p.domain_id, question: p.question, scope: p.scope, providers: p.providers, search: p.search }
  const cost = pricePerMtok ? { max_cost_usd: p.budget.max_cost_usd, price_per_mtok_usd: pricePerMtok } : {}
  const grant = await fetchJson<{ grant: { id: string } }>('/v1/library/grants', { method: 'POST', body: JSON.stringify({ consent, ...cost }) })
  return runtimeLibraryJobStart(grant.grant.id)
}

export async function runtimeDomainReports(domainId: string): Promise<DomainReportSummary[]> {
  const body = await fetchJson<{ reports: DomainReportSummary[] }>(`/v1/domain-reports?domain_id=${encodeURIComponent(domainId)}`)
  return body.reports
}

export async function runtimeDomainReport(id: string): Promise<DomainReport> {
  const body = await fetchJson<{ report: DomainReport }>(`/v1/domain-reports/${encodeURIComponent(id)}`)
  return body.report
}

export async function runtimeLibraryProposals(): Promise<LibraryProposal[]> {
  const body = await fetchJson<{ proposals: LibraryProposal[] }>('/v1/library/proposals')
  return body.proposals
}

/** Accept or skip one proposal. A 409 means it went stale (the shelf changed) and nothing was applied. */
export async function runtimeLibraryDecide(id: string, decision: 'accept' | 'reject'): Promise<void> {
  await fetchJson(`/v1/library/proposals/${encodeURIComponent(id)}/${decision}`, { method: 'POST', body: '{}' })
}

/** over_cap: proposal id -> region_full; those stay pending. */
export async function runtimeLibraryAcceptAll(): Promise<{ accepted: LibraryProposal[]; stale: string[]; over_cap?: Record<string, string> }> {
  return fetchJson('/v1/library/proposals/accept-all', { method: 'POST', body: '{}' })
}

/** Moves a source to an existing region: one Owner placement. 404 region_not_found when the region is gone. */
export async function runtimeLibraryMoveRegion(id: string, regionId: string): Promise<void> {
  await fetchJson(`/v1/library/sources/${encodeURIComponent(id)}/region`, { method: 'POST', body: JSON.stringify({ region_id: regionId }) })
}

export async function runtimeAttachment(id: string): Promise<AttachmentReceipt> {
  return (await fetchJson<{ attachment: AttachmentReceipt }>(`/v1/attachments/${encodeURIComponent(id)}`)).attachment
}

export async function runtimeDeleteAttachment(id: string): Promise<void> {
  await fetchJson(`/v1/attachments/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

/** A sanitized server thumbnail (never the uploaded bytes) as a Blob. */
export async function runtimeAttachmentPreview(id: string, signal?: AbortSignal): Promise<Blob> {
  const res = await fetch(`${getRuntimeApiBase()}/v1/attachments/${encodeURIComponent(id)}/preview`, { signal })
  if (!res.ok) throw await httpError(res)
  return res.blob()
}

/* --- conversations (PHASE2-FOUNDATION-001) ------------------------------- */

export type ConversationThread = {
  id: string
  workspace_id: string
  title: string
  created_at: string
  updated_at: string
  status: 'ACTIVE' | 'ARCHIVED' | string
  message_count?: number
  metadata?: Record<string, unknown>
}

export type Citation = {
  id: string
  display_id?: string
  cite_id?: string
  title: string
  snippet?: string
  source_type?: string
  source_ref?: string | null
  source_id?: string | null
  url?: string | null
  provider?: string | null
  label?: string
  object_id?: string | null
  /** KNOWLEDGE-TRUST-001: 未驗證來源 / 模型轉錄 … — never implies truth. */
  source_label?: string
  /** RUNTIME-CHAT-002: a link Sai read in this turn. */
  read_now?: boolean
  /** RUNTIME-CHAT-003B/C: an attached file's entry — page (PDFs only, real), and
   *  for an image which model-derived representation this is. */
  attachment?: boolean
  page?: number | null
  representation?: 'text' | 'ocr' | 'vision_description' | null
  authority?: string | null
  /** SAI-V4-PRODUCTION-M2: one of the person's highlights recalled for this turn. */
  excerpt?: boolean
  excerpt_id?: string
  thread_id?: string | null
  message_id?: string | null
  quote_origin?: ExcerptQuoteOrigin
}

/** RUNTIME-CHAT-003B/C: what the runtime did with one attachment in one turn. */
export type AttachmentRead = {
  attachment_id: string
  display_name: string
  kind: string
  status: 'READ' | 'UNREAD' | 'IMAGE'
  failure_code?: string | null
  reused?: boolean
  page_count?: number | null
  pages_shown?: number[]
  truncated?: boolean
  representations?: string[]
  vision?: {
    provider?: string | null
    model?: string | null
    egress_host?: string | null
    image_kind?: string | null
    ocr_state?: string | null
    attempts?: { provider: string; model: string; egress_host: string | null; sent: boolean; outcome: string; error_code?: string | null }[]
  }
}

/** RUNTIME-CHAT-002 — what Sai did with a link in one turn (no page text). */
export type ReadSourceSummary = {
  url: string
  kind: 'web' | 'youtube'
  status: 'READ' | 'METADATA_ONLY' | 'FAILED'
  host: string
  title?: string | null
  channel?: string | null
  failure_code?: string | null
  truncated?: boolean
  total_chars?: number
  chars?: number
  authority?: string
  transcript?: { method?: string | null; authority?: string | null } | null
}

export type ConversationMessage = {
  id: string
  thread_id: string
  workspace_id: string
  role: 'USER' | 'ASSISTANT' | string
  content: string
  created_at: string
  run_id?: string | null
  metadata?: Record<string, unknown> & {
    truncated?: boolean
    citations?: Citation[]
    growth_receipt?: unknown
  }
}

export type ConversationThreadDetail = ConversationThread & {
  messages: ConversationMessage[]
}

export async function runtimeListThreads(limit = 50): Promise<ConversationThread[]> {
  const data = await fetchJson<{ threads: ConversationThread[] }>(
    `/v1/conversations?status=ACTIVE&limit=${limit}`,
  )
  return data.threads || []
}

export async function runtimeGetThread(threadId: string): Promise<ConversationThreadDetail> {
  const data = await fetchJson<{ thread: ConversationThreadDetail }>(
    `/v1/conversations/${encodeURIComponent(threadId)}`,
  )
  return data.thread
}

/** Reopen: rebuilds the runtime's bounded session from the thread's tail. */
export async function runtimeOpenThread(threadId: string): Promise<ConversationThreadDetail> {
  const data = await fetchJson<{ thread: ConversationThreadDetail }>(
    `/v1/conversations/${encodeURIComponent(threadId)}/open`,
    { method: 'POST', body: '{}' },
  )
  return data.thread
}

export async function runtimeNewThread(): Promise<ConversationThread> {
  const data = await fetchJson<{ thread: ConversationThread }>('/v1/conversations', {
    method: 'POST',
    body: '{}',
  })
  return data.thread
}

export async function runtimeArchiveThread(threadId: string): Promise<ConversationThread> {
  const data = await fetchJson<{ thread: ConversationThread }>(
    `/v1/conversations/${encodeURIComponent(threadId)}`,
    { method: 'PATCH', body: JSON.stringify({ status: 'ARCHIVED' }) },
  )
  return data.thread
}

export async function runtimeRenameThread(
  threadId: string,
  title: string,
): Promise<ConversationThread> {
  const data = await fetchJson<{ thread: ConversationThread }>(
    `/v1/conversations/${encodeURIComponent(threadId)}`,
    { method: 'PATCH', body: JSON.stringify({ title }) },
  )
  return data.thread
}

export async function runtimeDeleteThread(threadId: string): Promise<void> {
  await fetchJson(`/v1/conversations/${encodeURIComponent(threadId)}`, { method: 'DELETE' })
}

export type RuntimeRunSummary = Record<string, unknown>

export async function runtimeRunSummary(runId: string): Promise<RuntimeRunSummary> {
  const data = await fetchJson<{ summary: RuntimeRunSummary }>(
    `/v1/runs/${encodeURIComponent(runId)}/summary`,
  )
  return data.summary || {}
}

export async function runtimeHomeState(): Promise<Record<string, unknown>> {
  const data = await fetchJson<{ home: Record<string, unknown> }>('/v1/home')
  return data.home || {}
}

export async function runtimeClearSession(): Promise<void> {
  await fetchJson('/v1/session/clear', {
    method: 'POST',
    body: '{}',
  })
}

export type ProviderKeyStatus = {
  id: string
  label: string
  env: string
  tier: 'paid' | 'free' | string
  provider: string
  docs_url: string
  note?: string
  configured: boolean
  hint?: string | null
}

export async function runtimeProviderKeys(): Promise<ProviderKeyStatus[]> {
  const data = await fetchJson<{ ok: boolean; providers: ProviderKeyStatus[] }>(
    '/v1/providers/keys',
  )
  return data.providers || []
}

// --- Provider Control Center (RUNTIME-SETTINGS-002) ---------------------------

export type RouteHealthState = 'AVAILABLE' | 'DEGRADED' | 'BLOCKED' | 'UNKNOWN' | 'NOT_CONFIGURED' | 'UNVERIFIED'

export type RouteState = {
  provider: string
  model: string
  health: RouteHealthState
  last_success_at: string | null
  last_failure_at: string | null
  last_checked_at: string | null
  last_latency_ms: number | null
  last_error_code: string | null
  last_error_category: string | null
  last_provider_error_code: string | null
  last_safe_error_message: string | null
  cooldown_until: string | null
}

export type ObservedUsage = {
  provider: string
  model: string
  requests: number
  input_tokens: number
  output_tokens: number
  cached_tokens: number
  first_at: string
  last_at: string
}

/** Only ever filled from an official API that returned both numbers. */
export type ReportedUsage = { used: number; limit: number; unit: string } | null

/** MODEL-CHAIN-001: one model in a provider's chain, as routing sees it now. */
export type ChainModel = {
  model: string
  first: boolean
  in_use?: boolean
  health: RouteHealthState
  cooldown_until: string | null
  last_error_code: string | null
}

export type ProviderCard = {
  id: string
  label: string
  kind: 'cloud' | 'local' | 'subscription'
  /** How the provider bills; shown in the chain list. */
  billing?: 'subscription' | 'free' | 'paid' | 'local'
  /** false: used only when it leads the chain, never fallen back to. */
  fallback?: boolean
  /** true: it leads whatever order is saved, and its row does not move. */
  pinned_first?: boolean
  configured: boolean
  enabled: boolean
  /** Env var that fixes the switch on or off; Settings cannot change it. */
  enabled_forced_by?: string | null
  /** Sign-in state of a subscription provider; null for key providers. */
  login?: {
    state: 'SIGNED_IN' | 'SIGNED_OUT' | 'NOT_CHATGPT' | 'NOT_FOUND' | 'CHECK_FAILED'
    in_progress: boolean
  } | null
  credential: { env: string; hint: string | null; docs_url: string; key_count?: number; note?: string } | null
  model: string
  model_source: 'settings' | 'environment' | 'config'
  env_var: string | null
  env_model: string | null
  config_model: string | null
  env_overridden: boolean
  endpoint: string | null
  known_models: string[]
  health: RouteHealthState
  route: RouteState | null
  other_routes: RouteState[]
  usage_observed: ObservedUsage[]
  usage_provider_reported: ReportedUsage
  usage_capability: string
  /** MODEL-CHAIN-001: one entry per configured capability; [] without a model_chain. */
  model_chain?: { capability: string; models: ChainModel[] }[]
  chain_next?: { model: string; position: number; length: number } | null
}

export type ControlCenter = {
  active: { provider: string; model: string; latency_ms: number | null; at: string } | null
  next_route: { provider: string; model: string; chain_position?: number; chain_length?: number } | null
  fallback_order: string[]
  unavailable_routes: number
  providers: ProviderCard[]
  /** The background model check: models still waiting this round, by provider. */
  check_all?: CheckAll | null
}

export type CheckAll = {
  running: boolean
  checking: Record<string, string[]>
  started_at: string | null
  finished_at: string | null
}

export type RouteCheck = {
  ok: boolean
  provider: string
  model: string
  latency_ms?: number | null
  error_code: string | null
  native_code?: string | null
  http_status?: number | null
  message: string | null
  /** ISO-8601, or null when this check left the route out of cooldown. */
  cooldown_until?: string | null
  /** rate_limit | quota | auth | provider_error. Null when the check succeeded. */
  reason?: 'rate_limit' | 'quota' | 'auth' | 'provider_error' | null
  /** Tokens the provider reported for this one call. Absent when it reported none. */
  usage?: { input_tokens: number; output_tokens: number; total_tokens: number } | null
}

/** RUNTIME-SETTINGS-003: may Read-Now have a model transcribe a YouTube video
 *  that has no transcript? `source`: settings | config | default. */
/** VIDEO-URL-ENTRY: read one link into Sources without a conversation. The summary carries no page text. */
export async function runtimeReadSource(url: string): Promise<ReadSourceSummary> {
  const data = await fetchJson<{ ok: boolean; source: ReadSourceSummary }>('/v1/sources/read', { method: 'POST', body: JSON.stringify({ url }) })
  return data.source
}

export type ReadNowSettings = { youtube_model_transcript: boolean; source: string; active: boolean }

export async function runtimeReadNowSettings(): Promise<ReadNowSettings> {
  return fetchJson('/v1/settings/read-now')
}

export async function runtimeSetReadNowSettings(on: boolean): Promise<ReadNowSettings> {
  return fetchJson('/v1/settings/read-now', {
    method: 'POST',
    body: JSON.stringify({ youtube_model_transcript: on }),
  })
}

/** ADR-073 / ADR-074: the Reflex switches (each off by default). `active` also needs the key. */
export type ReflexSwitches = { jev_shadow: boolean; jev_domain_shadow: boolean; domain_names: boolean; jev_evidence_formal: boolean }
export type ReflexSettings = ReflexSwitches & { key_configured: boolean; active: boolean }

export async function runtimeReflexSettings(): Promise<ReflexSettings> {
  return fetchJson('/v1/settings/reflex')
}

export async function runtimeSetReflexSettings(change: Partial<ReflexSwitches>): Promise<ReflexSettings> {
  return fetchJson('/v1/settings/reflex', {
    method: 'POST',
    body: JSON.stringify(change),
  })
}

export async function runtimeProviders(): Promise<ControlCenter> {
  return fetchJson('/v1/providers')
}

/** Change a route's model/enabled/quota. Applies on the next request; a model
 *  change is tested right away with the smallest real request, unless
 *  `check: false` (Home): then it is only saved and the route is UNVERIFIED
 *  until a real turn answers on it. */
/** The Owner's provider order and who may be fallback (MODEL-CHAIN-SETTINGS-001). */
export async function runtimeProviderChain(chain: {
  order: string[]
  fallback: Record<string, boolean>
}): Promise<ControlCenter> {
  return fetchJson('/v1/providers/chain', { method: 'POST', body: JSON.stringify(chain) })
}

export async function runtimeProviderSettings(
  id: string,
  change: {
    model?: string
    check?: boolean
    enabled?: boolean
  },
): Promise<ControlCenter & { check: RouteCheck | null; verified?: false }> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/settings`, {
    method: 'POST',
    body: JSON.stringify(change),
  })
}

/** RUNTIME-SETTINGS-GROQ-001: the models this key can use, from the
 * provider's own /models (cached server-side), or the config fallback. */
export type ProviderModelCatalog = {
  provider: string
  models: string[]
  source: 'live' | 'config'
  current_model: string
  current_listed: boolean | null
  error: string | null
}

export async function runtimeProviderModels(id: string, refresh = false): Promise<ProviderModelCatalog> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/models${refresh ? '?refresh=1' : ''}`)
}

/** Start one background round that checks every model of each enabled provider. Answers at once. */
export async function runtimeProviderCheckAll(): Promise<ControlCenter & { started: boolean }> {
  return fetchJson('/v1/providers/check-all', { method: 'POST', body: '{}' })
}

export async function runtimeProviderCheck(
  id: string,
  model?: string,
): Promise<ControlCenter & { check: RouteCheck | null }> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/check`, {
    method: 'POST',
    body: JSON.stringify(model ? { model } : {}),
  })
}

export async function runtimeProviderLogin(id: string): Promise<ControlCenter & { login: string }> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/login`, { method: 'POST', body: '{}' })
}

export async function runtimeProviderLogout(id: string): Promise<ControlCenter> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/logout`, { method: 'POST', body: '{}' })
}

/** Save allowlisted keys to local `.env.local` via Sai runtime. Never store in browser. */
export async function runtimeSaveProviderKeys(
  keys: Partial<
    Record<'openai' | 'anthropic' | 'kimi' | 'groq' | 'qwen' | 'nvidia' | 'cerebras' | 'tavily', string>
  >,
): Promise<{
  ok: boolean
  written: string[]
  skipped: string[]
  providers: ProviderKeyStatus[]
}> {
  return fetchJson('/v1/providers/keys', {
    method: 'POST',
    body: JSON.stringify(keys),
  })
}

/** Drop allowlisted keys from local `.env.local`. A key set in the system environment stays. */
export async function runtimeRemoveProviderKeys(ids: 'tavily'[]): Promise<{ ok: boolean; removed: string[] }> {
  return fetchJson('/v1/providers/keys', {
    method: 'POST',
    body: JSON.stringify({ remove: ids }),
  })
}

/* --- Live Knowledge Growth (LIVING-003) ---------------------------------- */

export type GrowthDelta = {
  concepts_added: number
  relations_added: number
  evidence_added: number
  concepts_strengthened: number
  concepts_challenged: number
  galaxies_proposed: number
}

/** What a turn actually changed. Absent when nothing durable happened — the
 *  UI must never render a receipt for an empty delta. */
export type GrowthReceipt = {
  delta: GrowthDelta
  event_id: string | null
  created: { id: string; kind: string; title: string; status: string }[]
  /** ADR-087: the model that answered. */
  provider?: string | null
  model?: string | null
}

export type GrowthHistoryItem = {
  kind: 'strengthened' | 'challenged' | string
  mark: string
  summary: string
  note?: string | null
  rationale?: string | null
  created_at?: string
  origin?: string
  run_id?: string | null
  record_id?: string
}

export type KnowledgeCandidate = {
  id: string
  kind: string
  status: string
  title: string
  display_title?: string
  created_at: string
  payload?: Record<string, unknown>
  provenance?: Record<string, unknown>
  source_refs?: string[]
  /** LIB-IDEAL-004: distinct independent sources; versions of one document count once. */
  independent_source_count?: number
  run_id?: string | null
  confidence?: number | null
  metadata?: Record<string, unknown>
  /** Strengthen / challenge records attached to this Knowledge object. */
  growth_history?: GrowthHistoryItem[]
  recent_changes?: string
  /** False for reinforcement / growth-event records — Confirm/Reject must not show. */
  governable?: boolean
  /** LIVING-004R, read time only: QUOTE_CHECKED | ACTIVATED_SOURCE | UNVERIFIED (「來源尚未核驗」) | null. */
  grounding?: 'QUOTE_CHECKED' | 'ACTIVATED_SOURCE' | 'UNVERIFIED' | null
  /** Display grouping only (LIVING-003-LIVE-002). `status` stays the source of truth. */
  lifecycle?: 'PROVISIONAL' | 'CONFIRMED'
}

export type GrowthEvent = {
  id: string
  recorded_at: string
  delta: GrowthDelta
  summary: string
  candidate_ids: string[]
  run_id?: string | null
}

export type PersonalUniverseView = {
  universe: {
    id: string
    title: string
    owner_id: string
    workspace_id: string
  }
  growth_enabled: boolean
  totals: GrowthDelta
  candidates: KnowledgeCandidate[]
}

export async function runtimeUniverse(): Promise<PersonalUniverseView> {
  const data = await fetchJson<{ ok: boolean } & PersonalUniverseView>('/v1/universe')
  return data
}

// -- Personal World Graph (WORLD-001C) --------------------------------------
//
// DomainCandidate/DomainPlacement are the region. A leftover galaxy_id on a
// candidate is not membership.

export type SelfItemView = {
  id: string
  category: string
  title: string
  content: string
  origin: string
  lifecycle: string
  /** the earlier version this item replaced (an edit), if any */
  supersedes?: string | null
  /** a CONFIRMED inference whose confirmation is not about its current claim (ADR-063) */
  needs_reconfirmation?: boolean
  supporting_domain_ids?: string[]
  created_at?: string
  updated_at?: string
}

export type DomainCandidateView = {
  id: string
  label: string
  /** ADR-074: the plain name the person set; label stays the stable key. */
  display_name?: string | null
  lifecycle: string
  observation_count: number
  explicit_user_named: boolean
  formation_reason: string
  origin_mix: Record<string, number>
  independence_groups: string[]
}

export type DomainPlacementView = {
  id: string
  knowledge_ref: string
  domain_ref: string
  lifecycle: string
  observation_count: number
  explicit: boolean
  formation_reason: string
  origin_mix: Record<string, number>
  independence_groups: string[]
}

export type PersonalWorldGraph = {
  owner_id: string
  workspace_id: string
  universe_id: string
  self_items: SelfItemView[]
  domains: DomainCandidateView[]
  knowledge_nodes: (KnowledgeCandidate & { domain_placements?: DomainPlacementView[] })[]
  placements: DomainPlacementView[]
  metadata: {
    self_item_count: number
    domain_count: number
    knowledge_node_count: number
    placement_count: number
    unassigned_knowledge_count: number
  }
}

export interface WorldLink { a: string; b: string; count: number; since: string; concepts: { id: string; label: string }[] }
export interface WorldUnknown { id: string; question: string; asked: number; last_at: string; near: string }

/** Domain pairs that share a concept. Stored data only, no model. */
export async function runtimeWorldLinks(): Promise<WorldLink[]> {
  return (await fetchJson<{ links: WorldLink[] }>('/v1/world/links')).links
}

export interface WorldSnapshot {
  date: string
  domains: { id: string; source_count: number; concept_count: number }[]
  links: { a: string; b: string; count: number }[]
}

/** One stored snapshot per day, oldest first: numbers and ids only. The star map's timeline replays these. */
export async function runtimeWorldHistory(): Promise<WorldSnapshot[]> {
  const rows = (await fetchJson<{ snapshots: WorldSnapshot[] }>('/v1/world/history')).snapshots
  return [...rows].sort((x, y) => x.date.localeCompare(y.date))
}

/** Questions whose stored answer cited nothing, grouped, with how often they were asked. */
export async function runtimeWorldUnknowns(): Promise<WorldUnknown[]> {
  return (await fetchJson<{ unknowns: WorldUnknown[] }>('/v1/world/unknowns')).unknowns
}

export type DistrictAutomation = 'suggest' | 'tell' | 'do'
export interface DistrictOpen { k: 'red' | 'ask'; title: string; n?: number; ref?: string }
/** What the star-map panel of one domain shows. Every field is a stored fact. */
export interface WorldDistrict {
  sources: number
  since: string
  last_seen: string
  months: { month: string; sources: number }[]
  month: { sources_added: number | null; concepts_new: number }
  tidy: number
  goals: string[]
  opens: DistrictOpen[]
  opens_more: number
  automation: DistrictAutomation
}

export async function runtimeWorldDistricts(): Promise<Record<string, WorldDistrict>> {
  return (await fetchJson<{ districts: Record<string, WorldDistrict> }>(`/v1/world/districts?tz_offset_minutes=${-new Date().getTimezoneOffset()}`)).districts
}

export interface Together { since: string | null; today: string; conversations: number }

/** `since` is the local date of the earliest real record, null while there is none. */
export async function runtimeTogether(): Promise<Together> {
  return fetchJson<Together>(`/v1/workspace/together?tz_offset_minutes=${-new Date().getTimezoneOffset()}`)
}

export async function runtimeSetDomainAutomation(id: string, automation: DistrictAutomation): Promise<void> {
  await fetchJson(`/v1/world/domains/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify({ automation }) })
}

export async function runtimeWorldGraph(): Promise<PersonalWorldGraph> {
  const data = await fetchJson<{ ok: boolean; graph: PersonalWorldGraph }>('/v1/world/graph')
  return data.graph
}

export async function runtimeGrowth(
  limit = 20,
): Promise<{ enabled: boolean; totals: GrowthDelta; events: GrowthEvent[] }> {
  return fetchJson(`/v1/growth?limit=${limit}`)
}

export async function runtimeCandidate(id: string): Promise<KnowledgeCandidate> {
  const data = await fetchJson<{ ok: boolean; candidate: KnowledgeCandidate }>(
    `/v1/growth/candidates/${encodeURIComponent(id)}`,
  )
  return data.candidate
}

/** Confirm and reject are HUMAN decisions — Sai has no capability for either.
 *  KNOWLEDGE-GOV-001: `expectedRevision` confirms exactly the wording shown;
 *  a newer edit answers 409 instead of being confirmed unseen. */
export async function runtimeConfirmCandidate(id: string, expectedRevision?: number): Promise<KnowledgeCandidate> {
  const data = await fetchJson<{ ok: boolean; candidate: KnowledgeCandidate }>(
    `/v1/growth/candidates/${encodeURIComponent(id)}/confirm`,
    {
      method: 'POST',
      body: JSON.stringify({ by: 'user', ...(expectedRevision === undefined ? {} : { expected_revision: expectedRevision }) }),
    },
  )
  return data.candidate
}

/** KNOWLEDGE-GOV-001 Edit Before Confirm: reword an undecided candidate. Not a
 *  confirmation; the candidate stays proposed until the person confirms it. */
export async function runtimeKnowledgeMerge(
  keep: string,
  drop: string[],
): Promise<{ keep: string; drop: string[]; citation_count: number }> {
  return fetchJson(`/v1/knowledge/merge`, {
    method: 'POST',
    body: JSON.stringify({ keep, drop }),
  })
}

export async function runtimeReviseCandidate(
  id: string,
  fields: Record<string, string>,
  expectedRevision: number,
): Promise<{ candidate: KnowledgeCandidate; changed: boolean }> {
  const data = await fetchJson<{ ok: boolean; candidate: KnowledgeCandidate; changed: boolean }>(
    `/v1/growth/candidates/${encodeURIComponent(id)}/revise`,
    { method: 'POST', body: JSON.stringify({ by: 'user', fields, expected_revision: expectedRevision }) },
  )
  return { candidate: data.candidate, changed: data.changed }
}

export async function runtimeRejectCandidate(
  id: string,
  reason = '',
): Promise<KnowledgeCandidate> {
  const data = await fetchJson<{ ok: boolean; candidate: KnowledgeCandidate }>(
    `/v1/growth/candidates/${encodeURIComponent(id)}/reject`,
    { method: 'POST', body: JSON.stringify({ by: 'user', reason }) },
  )
  return data.candidate
}

/** KNOWLEDGE-FILE-PICKER: the person names a new concept, placed in `domainRef` when given. The same name again returns the one that exists. */
export async function runtimeCreateConcept(name: string, domainRef?: string): Promise<{ candidate: KnowledgeCandidate; existing: boolean }> {
  return fetchJson('/v1/growth/candidates', {
    method: 'POST',
    body: JSON.stringify({ kind: 'CONCEPT', canonical_name: name, ...(domainRef ? { domain_ref: domainRef } : {}) }),
  })
}

// --- Personal World governance (WORLD-001D) — human actions only -----------

export async function runtimeConfirmSelfItem(id: string): Promise<SelfItemView> {
  const data = await fetchJson<{ ok: boolean; item: SelfItemView }>(
    `/v1/context/${encodeURIComponent(id)}`,
    { method: 'PATCH', body: JSON.stringify({ confirm: true }) },
  )
  return data.item
}

export async function runtimeRejectSelfItem(id: string, reason = ''): Promise<SelfItemView> {
  const data = await fetchJson<{ ok: boolean; item: SelfItemView }>(
    `/v1/context/${encodeURIComponent(id)}`,
    { method: 'PATCH', body: JSON.stringify({ reject: true, reason }) },
  )
  return data.item
}

export async function runtimeConfirmDomain(id: string): Promise<DomainCandidateView> {
  const data = await fetchJson<{ ok: boolean; domain: DomainCandidateView }>(
    `/v1/world/domains/${encodeURIComponent(id)}`,
    { method: 'PATCH', body: JSON.stringify({ confirm: true }) },
  )
  return data.domain
}

export async function runtimeRejectDomain(id: string, reason = ''): Promise<DomainCandidateView> {
  const data = await fetchJson<{ ok: boolean; domain: DomainCandidateView }>(
    `/v1/world/domains/${encodeURIComponent(id)}`,
    { method: 'PATCH', body: JSON.stringify({ reject: true, reason }) },
  )
  return data.domain
}

export async function runtimeRenameDomain(id: string, label: string): Promise<DomainCandidateView> {
  const data = await fetchJson<{ ok: boolean; domain: DomainCandidateView }>(
    `/v1/world/domains/${encodeURIComponent(id)}`,
    { method: 'PATCH', body: JSON.stringify({ rename: label }) },
  )
  return data.domain
}

/** ADR-074: set (or clear with null) the plain name the person picked. At most 40 characters. */
export async function runtimeSetDomainDisplayName(id: string, name: string | null): Promise<DomainCandidateView> {
  const data = await fetchJson<{ ok: boolean; domain: DomainCandidateView }>(
    `/v1/world/domains/${encodeURIComponent(id)}`,
    { method: 'PATCH', body: JSON.stringify({ display_name: name }) },
  )
  return data.domain
}

/** ADR-074: three plain names from the model. Saves nothing; 403 while Settings reflex.domain_names is off. */
export async function runtimeSuggestDomainNames(id: string): Promise<string[]> {
  const data = await fetchJson<{ ok: boolean; names: string[] }>(
    `/v1/world/domains/${encodeURIComponent(id)}/name-suggestions`,
    { method: 'POST', body: '{}' },
  )
  return Array.isArray(data.names) ? data.names : []
}

export async function runtimeAttachPlacement(
  knowledgeRef: string,
  domainRef: string,
): Promise<DomainPlacementView> {
  const data = await fetchJson<{ ok: boolean; placement: DomainPlacementView }>('/v1/world/placements', {
    method: 'POST',
    body: JSON.stringify({ knowledge_ref: knowledgeRef, domain_ref: domainRef }),
  })
  return data.placement
}

export async function runtimeDetachPlacement(id: string, reason = ''): Promise<DomainPlacementView> {
  const data = await fetchJson<{ ok: boolean; placement: DomainPlacementView }>(
    `/v1/world/placements/${encodeURIComponent(id)}`,
    { method: 'PATCH', body: JSON.stringify({ detach: true, reason }) },
  )
  return data.placement
}

// --- Personal World reset & recovery (WORLD-001E.1) — human action only,
// a governed backend action; the UI never deletes/rewrites these stores
// directly. -------------------------------------------------------------

export type WorldResetPreview = {
  workspace_id: string
  universe_id: string
  reset: {
    personal_context_self_items: number
    domain_signals: number
    domain_candidates: number
    domain_placements: number
  }
  preserve: Record<string, number>
  preserve_note: string
}

export type WorldResetResult = {
  snapshot_id: string
  counts: Record<string, number>
}

export async function runtimeWorldResetPreview(): Promise<WorldResetPreview> {
  const data = await fetchJson<{ ok: boolean; preview: WorldResetPreview }>('/v1/world/reset/preview', {
    method: 'POST',
    body: JSON.stringify({}),
  })
  return data.preview
}

/** confirm must be the literal string "RESET" — enforced server-side too, this is not just a UI nicety. */
export async function runtimeWorldReset(confirm: string): Promise<WorldResetResult> {
  const data = await fetchJson<{ ok: boolean; snapshot_id: string; counts: Record<string, number> }>(
    '/v1/world/reset',
    { method: 'POST', body: JSON.stringify({ confirm }) },
  )
  return { snapshot_id: data.snapshot_id, counts: data.counts }
}

export async function runtimeWorldResetRestore(snapshotId: string): Promise<WorldResetResult> {
  const data = await fetchJson<{ ok: boolean; snapshot_id: string; counts: Record<string, number> }>(
    '/v1/world/reset/restore',
    { method: 'POST', body: JSON.stringify({ snapshot_id: snapshotId }) },
  )
  return { snapshot_id: data.snapshot_id, counts: data.counts }
}

// --- Live board (3D /map) ---------------------------------------------------

/** The most recent runtime events. Order is not guaranteed: sort by sequence within a run. */
export async function runtimeEvents(limit = 80): Promise<RuntimeEvent[]> {
  const data = await fetchJson<{ ok: boolean; events: RuntimeEvent[] }>(`/v1/events?limit=${limit}`)
  return data.events || []
}

/** WORLD-UI-003: every recorded event of one run (durable across restarts). */
export async function runtimeRunEvents(runId: string): Promise<RuntimeEvent[]> {
  const data = await fetchJson<{ ok: boolean; events: RuntimeEvent[] }>(`/v1/events?run_id=${encodeURIComponent(runId)}`)
  return data.events || []
}

export type LoopState = 'NOT_SEEN' | 'RUNNING' | 'STALE' | 'STOPPED'
export type StoreState = 'OK' | 'DEGRADED' | 'OFF'

export type SystemView = {
  generated_at: string
  runtime: {
    state: 'UP'
    pid: number | null
    started_at: string | null
    uptime_s: number | null
    port: number | null
    git_commit: string | null
  }
  loop: {
    state: LoopState
    pid?: number | null
    ticks?: number | null
    interval_s?: number
    last_tick_at?: string
    age_s?: number
    active_universe?: string | null
  }
  stores: { id: string; state: StoreState; count: number }[]
  growth: { enabled: boolean; last_event_at: string | null }
}

export async function runtimeSystem(): Promise<SystemView> {
  return fetchJson('/v1/system')
}

// --- Post-turn cognition jobs (WORLD-001E.2) --------------------------------

export type CognitionJobStatus = 'PENDING' | 'RUNNING' | 'SUCCEEDED' | 'FAILED'

export type CognitionJobSummary = {
  id: string
  run_id: string
  thread_id: string
  workspace_id: string
  status: CognitionJobStatus
  attempt_count: number
  current_phase: string | null
  phases: Record<string, { status: string; summary: Record<string, unknown> | null }>
  error_class?: string | null
  error_message?: string | null
  created_at: string
  updated_at: string
  completed_at?: string | null
  elapsed_ms?: Record<string, number> | null
}

/** WORLD-UI-003: the cognition job for one turn, or null (transient turn,
 *  failed answer, or a turn from before response-first cognition). */
export async function runtimeCognitionJobForRun(runId: string): Promise<CognitionJobSummary | null> {
  const data = await fetchJson<{ ok: boolean; jobs: CognitionJobSummary[] }>(
    `/v1/cognition/jobs?run_id=${encodeURIComponent(runId)}`,
  )
  return data.jobs?.[0] ?? null
}

export async function runtimeCognitionJob(jobId: string): Promise<CognitionJobSummary> {
  const data = await fetchJson<{ ok: boolean; job: CognitionJobSummary }>(
    `/v1/cognition/jobs/${encodeURIComponent(jobId)}`,
  )
  return data.job
}

export async function runtimeRetryCognitionJob(jobId: string): Promise<CognitionJobSummary> {
  const data = await fetchJson<{ ok: boolean; job: CognitionJobSummary }>(
    `/v1/cognition/jobs/${encodeURIComponent(jobId)}/retry`,
    { method: 'POST', body: JSON.stringify({}) },
  )
  return data.job
}

// --- LIVING-004B Research runs (read-only history + cooperative cancel) ----

export type ResearchSourceSummary = {
  url?: string
  host?: string
  title?: string
  state: 'ACQUIRED_CURRENT_RUN' | 'HISTORICAL_REFERENCE' | 'UNVERIFIED_LEGACY' | 'FAILED' | 'UNSUPPORTED'
  failure_code?: string
  acquisition_mode?: string
  cite_id?: string
  fetched_at?: string
  original_fetched_at?: string
  included_at?: string
  /** LIVING-004B.1: a recalled Candidate's own trust class and governance status. */
  trust?: 'SOURCE_GROUNDED' | 'USER_STATEMENT' | 'MODEL_INFERENCE' | 'UNVERIFIED_LEGACY' | 'UNKNOWN'
  candidate_status?: string
  /** The fetch was still running at the deadline and its result was dropped. */
  abandoned?: boolean
}

export type ResearchSummary = {
  research_run_id: string
  state: string
  stop_reason?: string | null
  trigger_origin?: string
  client_turn_id?: string | null
  request?: string
  created_at?: string
  terminal_at?: string | null
  limitations: string[]
  sources: ResearchSourceSummary[]
  claims: ResearchClaim[]
  /** Links / re-included items this run set out to read (for live progress). */
  planned_sources?: number
  /** LIVING-004C: consent, refusal and every executed query (refused ones never left). */
  search?: ResearchSearchSummary
}

/** LIVING-004D: one piece of evidence — a checked short quote from a current-run source. */
export type ResearchEvidence = {
  cite_id: string | null
  quote: string
  quote_found: boolean
  /** SUPPORTS | CHALLENGES | CONTEXT_ONLY | INSUFFICIENT | QUOTE_MISMATCH — always model-derived */
  relation: string
  model_relation?: string
  downgrade_reason?: string | null
  group?: string | null
  source_type?: string | null
  source_role?: string | null
  period?: string[]
  source_date?: string | null
  fetched_at?: string | null
}

export type ResearchClaim = {
  claim: string
  status: string
  cite_ids: string[]
  relation_origin?: string
  external_verification?: string
  independent_sources?: number
  supporting?: ResearchEvidence[]
  challenging?: ResearchEvidence[]
  context?: ResearchEvidence[]
  unmatched?: ResearchEvidence[]
  limitations?: string[]
  unresolved?: string[]
}

/** LIVING-004D: what proposing a claim as Knowledge WOULD be. Read-only: nothing is saved. */
export type ResearchClaimPreview = {
  claim: string
  wording: string
  edited: boolean
  status: string
  supporting: ResearchEvidence[]
  challenging: ResearchEvidence[]
  context: ResearchEvidence[]
  limitations: string[]
  unresolved: string[]
  relation_origin: string
  external_verification: string
  confirmation_means: string
  provenance: { origin: string; support?: string | null; source_refs?: string[]; revised_from?: { claim: string; support: string | null; source_refs: string[] } }
  would_be: { kind: string; status: string }
  eligible: boolean
  reasons: string[]
  can_save: boolean
  save_blocked: string | null
  proposed_candidate_id: string | null
  evidence_scope: 'CURRENT_WORDING' | 'ORIGINAL_CLAIM_ONLY'
}

export async function runtimeResearchClaimPreview(runId: string, index: number, wording?: string): Promise<ResearchClaimPreview> {
  const data = await fetchJson<{ ok: boolean; preview: ResearchClaimPreview }>(
    `/v1/research/${encodeURIComponent(runId)}/claims/${index}/preview`,
    { method: 'POST', body: JSON.stringify(wording ? { wording } : {}) },
  )
  return data.preview
}

/** The person's explicit Save. Writes the claim store and tells the star map to refetch. */
export async function runtimeResearchClaimPropose(runId: string, index: number, wording?: string): Promise<{ candidate: { id: string }; existing: boolean }> {
  const result = await fetchJson<{ ok: boolean; candidate: { id: string }; existing: boolean }>(
    `/v1/research/${encodeURIComponent(runId)}/claims/${index}/propose`,
    { method: 'POST', body: JSON.stringify(wording ? { wording } : {}) },
  )
  claimsChanged()
  return result
}

export type ResearchSearchSummary = {
  requested: boolean
  refused: string | null
  provider: string | null
  max_searches: number | null
  calls: number
  /** In the provider's own unit (Tavily: credits). */
  cost: number
  unit: string | null
  unfetched_leads: number
  queries: { query: string; origin: string | null; status: string; billing_outcome: string | null; sources: number }[]
  refused_queries: number
}

export type SearchConsentGrant = { granted: true; provider: string; egress_host: string; max_searches: number }

/** LIVING-004C: whether web search can be offered, and on what terms. Never the key. */
export type SearchStatus = {
  available: boolean
  enabled: boolean
  workspace_allowed: boolean
  key_configured: boolean
  reading_enabled: boolean
  provider: string
  egress_host: string
  max_searches_per_run: number
  /** The provider's own unit — Tavily: 'credits', Brave: 'usd'. Never mixed with model usage. */
  budget_unit: string
  cost_per_search: number
  monthly_budget: number
  spent_this_month: number
  /** The server-side variable NAME the key must be in (never the key). */
  key_env: string
  /** ADR-066: the person's standing consent; `active` is false while search is unavailable. */
  standing_consent?: StandingSearchConsent | null
}

export type StandingSearchConsent = {
  active: boolean
  granted_at: string
  provider: string
  egress_host: string
  max_searches_per_run: number
}

export async function runtimeSearchStatus(): Promise<SearchStatus> {
  return fetchJson('/v1/settings/research-search')
}

export async function runtimeSetSearchPermission(allowed: boolean): Promise<SearchStatus> {
  return fetchJson('/v1/settings/research-search', {
    method: 'POST',
    body: JSON.stringify({ workspace_allowed: allowed }),
  })
}

/** ADR-066: grant or revoke "Let Sai search the web when needed". */
export async function runtimeSetStandingSearchConsent(on: boolean): Promise<SearchStatus> {
  return fetchJson('/v1/settings/research-search', {
    method: 'POST',
    body: JSON.stringify({ standing_consent: on }),
  })
}

export async function runtimeResearchList(limit = 20): Promise<ResearchSummary[]> {
  const data = await fetchJson<{ ok: boolean; runs: ResearchSummary[] }>(`/v1/research?limit=${limit}`)
  return data.runs
}

export async function runtimeResearchRun(id: string): Promise<ResearchSummary> {
  const data = await fetchJson<{ ok: boolean; run: ResearchSummary }>(`/v1/research/${encodeURIComponent(id)}`)
  return data.run
}

/** Cooperative: stops before the next stage; a stage already running finishes. */
export async function runtimeResearchCancel(clientTurnId: string): Promise<ResearchSummary> {
  const data = await fetchJson<{ ok: boolean; run: ResearchSummary }>('/v1/research/cancel', {
    method: 'POST',
    body: JSON.stringify({ client_turn_id: clientTurnId }),
  })
  return data.run
}


/** One lexical match from the Workspace's Knowledge (`GET /v1/knowledge/search`). */
export type KnowledgeSearchItem = {
  scope_id: string
  bundle_id: string | null
  object_id: string
  source_id: string | null
  /** CONCEPT | CLAIM | EVIDENCE | CASE | PRINCIPLE | SOURCE … */
  type: string
  title: string
  excerpt: string
  score: number
}

export async function runtimeKnowledgeSearch(q: string, limit = 20): Promise<KnowledgeSearchItem[]> {
  const data = await fetchJson<{ ok: boolean; items: KnowledgeSearchItem[] }>(
    `/v1/knowledge/search?q=${encodeURIComponent(q)}`,
  )
  // The server takes no limit; it already returns a bounded selection.
  return (data.items || []).slice(0, limit)
}


// ── The person's highlights (SAI-V4-PRODUCTION-M2, ADR-064, SPEC `excerpt`) ──

export type ExcerptIntent = 'INSIGHT' | 'DISAGREE' | 'QUESTION' | 'APPLY'
export type ExcerptQuoteOrigin = 'USER_TEXT' | 'SAI_REPLY' | 'TRANSCRIPT' | 'WEB_PAGE'

/** start/end are offsets in the rendered message text; the server recomputes quote_hash. */
export type ChatAnchor = { kind: 'chat'; thread_id: string; message_id: string; start: number; end: number; quote_hash: string }
/** M5 (SPEC capture_surface.excerpt_anchors): seconds into a YouTube video; source_ref is `youtube:<video_id>`. */
export type VideoAnchor = { kind: 'video'; source_ref: string; t_start: number; t_end?: number | null; quote_hash: string }
/** M5: a quote on a web page (TextQuoteSelector). The url has no fragment. */
export type WebAnchor = { kind: 'web'; url: string; exact: string; prefix?: string; suffix?: string; title?: string; quote_hash: string }
export type ExcerptAnchor = ChatAnchor | VideoAnchor | WebAnchor

export type Excerpt = {
  id: string
  quote: string
  note: string
  intent: ExcerptIntent
  anchor: ExcerptAnchor
  quote_origin: ExcerptQuoteOrigin
  source_state: 'AVAILABLE' | 'SOURCE_DELETED'
  filing: { concept_ref: string | null; label?: string | null; status: string | null; origin: string | null }
  /** Sai's links to earlier highlights: CANDIDATE until the person removes one (REJECTED). */
  links: { excerpt_id: string; status: string; quote?: string }[]
  created_at: string
  updated_at: string
  revision: number
  status: string
}

/** Web anchors come only from the browser extension (POST /v1/capture/highlight), never from this page. */
export type HighlightDraft = { quote: string; note: string; intent: ExcerptIntent; anchor: ChatAnchor | VideoAnchor }

export type HighlightSuggestion = {
  filing: { concept_ref: string; label: string } | null
  links: { excerpt_id: string; quote: string; note?: string; created_at?: string }[]
}

export async function runtimeHighlights(q: { thread_id?: string; concept_ref?: string; limit?: number } = {}): Promise<Excerpt[]> {
  const params = new URLSearchParams()
  if (q.thread_id) params.set('thread_id', q.thread_id)
  if (q.concept_ref) params.set('concept_ref', q.concept_ref)
  if (q.limit) params.set('limit', String(q.limit))
  const data = await fetchJson<{ ok: boolean; count: number; items: Excerpt[] }>(`/v1/highlights?${params}`)
  return data.items || []
}

/** Writes nothing: a filing suggestion and earlier highlights that share words with the draft. */
export async function runtimeSuggestHighlight(draft: HighlightDraft): Promise<HighlightSuggestion> {
  const data = await fetchJson<{ ok: boolean } & HighlightSuggestion>('/v1/highlights/suggest', {
    method: 'POST',
    body: JSON.stringify(draft),
  })
  return { filing: data.filing ?? null, links: data.links || [] }
}

export async function runtimeCreateHighlight(
  draft: HighlightDraft & { filing_ref: string | null; filing_origin: 'USER' | 'SAI_ACCEPTED'; link_ids: string[] },
): Promise<Excerpt> {
  const data = await fetchJson<{ ok: boolean; excerpt: Excerpt }>('/v1/highlights', { method: 'POST', body: JSON.stringify(draft) })
  return data.excerpt
}

/** A stale `expected_revision` answers 409 (RuntimeHttpError code 'revision_conflict'). `filing_ref: null` unfiles. */
export async function runtimeUpdateHighlight(
  id: string,
  patch: { expected_revision: number; note?: string; intent?: ExcerptIntent; filing_ref?: string | null; remove_link?: string },
): Promise<Excerpt> {
  const data = await fetchJson<{ ok: boolean; excerpt: Excerpt }>(`/v1/highlights/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
  return data.excerpt
}

export async function runtimeDeleteHighlight(id: string, expectedRevision: number): Promise<void> {
  await fetchJson(`/v1/highlights/${encodeURIComponent(id)}?expected_revision=${expectedRevision}`, { method: 'DELETE' })
}

// --- Capture surface (SAI-V4-PRODUCTION-M5, ADR-067, SPEC capture_surface) ---

export type TranscriptLine = { t: number; text: string }
export type Transcript = { video_id: string; title?: string | null; channel?: string | null; lines: TranscriptLine[] }

/** A person-sent timed transcript, or null when none is stored (404). */
export async function runtimeTranscript(videoId: string): Promise<Transcript | null> {
  try {
    const data = await fetchJson<{ ok: boolean; transcript?: Transcript } & Partial<Transcript>>(`/v1/capture/transcripts/${encodeURIComponent(videoId)}`)
    const tr = data.transcript ?? data
    return { video_id: tr.video_id ?? videoId, title: tr.title ?? null, channel: tr.channel ?? null, lines: Array.isArray(tr.lines) ? tr.lines : [] }
  } catch (err) {
    if (err instanceof RuntimeHttpError && err.status === 404) return null
    throw err
  }
}

/** Already gone (404) counts as deleted. */
export async function runtimeDeleteTranscript(videoId: string): Promise<void> {
  try {
    await fetchJson(`/v1/capture/transcripts/${encodeURIComponent(videoId)}`, { method: 'DELETE' })
  } catch (err) {
    if (!(err instanceof RuntimeHttpError && err.status === 404)) throw err
  }
}

export type CaptureStatus = { paired: boolean; workspace_label?: string | null; paired_at?: string | null }
export type CapturePairCode = { code: string; expires_at?: string | null; expires_in?: number | null }

export async function runtimeCaptureStatus(): Promise<CaptureStatus> {
  const data = await fetchJson<{ ok: boolean } & CaptureStatus>('/v1/capture/status')
  return { paired: Boolean(data.paired), workspace_label: data.workspace_label ?? null, paired_at: data.paired_at ?? null }
}

/** A one-time 6-digit code, valid 5 minutes (person action; allowed-origin guard). */
export async function runtimeCapturePair(): Promise<CapturePairCode> {
  return fetchJson<{ ok: boolean } & CapturePairCode>('/v1/capture/pair', { method: 'POST', body: '{}' })
}

export async function runtimeCaptureUnpair(): Promise<void> {
  await fetchJson('/v1/capture/pair', { method: 'DELETE' })
}

// --- Google Drive source (LIVING-002B, ADR-072) -------------------------------

export type DriveImport = { external_id: string; title: string; mime_type: string; run_id: string; staged_at: string | null; active: boolean }
export type DriveStatus = { configured: boolean; picker_configured: boolean; connected: boolean; imports: DriveImport[] }
export type DrivePickerSession = { oauth_token: string; developer_key: string; app_id: string }
export type DriveImportResult = { file_id: string; title: string; status: 'STAGED' | 'UNCHANGED' | string; run_id: string | null }

export async function runtimeDriveStatus(): Promise<DriveStatus> {
  return fetchJson<{ ok: boolean } & DriveStatus>('/v1/connectors/gdrive/status')
}

/** The Google consent URL; the runtime keeps the PKCE verifier and the one-time state. */
export async function runtimeDriveConnect(): Promise<string> {
  return (await fetchJson<{ auth_url: string }>('/v1/connectors/gdrive/connect', { method: 'POST', body: '{}' })).auth_url
}

/** A short-lived drive.file access token for Google Picker only. Never stored. */
export async function runtimeDrivePicker(): Promise<DrivePickerSession> {
  return fetchJson<{ ok: boolean } & DrivePickerSession>('/v1/connectors/gdrive/picker', { method: 'POST', body: '{}' })
}

/** Stages one picked file. It grows no Knowledge until the person activates it. */
export async function runtimeDriveImport(fileId: string): Promise<DriveImportResult> {
  return (await fetchJson<{ import: DriveImportResult }>('/v1/connectors/gdrive/import', { method: 'POST', body: JSON.stringify({ file_id: fileId }) })).import
}

export async function runtimeDriveDisconnect(): Promise<{ revoked: boolean }> {
  return fetchJson<{ revoked: boolean }>('/v1/connectors/gdrive/connection', { method: 'DELETE' })
}

/** The person's Activate: a staged run becomes Workspace Knowledge (existing MVP-003 route). */
export type ActivateStagedResult = { growth?: { ran?: boolean; already_grown?: boolean; no_change_reason?: string | null } }

/**
 * `grantId`: an Owner grant for growing from this run. Re-activating a run that is already active is
 * the later-consent path: growth runs when the run has no growth event yet.
 */
export async function runtimeActivateStaged(runId: string, grantId?: string): Promise<ActivateStagedResult> {
  return fetchJson<ActivateStagedResult>(`/v1/knowledge/${encodeURIComponent(runId)}/activate`, { method: 'POST', body: JSON.stringify(grantId ? { grant_id: grantId } : {}) })
}

// --- Daily Sync (SAI-V4-PRODUCTION-M4, ADR-065) -----------------------------

export type DailySource = { kind: 'PROJECT' | 'EXCERPT'; ref: string }
export type DailyItemDraft = { text: string; source: DailySource; why: string }
export type DailyItem = DailyItemDraft & { id: string; done: boolean }
export type DailyPlanStatus = 'DRAFT' | 'CONFIRMED' | 'REST'
export type DailyPlan = { id: string; date: string; items: DailyItem[]; status: DailyPlanStatus; revision: number }
export type DailyReview = {
  id: string
  date: string
  done: string[]
  deferred: string[]
  blocked: string
  learned: string
  energy: number
  outcome_id: string | null
  /** DAILY-RECALL-001: that day's recall answer, once given. */
  metadata?: { recall?: { recall_id: string; answer: DailyRecallAnswer } }
  revision: number
}
export type DailyRecallAnswer = 'USED' | 'NOT_USED' | 'NOT_NEEDED'
export type DailyRecall = {
  recall_id: string
  quote: string
  note: string
  created_at: string
  source: { kind: 'chat' | 'video' | 'web'; label: string | null }
}
export type DailyReviewInput = Pick<DailyReview, 'done' | 'deferred' | 'blocked' | 'learned' | 'energy'> & { expected_revision?: number }
export type ActivityDay = { date: string; captures: number; plan_confirmed: boolean; reviewed: boolean; rest: boolean }
/** A Personal Context item as /v1/context returns it, with the metadata an inference carries. */
export type ContextItem = SelfItemView & { metadata?: Record<string, unknown> }

const dayPath = (date: string) => `/v1/daily/${encodeURIComponent(date)}`

export async function runtimeDaily(date: string): Promise<{ plan: DailyPlan | null; review: DailyReview | null }> {
  const data = await fetchJson<{ ok: boolean; plan: DailyPlan | null; review: DailyReview | null }>(dayPath(date))
  return { plan: data.plan, review: data.review }
}

export type LetterSentence = { text: string; refs: string[] }
export type LetterEvidence = {
  kind: 'change' | 'context'
  label: string
  at?: string
  change_kind?: string
  category?: string
}
export type DailyLetter = {
  date: string
  since: string
  total: number
  /** Change-log rows since the last letter, by kind. Never from a model. */
  counts: Record<string, number>
  /** From the claim store and the job stores, for the same window. Missing on a letter stored before they existed; null when the store could not be read. */
  contradictions?: number | null
  background_jobs?: number | null
  status: 'written' | 'failed' | 'empty'
  paragraphs: LetterSentence[][]
  insight: LetterSentence | null
  /** `context_id` is the Personal Context candidate the Owner's answer became. */
  questions: (LetterSentence & { context_id?: string })[]
  evidence: Record<string, LetterEvidence>
}

/** Writes the answer as a Personal Context candidate and returns the letter with that question answered. */
export async function runtimeLetterAnswer(date: string, index: number, text: string): Promise<DailyLetter> {
  const data = await fetchJson<{ ok: boolean; letter: DailyLetter }>('/v1/letter/answer', { method: 'POST', body: JSON.stringify({ date, index, text }) })
  return data.letter
}

/** Today's letter. The server writes it once per local day; `retry` asks again only after a failed attempt. */
export async function runtimeLetter(retry = false): Promise<DailyLetter> {
  const offset = -new Date().getTimezoneOffset()
  const data = await fetchJson<{ ok: boolean; letter: DailyLetter }>(`/v1/letter/today?tz_offset_minutes=${offset}${retry ? '&retry=1' : ''}`)
  return data.letter
}

/** Writes nothing. `null` means NO_SOURCES: no project and no APPLY highlight to draft from. */
export async function runtimeDailyDraft(date: string): Promise<DailyItemDraft[] | null> {
  const data = await fetchJson<{ ok: boolean; plan: { items: DailyItemDraft[] } | null }>(`${dayPath(date)}/draft`, { method: 'POST', body: '{}' })
  return data.plan?.items ?? null
}

/** A source the person may pick for a plan item: an eligible project, or an ACTIVE highlight. */
export type DailyPickSource = DailySource & { label: string; note?: string }

/** Writes nothing. Projects first, then the newest highlights; at most 30. */
export async function runtimeDailySources(): Promise<DailyPickSource[]> {
  const data = await fetchJson<{ ok: boolean; sources: DailyPickSource[] }>('/v1/daily/sources')
  return data.sources || []
}

/**
 * A new day sends expected_revision 0; a stale one answers 409 (code 'revision_conflict').
 * Each item needs text (1-200 characters) and a source that exists (400 'source_not_found');
 * the server writes `why` from the source and ignores the one sent.
 */
export async function runtimeSaveDailyPlan(
  date: string,
  body: { items: (DailyItemDraft & { id?: string })[]; status: DailyPlanStatus; expected_revision: number },
): Promise<DailyPlan> {
  const data = await fetchJson<{ ok: boolean; plan: DailyPlan }>(dayPath(date), { method: 'PUT', body: JSON.stringify(body) })
  return data.plan
}

export async function runtimeSetDailyItemDone(date: string, itemId: string, done: boolean, expectedRevision: number): Promise<DailyPlan> {
  const data = await fetchJson<{ ok: boolean; plan: DailyPlan }>(`${dayPath(date)}/items/${encodeURIComponent(itemId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ done, expected_revision: expectedRevision }),
  })
  return data.plan
}

export async function runtimeSaveDailyReview(date: string, body: DailyReviewInput): Promise<{ review: DailyReview; inferences: ContextItem[] }> {
  const data = await fetchJson<{ ok: boolean; review: DailyReview; inferences: ContextItem[] }>(`${dayPath(date)}/review`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return { review: data.review, inferences: data.inferences || [] }
}

/** Newest first. */
export async function runtimeDailyReviews(limit = 30): Promise<DailyReview[]> {
  const data = await fetchJson<{ ok: boolean; reviews: DailyReview[] }>(`/v1/daily/reviews?limit=${limit}`)
  return data.reviews || []
}

/** DAILY-RECALL-001: the one old highlight the evening review asks about, or null. */
export async function runtimeDailyRecall(date: string): Promise<DailyRecall | null> {
  // The 14-day rule compares the person's local dates.
  const data = await fetchJson<{ ok: boolean; recall: DailyRecall | null }>(`${dayPath(date)}/recall?tz_offset_minutes=${-new Date().getTimezoneOffset()}`)
  return data.recall
}

export async function runtimeAnswerDailyRecall(date: string, recallId: string, answer: DailyRecallAnswer): Promise<DailyReview | null> {
  const data = await fetchJson<{ ok: boolean; review: DailyReview | null }>(`${dayPath(date)}/recall`, {
    method: 'POST',
    body: JSON.stringify({ answer, recall_id: recallId, tz_offset_minutes: -new Date().getTimezoneOffset() }),
  })
  return data.review
}

/** Oldest first, ending today in the person's local time. */
export async function runtimeActivityYear(days = 371): Promise<ActivityDay[]> {
  const offset = -new Date().getTimezoneOffset()
  const data = await fetchJson<{ ok: boolean; days: ActivityDay[] }>(`/v1/activity/year?days=${days}&tz_offset_minutes=${offset}`)
  return data.days || []
}

export interface WeeklyEvidence { id: string; kind: 'change' | 'review' | 'recall' | 'observation'; at: string; text: string }

/** One local week (Monday to Sunday). Numbers and evidence are records; the summary is a model's text, every sentence citing evidence ids. */
export interface WeeklyReview {
  week: { start: string; end: string }
  numbers: {
    changes: number; changes_by_kind: Record<string, number>; reviews: number; plans_confirmed: number
    plan_items: number; plan_items_done: number; recall_answers: number; observations: number; empty: boolean
  }
  evidence: WeeklyEvidence[]
  /** Monday of the newest finished week that holds a record; null until there is one. */
  latest_ended_week: string | null
  summary: { sentences: { text: string; cites: string[] }[]; at: string | null; route: string | null; stale: boolean } | null
}

/** `week` is any local date inside the week; omitted means the current local week. Never calls a model. */
export async function runtimeWeeklyReview(week?: string): Promise<WeeklyReview> {
  const q = `${week ? `week=${week}&` : ''}tz_offset_minutes=${-new Date().getTimezoneOffset()}`
  const data = await fetchJson<{ ok: boolean } & WeeklyReview>(`/v1/reviews/weekly?${q}`)
  return data
}

/** Asks the model for the week's summary. Rejects when the model fails; the numbers stay. */
export async function runtimeWriteWeeklySummary(week: string): Promise<WeeklyReview> {
  return fetchJson<{ ok: boolean } & WeeklyReview>('/v1/reviews/weekly', {
    method: 'POST',
    body: JSON.stringify({ week, tz_offset_minutes: -new Date().getTimezoneOffset() }),
  })
}

/** One row of the change log (GET /v1/changes). `summary` is English and carries titles, so the screen builds its own sentence. */
export interface ChangeRow { id: string; at: string; kind: string; subject_kind: string; subject_id: string; summary: string; refs: string[] }

/** Rows between two local dates (inclusive, either may be omitted), oldest first. */
export async function runtimeChanges(range: { since?: string; until?: string }): Promise<ChangeRow[]> {
  const q = new URLSearchParams({ tz_offset_minutes: String(-new Date().getTimezoneOffset()) })
  if (range.since) q.set('since', range.since)
  if (range.until) q.set('until', range.until)
  return (await fetchJson<{ ok: boolean; changes: ChangeRow[] }>(`/v1/changes?${q}`)).changes
}

/** Whether this Workspace still owes the first-run flow: never finished, and holds nothing yet. */
export const runtimeFirstRun = () => fetchJson<{ tenant_id: string; done: boolean; empty: boolean; needed: boolean }>('/v1/first-run')

export const runtimeFirstRunDone = () => fetchJson<{ done: boolean }>('/v1/first-run', { method: 'POST', body: '{}' })

/** One declared Personal Context item the person typed. */
export async function runtimeAddContext(category: 'PROFILE' | 'PROJECT' | 'GOAL' | 'PREFERENCE', title: string, content: string): Promise<ContextItem> {
  const data = await fetchJson<{ ok: boolean; item: ContextItem }>('/v1/context', {
    method: 'POST', body: JSON.stringify({ category, title, content }),
  })
  return data.item
}

export async function runtimeContext(category: string): Promise<ContextItem[]> {
  const data = await fetchJson<{ ok: boolean; items: ContextItem[] }>(`/v1/context?category=${encodeURIComponent(category)}`)
  return data.items || []
}

/** An edit supersedes: the answer is a new item with a new id. */
export async function runtimeEditContext(id: string, content: string, title?: string): Promise<ContextItem> {
  const data = await fetchJson<{ ok: boolean; item: ContextItem }>(`/v1/context/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(title === undefined ? { content } : { title, content }),
  })
  return data.item
}

export async function runtimeDeleteContext(id: string): Promise<void> {
  await fetchJson(`/v1/context/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

// --- Self document (SELF-DOCUMENT-001): a projection of Self items, plus one narrative per section ---

export type SelfNarrative = {
  id: string
  category: string
  /** Sentences end with [ctx_…] cites of this section's items. */
  text: string
  cites: string[]
  author: 'SAI' | 'OWNER'
  lifecycle: 'CANDIDATE' | 'CONFIRMED'
  route: string
  supersedes: string | null
  created_at: string
}
export type SelfDocItem = ContextItem & {
  source: {
    provenance: string; origin: string; thread_title: string | null; run_count: number; quote: string | null
    /** PC-EVIDENCE-001: an observation written by the daily review. */
    daily_review: boolean
    /** PC-EVIDENCE-001: the person's words in the source turn. null: no turn on record; missing: the turn or its thread is gone. */
    turn: { state: 'found'; thread_id: string; message_id: string; at: string; text: string } | { state: 'missing' } | null
  }
  /** Where this item sits in the claim contract: the claim id (root of its correction chain) and the version. */
  claim: { id: string; version: number } | null
}
export type SelfDocSection = { category: string; narrative: SelfNarrative | null; confirmed: SelfDocItem[]; candidates: SelfDocItem[] }
export type SelfDocChange = {
  item_id: string; category: string; title: string; content: string
  kind: 'added' | 'corrected' | 'archived' | 'rejected'; at: string
  previous?: { title: string; content: string }
}
export type SelfDocument = {
  sections: SelfDocSection[]
  changes: SelfDocChange[]
  /** The engine 更新 would use (null: none configured). */
  route: { provider: string; model: string | null; external: boolean } | null
}

export async function runtimeSelfDocument(): Promise<SelfDocument> {
  return (await fetchJson<{ ok: boolean; document: SelfDocument }>('/v1/self/document')).document
}

/** 「你認識的你」 (ADR-119): the person's own Markdown note. `note` is null before the first save. */
export type AboutYouNote = { version_id: string; markdown: string; updated_at: string }
/** `portrait_enabled` (ADR-120): Sai writes 「Sai 認識的你」 and every chat carries its digest. */
export type AboutYou = { tenant_id: string; note: AboutYouNote | null; reading_enabled: boolean; portrait_enabled: boolean; max_chars: number }

export async function runtimeAboutYou(): Promise<AboutYou> {
  const { tenant_id, note, reading_enabled, portrait_enabled, max_chars } = await fetchJson<{ ok: boolean } & AboutYou>('/v1/about-you')
  return { tenant_id, note, reading_enabled, portrait_enabled, max_chars }
}

/** 409 version_conflict when another window saved first; 413 too_long over max_chars. `written` is false for unchanged text. */
export async function runtimeSaveAboutYou(markdown: string, baseVersionId: string | null, keepalive = false): Promise<{ written: boolean; note: AboutYouNote | null }> {
  const body = JSON.stringify({ markdown, base_version_id: baseVersionId })
  // Browsers refuse a keepalive body over 64 KiB. A larger one goes as a plain request; the page's leave prompt covers it.
  return fetchJson('/v1/about-you/note', { method: 'PUT', body, keepalive: keepalive && new TextEncoder().encode(body).length < 60_000 })
}

async function putAboutYouSettings(body: Partial<Pick<AboutYou, 'reading_enabled' | 'portrait_enabled'>>): Promise<AboutYou> {
  const { tenant_id, note, reading_enabled, portrait_enabled, max_chars } = await fetchJson<{ ok: boolean } & AboutYou>('/v1/about-you/settings', { method: 'PUT', body: JSON.stringify(body) })
  return { tenant_id, note, reading_enabled, portrait_enabled, max_chars }
}

/** Off: Sai does not read the note at all. */
export function runtimeSetAboutYouReading(on: boolean): Promise<AboutYou> {
  return putAboutYouSettings({ reading_enabled: on })
}

/** Off: Sai stops writing 「Sai 認識的你」 and no chat carries it. */
export function runtimeSetPortraitEnabled(on: boolean): Promise<AboutYou> {
  return putAboutYouSettings({ portrait_enabled: on })
}

// --- 「Sai 認識的你」 (ADR-120): the article Sai writes; the person may edit any section ---

export type PortraitCite =
  | { kind: 'pc'; id: string; title: string; content: string; category: string; settled: boolean; claim_id: string | null }
  | { kind: 'msg'; id: string; thread_id: string; thread_title: string; at: string; text: string }
  | { kind: 'page'; version_id: string; quote: string }
/** Worked out at each read: the person's page, a guess, a chat message, or confirmed items only. */
export type PortraitBasis = 'SELF_PAGE' | 'GUESS' | 'CONVERSATION' | 'CONFIRMED'
export type PortraitSentence = { id: string; text: string; basis: PortraitBasis; cites: PortraitCite[] }
export type PortraitSection = {
  id: string; heading: string; author: 'SAI' | 'USER'; rev: number
  /** The person's text, for a section they wrote. */
  text: string
  sentences: PortraitSentence[]
  /** Sai's new text for a section the person wrote. */
  proposal: { heading: string; text: string } | null
  /** Personal Context item ids this section cites: its 依據. */
  items: string[]
}
export type Portrait = { version_id: string; version: number; title: string; locale: string; updated_at: string; sections: PortraitSection[] }
export type PortraitRun = { at: string; trigger: string; outcome: string; tokens_in: number; tokens_out: number; dropped_sentences: number; route: string; error: string | null }
export type PortraitState = {
  portrait: Portrait | null
  running: boolean
  enabled: boolean
  route: SelfDocument['route']
  reading_page: boolean
  has_material: boolean
  last_run: PortraitRun | null
  last_outcome: { outcome: string; at: string; trigger: string } | null
}

export async function runtimePortrait(): Promise<PortraitState> {
  const { ok: _ok, ...state } = await fetchJson<{ ok: boolean } & PortraitState>('/v1/self/portrait')
  return state
}

/** 'open': the tab opened with no article; 'button': 立即更新. started: Sai is writing (202); otherwise `reason` says why not. */
export async function runtimeRefreshPortrait(trigger: 'open' | 'button', locale: string): Promise<{ started: boolean; reason?: string }> {
  return fetchJson('/v1/self/portrait/refresh', { method: 'POST', body: JSON.stringify({ trigger, locale }) })
}

/** The person rewrites one section; 409 section_conflict when it changed since `baseRev`. */
export async function runtimeEditPortraitSection(id: string, heading: string, text: string, baseRev: number): Promise<Portrait> {
  return (await fetchJson<{ ok: boolean; portrait: Portrait }>(`/v1/self/portrait/sections/${encodeURIComponent(id)}`, {
    method: 'POST', body: JSON.stringify({ heading, text, base_rev: baseRev }),
  })).portrait
}

export async function runtimeAnswerPortraitProposal(id: string, action: 'accept' | 'dismiss', baseRev: number): Promise<Portrait> {
  return (await fetchJson<{ ok: boolean; portrait: Portrait }>(`/v1/self/portrait/sections/${encodeURIComponent(id)}/proposal`, {
    method: 'POST', body: JSON.stringify({ action, base_rev: baseRev }),
  })).portrait
}

/** The Owner pressed 更新. 409 owner_narrative_exists until `overwrite`; 422 no_usable_narrative when no sentence had a cite. */
export async function runtimeGenerateNarrative(category: string, overwrite = false): Promise<{ narrative: SelfNarrative; dropped_sentences: number }> {
  return fetchJson(`/v1/self/narrative/${encodeURIComponent(category)}/generate`, { method: 'POST', body: JSON.stringify(overwrite ? { overwrite: true } : {}) })
}

/** {text}: the Owner's rewrite; {confirm: true}: 這樣對. Neither changes a Self item. */
export async function runtimeUpdateNarrative(category: string, body: { text: string } | { confirm: true }): Promise<SelfNarrative> {
  return (await fetchJson<{ ok: boolean; narrative: SelfNarrative }>(`/v1/self/narrative/${encodeURIComponent(category)}`, { method: 'POST', body: JSON.stringify(body) })).narrative
}

/** A correction is a declaration: a new item supersedes this one (the answer has a new id). */
export async function runtimeCorrectContext(id: string, content: string, title?: string): Promise<ContextItem> {
  return (await fetchJson<{ ok: boolean; item: ContextItem }>(`/v1/context/${encodeURIComponent(id)}/correct`, {
    method: 'POST',
    body: JSON.stringify(title ? { content, title } : { content }),
  })).item
}

// --- Personal Context read as claims (ADR-112 §5): one claim per correction chain ---

export type PersonalContextClaim = Pick<TopicClaim, 'id' | 'version' | 'text' | 'status' | 'at'>

/** One category's claims; `status` is a comma list (default candidate,confirmed). */
export async function runtimePersonalContextClaims(category: string, status?: string): Promise<PersonalContextClaim[]> {
  const q = new URLSearchParams({ scope: `personal_context:${category}`, ...(status ? { status } : {}) })
  return (await fetchJson<{ ok: boolean; claims: PersonalContextClaim[] }>(`/v1/claims?${q}`)).claims
}

// --- Growth (SAI-V4-PRODUCTION-M6a): MVP-004 Outcomes and MVP-005 Proposals, existing contracts only ---

/** An Outcome as GET /v1/outcomes returns it. DAILY_REVIEW outcomes are review reflections: no run, never learned from (ADR-065). */
export type GrowthOutcome = {
  id: string
  run_id: string
  created_at: string
  outcome_type: string
  result: string
  feedback: string
  user_confirmed: boolean
  origin: 'RUN' | 'DAILY_REVIEW'
  review_id: string | null
}

/** An Adjustment Proposal. APPLIED exists in the schema only: no executor writes it (MVP-005). */
export type AdjustmentProposal = {
  id: string
  created_at: string
  source_review_id: string
  source_run_ids: string[]
  observation: string
  proposed_change: string
  target_scope: string
  expected_benefit: string
  risk: string
  confidence: number
  status: 'PROPOSED' | 'APPROVED' | 'REJECTED' | 'APPLIED'
  /** PROPOSAL-ZH-TW-001: the allow-listed data behind the English sentences. Empty on a proposal made before it. */
  metadata?: {
    review_class?: string
    outcome_count?: number
    outcome_type?: string | null
    capability?: string | null
    direction?: 'positive' | 'negative'
    failed_provider?: string | null
    suggested_target?: string | null
  }
}

/** Newest first. */
export async function runtimeOutcomes(limit = 50): Promise<GrowthOutcome[]> {
  const data = await fetchJson<{ ok: boolean; outcomes: GrowthOutcome[] }>(`/v1/outcomes?limit=${limit}`)
  return data.outcomes || []
}

export async function runtimeProposals(limit = 50): Promise<AdjustmentProposal[]> {
  const data = await fetchJson<{ ok: boolean; proposals: AdjustmentProposal[] }>(`/v1/proposals?limit=${limit}`)
  return data.proposals || []
}

/** Records the person's decision only. Nothing applies an approved proposal. */
export async function runtimeSetProposalStatus(id: string, status: 'APPROVED' | 'REJECTED'): Promise<AdjustmentProposal> {
  const data = await fetchJson<{ ok: boolean; item: AdjustmentProposal }>(`/v1/proposals/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify({ status }),
  })
  return data.item
}

// --- Growth loop and Skills (SAI-V4-PRODUCTION-M6b, ADR-068) -----------------

export type MemoryKind = 'CASE' | 'PATTERN' | 'PROCEDURE'
/** CASE stays OBSERVED; PATTERN and PROCEDURE are CANDIDATE until the person confirms or rejects them. */
export type MemoryItem = {
  id: string
  kind: MemoryKind
  status: 'OBSERVED' | 'CANDIDATE' | 'CONFIRMED' | 'REJECTED'
  title: string
  content: string
  source_run_ids: string[]
  independence_keys: string[]
  evidence_count: number
  created_at: string
  /** A12: the data behind the English title and content. Records made before it carry none. */
  metadata?: MemorySummary
}
export type MemorySummary = {
  kind?: 'run_case' | 'review_case' | 'pattern' | string
  capability?: string | null
  outcome_type?: string | null
  feedback?: string
  learned?: string
  blocked?: string
  done?: string[]
  case_count?: number
}
export type NorthStar = { recalled: number; used_in_decision: number; not_recalled_60d: number }
export type SkillStatus = 'PENDING_REVIEW' | 'ENABLED' | 'DISABLED'
export type SkillSource = { kind: 'INSTALLED' | 'GROWN'; pattern_id?: string }
export type SkillSummary = {
  id: string
  name: string
  description: string
  status: SkillStatus
  source: SkillSource
  has_scripts: boolean
  file_count: number
  revision: number
  created_at: string
  updated_at: string
}
export type SkillView = SkillSummary & {
  skill_md: string
  frontmatter: Record<string, unknown>
  files: { path: string; size: number; script: boolean }[]
  scripts_note: string | null
}
export type SkillTrialCase = { id: string; title: string; content: string; created_at: string; shared_tokens: number }

/** Newest first. Read-only. */
export async function runtimeMemory(kind?: MemoryKind, limit = 100): Promise<MemoryItem[]> {
  const q = new URLSearchParams({ limit: String(limit), ...(kind ? { kind } : {}) })
  const data = await fetchJson<{ ok: boolean; items: MemoryItem[] }>(`/v1/memory?${q}`)
  return data.items || []
}

/** PATTERN / PROCEDURE only: the person's decision. */
export async function runtimeSetMemoryStatus(id: string, status: 'CONFIRMED' | 'REJECTED'): Promise<void> {
  await fetchJson(`/v1/memory/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify({ status }) })
}

/** The latest Outcome of a run, or null when it has none. */
export async function runtimeRunOutcome(runId: string): Promise<GrowthOutcome | null> {
  try {
    return (await fetchJson<{ ok: boolean; outcome: GrowthOutcome }>(`/v1/runs/${encodeURIComponent(runId)}/outcome`)).outcome
  } catch (err) {
    if (err instanceof RuntimeHttpError && err.status === 404) return null
    throw err
  }
}

/** N2: "Useful" / "Not useful" on an answer, confirmed by the person. */
export async function runtimeRecordFeedback(runId: string, useful: boolean): Promise<GrowthOutcome> {
  const data = await fetchJson<{ ok: boolean; outcome: GrowthOutcome }>(`/v1/runs/${encodeURIComponent(runId)}/outcome`, {
    method: 'POST',
    body: JSON.stringify({ outcome_type: useful ? 'ACCEPTED' : 'REJECTED', user_confirmed: true }),
  })
  return data.outcome
}

/** N5: a Self Review over recent RUN outcomes. It can only write a proposal. */
export async function runtimeSelfReview(outcomeIds: string[]): Promise<{ proposal: AdjustmentProposal | null }> {
  const data = await fetchJson<{ ok: boolean; proposal: AdjustmentProposal | null }>('/v1/reviews', {
    method: 'POST',
    body: JSON.stringify({ outcome_ids: outcomeIds }),
  })
  return { proposal: data.proposal ?? null }
}

export async function runtimeNorthStar(): Promise<NorthStar> {
  const d = await fetchJson<{ ok: boolean } & NorthStar>('/v1/metrics/north-star')
  return { recalled: d.recalled, used_in_decision: d.used_in_decision, not_recalled_60d: d.not_recalled_60d }
}

/** N4: the person turns a saved review into one Case. Idempotent: `created` is false when it already was one. */
export async function runtimeReviewCase(date: string): Promise<{ created: boolean }> {
  const data = await fetchJson<{ ok: boolean; created: boolean }>(`${dayPath(date)}/review/case`, { method: 'POST', body: '{}' })
  return { created: Boolean(data.created) }
}

const skillPath = (id: string) => `/v1/skills/${encodeURIComponent(id)}`

export async function runtimeSkills(): Promise<SkillSummary[]> {
  return (await fetchJson<{ ok: boolean; skills: SkillSummary[] }>('/v1/skills')).skills || []
}

export async function runtimeSkill(id: string): Promise<SkillView> {
  return (await fetchJson<{ ok: boolean; skill: SkillView }>(skillPath(id))).skill
}

/** Stores the package as PENDING_REVIEW; nothing is installed. */
export async function runtimeImportSkill(zipBase64: string): Promise<SkillView> {
  return (await fetchJson<{ ok: boolean; skill: SkillView }>('/v1/skills/import', { method: 'POST', body: JSON.stringify({ zip_base64: zipBase64 }) })).skill
}

/** Writes nothing: a SKILL.md draft from a CONFIRMED Pattern. */
export async function runtimeDraftSkill(patternId: string): Promise<string> {
  return (await fetchJson<{ ok: boolean; skill_md: string }>('/v1/skills/draft', { method: 'POST', body: JSON.stringify({ pattern_id: patternId }) })).skill_md
}

/** A grown skill (or a new revision of one) as PENDING_REVIEW. */
export async function runtimeSaveGrownSkill(skillMd: string, patternId: string, replaces?: string): Promise<SkillView> {
  const body = { skill_md: skillMd, source: { kind: 'GROWN', pattern_id: patternId }, ...(replaces ? { replaces } : {}) }
  return (await fetchJson<{ ok: boolean; skill: SkillView }>('/v1/skills', { method: 'POST', body: JSON.stringify(body) })).skill
}

export async function runtimeInstallSkill(id: string): Promise<SkillView> {
  return (await fetchJson<{ ok: boolean; skill: SkillView }>(`${skillPath(id)}/install`, { method: 'POST', body: '{}' })).skill
}

export async function runtimeSetSkillEnabled(id: string, enabled: boolean): Promise<SkillView> {
  return (await fetchJson<{ ok: boolean; skill: SkillView }>(skillPath(id), { method: 'PATCH', body: JSON.stringify({ enabled }) })).skill
}

export async function runtimeDeleteSkill(id: string): Promise<void> {
  await fetchJson(skillPath(id), { method: 'DELETE' })
}

export async function runtimeSkillTrial(id: string): Promise<SkillTrialCase[]> {
  return (await fetchJson<{ ok: boolean; cases: SkillTrialCase[] }>(`${skillPath(id)}/trial`)).cases || []
}

/** The Claude-layout zip, as bytes. */
export async function runtimeExportSkill(id: string): Promise<Blob> {
  const res = await fetch(`${getRuntimeApiBase()}${skillPath(id)}/export`)
  noteRuntimeReachable()
  if (!res.ok) throw await httpError(res)
  return res.blob()
}

// ── M7 sandbox launcher (ADR-069): always on the person's runtime, never the sandbox ──

/** `instance_id` is a non-secret id of the one sandbox process this runtime started (null when not running). */
export type SandboxStatus = { running: boolean; port: number | null; seeded_at: string | null; instance_id?: string | null }
export type SandboxIdentity = { sandbox?: boolean; workspace_id?: string; instance_id?: string }

/** What the listener on a sandbox port says it is. Asked of that port directly, never of the person's runtime. */
export function runtimeSandboxIdentity(port: number): Promise<SandboxIdentity> {
  return fetchJson('/v1/sandbox/identity', undefined, `http://127.0.0.1:${port}`)
}

export function runtimeSandboxStatus(): Promise<SandboxStatus> {
  return fetchJson('/v1/sandbox/status', undefined, BASE)
}

export async function runtimeSandboxAction(action: 'start' | 'reset' | 'stop'): Promise<void> {
  await fetchJson(`/v1/sandbox/${action}`, { method: 'POST', body: '{}' }, BASE)
}

// ── Region page: summary versions and the claim store (ADR-112, SAI-383) ──

export interface SummaryVersion { id: string; n: number; text: string; why: string; source_ids: string[]; at: string }

/** Every version of one summary, oldest first. `subjectId` is the essence key, such as `region:<dom_id>`. */
export async function runtimeSummaryVersions(subjectId: string, language = ''): Promise<SummaryVersion[]> {
  const q = language ? `?language=${encodeURIComponent(language)}` : ''
  return (await fetchJson<{ versions: SummaryVersion[] }>(`/v1/versions/${encodeURIComponent(subjectId)}${q}`)).versions ?? []
}

export type ClaimStatus = 'candidate' | 'confirmed' | 'rejected' | 'retired' | 'archived'
export type ClaimAction = 'confirm' | 'correct' | 'edit' | 'reject' | 'retire' | 'archive' | 'restore'
export type ClaimBucket = 'support' | 'quote_only' | 'mismatch' | 'counter'

export interface ClaimEvidenceView {
  id: string
  side: 'support' | 'counter'
  ref: { source_id: string; segment_id: string | null; quote: string; independence_key: string; source_rev: string | null; context?: string | null; origin: string }
  quote_check: { label?: string }
  support_label: 'ENTAILED' | 'CONTRADICTED' | 'NEUTRAL' | 'UNCHECKED'
  /** Which check set the label: a local check name (numbers, negation, ...), model or contrast. */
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
}

export interface ClaimIntegrity { skipped_lines: number; duplicate_ops: number; invalid_ops: number }

/** The claims with evidence in this region. A claim with evidence in two regions is in both lists. */
export async function runtimeRegionClaims(regionId: string, all = false): Promise<{ claims: TopicClaim[]; integrity: ClaimIntegrity }> {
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

/** ClaimStore writes. The star map listens and refetches library claims. It does not poll. */
export const CLAIMS_CHANGED_EVENT = 'sai:claims'

function claimsChanged() {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(CLAIMS_CHANGED_EVENT))
}

/** One Owner decision on the version the Owner saw, for library and Personal Context claims alike. 409 stale_version, bad_transition or duplicate_of when it no longer fits; 400 text_empty, text_too_long or not_supported_for_personal_context. */
export async function runtimeClaimAct(id: string, action: ClaimAction, version: number, text?: string): Promise<TopicClaim> {
  const body = action === 'correct' || action === 'edit' ? { version, text } : { version }
  const claim = (await fetchJson<{ claim: TopicClaim }>(`/v1/claims/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify(body) })).claim
  claimsChanged()
  return claim
}

export interface SupportCheckPreview {
  ok: boolean
  error: 'no_model' | 'nothing_to_check' | null
  purpose: string
  provider: string | null
  models: string[]
  evidence: number
  calls: number
  /** Upper bound, one token per character. Sai has no price table, so `price` stays null. */
  tokens_est: number
  price: null
  scope: string
}

/** support: the semantic check of the region's quotes. contradiction: claims and other claims' quotes that may disagree. */
export type ClaimCheckKind = 'support' | 'contradiction'

/** What one asked item came to: the label its claim now carries from this answer. */
export type ClaimCheckOutcome = 'supports' | 'not_supported' | 'opposite' | 'unclear' | 'no_answer'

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
  /** Set when a call failed: the run stopped there; answers before it are written. */
  error: string | null
}

export interface ClaimCheckJob {
  id: string
  state: 'running' | 'done' | 'failed'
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
  const consent = { purpose: shown.purpose, provider: shown.provider, models: shown.models, scope: shown.scope }
  return (await fetchJson<{ job: ClaimCheckJob }>(`/v1/claims/${kind}-check/jobs`, { method: 'POST', body: JSON.stringify({ region_id: regionId, consent }) })).job
}

/** The job's status. A finished job has written its labels, so the claims are read again. */
export async function runtimeClaimCheckJob(jobId: string, kind: ClaimCheckKind = 'support'): Promise<ClaimCheckJob> {
  const job = (await fetchJson<{ job: ClaimCheckJob }>(`/v1/claims/${kind}-check/jobs/${encodeURIComponent(jobId)}`)).job
  if (job.state !== 'running') claimsChanged()
  return job
}
