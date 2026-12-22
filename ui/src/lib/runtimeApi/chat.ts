import type { EgressRoute } from '../../features/home/attachments/model'
import { fetchJson, getRuntimeApiBase, httpError, RuntimeHttpError } from './http'
import type { SearchConsentGrant } from './research'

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

/** Where one logical send stands (RUNTIME-DURABILITY-001), ids and states only. */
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

export type ChatSendOpts = {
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
  signal?: AbortSignal
}

function chatPayload(input: string, opts?: ChatSendOpts, stream?: boolean) {
  const metadata = { ...(opts?.metadata || {}) }
  if (opts?.provider) metadata.provider = opts.provider
  return {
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
    ...(stream ? { stream: true } : {}),
  }
}

export async function runtimeChat(input: string, opts?: ChatSendOpts): Promise<RuntimeChatResponse> {
  return fetchJson('/v1/chat', {
    method: 'POST',
    body: JSON.stringify(chatPayload(input, opts)),
  })
}

export type TurnStage = 'retrieving' | 'preparing'

export type TurnSseEvent =
  | { kind: 'stage'; stage: TurnStage; cite_ids?: string[] }
  | { kind: 'chunk'; text: string }
  | { kind: 'answer'; body: RuntimeChatResponse & { thread?: ConversationThread } }
  | { kind: 'error'; body: { ok: false; error: string; message?: string; durable?: boolean } }
  | { kind: 'end' }

/** One SSE frame. A comment line (the jobs-stream ping) yields null. */
export function turnEventFromBlock(block: string): TurnSseEvent | null {
  let name = ''
  const data: string[] = []
  for (const raw of block.split('\n')) {
    const line = raw.endsWith('\r') ? raw.slice(0, -1) : raw
    if (!line || line.startsWith(':')) continue
    const cut = line.indexOf(':')
    const field = cut === -1 ? line : line.slice(0, cut)
    const value = cut === -1 ? '' : line.slice(cut + 1).replace(/^ /, '')
    if (field === 'event') name = value
    else if (field === 'data') data.push(value)
  }
  if (!name) return null
  let parsed: unknown = {}
  if (data.length) {
    try {
      parsed = JSON.parse(data.join('\n'))
    } catch {
      return null
    }
  }
  const body = parsed !== null && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : {}
  if (name === 'stage' && (body.stage === 'retrieving' || body.stage === 'preparing')) {
    const cite_ids = Array.isArray(body.cite_ids)
      ? body.cite_ids.filter((id): id is string => typeof id === 'string')
      : undefined
    return cite_ids ? { kind: 'stage', stage: body.stage, cite_ids } : { kind: 'stage', stage: body.stage }
  }
  if (name === 'chunk' && typeof body.text === 'string') return { kind: 'chunk', text: body.text }
  if (name === 'answer') return { kind: 'answer', body: parsed as RuntimeChatResponse & { thread?: ConversationThread } }
  if (name === 'error' && typeof body.error === 'string') {
    return { kind: 'error', body: { ok: false, error: body.error, message: typeof body.message === 'string' ? body.message : undefined, durable: body.durable === false ? false : undefined } }
  }
  if (name === 'end') return { kind: 'end' }
  return null
}

export function takeSseBlocks(buffer: string, incoming: string): { blocks: string[]; rest: string } {
  const parts = (buffer + incoming).split(/\n\n/)
  const rest = parts.pop() ?? ''
  return { blocks: parts, rest }
}

function streamErrorStatus(body: { error: string; durable?: boolean }): number {
  if (body.error === 'thread_not_found' || body.error === 'turn_not_found') return 404
  if (body.error === 'turn_idempotency_conflict') return 409
  if (body.durable === false) return 500
  return 400
}

/** POST /v1/chat with stream:true. Stages and chunks arrive before the answer object. */
export async function runtimeChatStream(
  input: string,
  opts: ChatSendOpts | undefined,
  on: {
    stage?: (stage: TurnStage, citeIds?: string[]) => void
    chunk?: (text: string) => void
    answer: (body: RuntimeChatResponse & { thread?: ConversationThread }) => void
  },
): Promise<void> {
  const res = await fetch(`${getRuntimeApiBase()}/v1/chat`, {
    method: 'POST',
    signal: opts?.signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(chatPayload(input, opts, true)),
  })
  const ctype = res.headers.get('content-type') || ''
  if (!res.ok || !ctype.includes('text/event-stream')) throw await httpError(res)
  const reader = res.body?.getReader()
  if (!reader) throw new RuntimeHttpError(0, null)
  const decode = new TextDecoder()
  let rest = ''
  let answered = false
  const feed = (block: string) => {
    const ev = turnEventFromBlock(block)
    if (!ev || ev.kind === 'end') return
    if (ev.kind === 'stage') on.stage?.(ev.stage, ev.cite_ids)
    else if (ev.kind === 'chunk') on.chunk?.(ev.text)
    else if (ev.kind === 'answer') {
      answered = true
      on.answer(ev.body)
    } else {
      throw new RuntimeHttpError(streamErrorStatus(ev.body), ev.body.error, ev.body.message ?? null)
    }
  }
  try {
    for (;;) {
      const read = await reader.read()
      if (read.done) break
      const taken = takeSseBlocks(rest, decode.decode(read.value, { stream: true }))
      rest = taken.rest
      for (const block of taken.blocks) feed(block)
    }
    if (rest.trim()) feed(rest)
  } finally {
    reader.releaseLock()
  }
  if (!answered && !opts?.signal?.aborted) throw new RuntimeHttpError(0, null)
}

/** RUNTIME-DURABILITY-001: the runtime's own answer to "did my send arrive?".
 *  Throws RuntimeHttpError 404 when it did not (in this thread's scope). */
export async function runtimeTurn(clientTurnId: string, threadId?: string | null): Promise<TurnState> {
  const q = threadId ? `?thread_id=${encodeURIComponent(threadId)}` : ''
  return (await fetchJson<{ turn: TurnState }>(`/v1/turns/${encodeURIComponent(clientTurnId)}${q}`)).turn
}

/** Stops a turn that is still being written. Closing the stream alone can go unheard when a local filter sits between. */
export async function runtimeStopTurn(clientTurnId: string): Promise<void> {
  await fetchJson(`/v1/turns/${encodeURIComponent(clientTurnId)}/stop`, { method: 'POST' })
}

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
  /** KNOWLEDGE-TRUST-001: 未驗證來源 / 模型轉錄 …, never implies truth. */
  source_label?: string
  /** RUNTIME-CHAT-002: a link Sai read in this turn. */
  read_now?: boolean
  /** RUNTIME-CHAT-003B/C: an attached file's entry, page (PDFs only, real), and
   *  for an image which model-derived representation this is. */
  attachment?: boolean
  page?: number | null
  representation?: 'text' | 'ocr' | 'vision_description' | null
  authority?: string | null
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

/** RUNTIME-CHAT-002, what Sai did with a link in one turn (no page text). */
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

const JOB_KINDS = ['refine', 'reorganise', 'research', 'import', 'grow'] as const

/** SAI-474: a background job that ended. Its kind, its result, when it ended and the screen that shows it; never content. */
export type JobEnded = {
  id: string
  job: typeof JOB_KINDS[number]
  result: 'done' | 'failed'
  open: { view: string; id?: string }
  at: string
}

function jobEnded(event: RuntimeEvent): JobEnded | null {
  const m = event.safe_metadata ?? {}
  const open = m.open as JobEnded['open'] | undefined
  if (!JOB_KINDS.includes(m.job as JobEnded['job']) || (m.result !== 'done' && m.result !== 'failed')) return null
  if (typeof open?.view !== 'string') return null
  return { id: event.event_id, job: m.job as JobEnded['job'], result: m.result, open: { view: open.view, ...(typeof open.id === 'string' ? { id: open.id } : {}) }, at: event.timestamp }
}

/** Job endings as the runtime pushes them on /v1/events?stream=jobs. The browser reconnects by itself and every
 * connect replays the latest endings, so the same id can arrive again. Returns the call that stops listening.
 * An open stream holds one of the browser's 6 HTTP/1.1 connections to the runtime, so only a visible tab keeps one;
 * the replay on the next connect covers the time it was hidden. */
export function watchJobEvents(on: (job: JobEnded) => void): () => void {
  if (typeof EventSource === 'undefined') return () => undefined
  let source: EventSource | null = null
  const sync = () => {
    if (document.visibilityState === 'hidden') {
      source?.close()
      source = null
    } else if (!source || source.readyState === EventSource.CLOSED) {  // CLOSED: the browser gave up retrying
      source = new EventSource(`${getRuntimeApiBase()}/v1/events?stream=jobs`)
      source.addEventListener('job', (e) => {
        try {
          const job = jobEnded(JSON.parse((e as MessageEvent<string>).data) as RuntimeEvent)
          if (job) on(job)
        } catch { /* a line this page cannot read is skipped */ }
      })
    }
  }
  sync()
  document.addEventListener('visibilitychange', sync)
  return () => {
    document.removeEventListener('visibilitychange', sync)
    source?.close()
  }
}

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
