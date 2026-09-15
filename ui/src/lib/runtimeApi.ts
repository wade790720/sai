/**
 * Sai Core local runtime client.
 *
 * Browser → http://127.0.0.1:8787 → SaiCore → ModelRouter
 * Never send provider credentials from the browser.
 *
 * Default: http://127.0.0.1:8787
 * Override: VITE_SAI_API
 * Start: python -m sai.runtime.server --live-prefer
 */

const DEFAULT_BASE = 'http://127.0.0.1:8787'

const BASE = (
  (import.meta.env.VITE_SAI_API as string | undefined)?.trim() || DEFAULT_BASE
).replace(/\/$/, '')

export function getRuntimeApiBase(): string {
  return BASE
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
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
  })
  if (!res.ok) {
    throw new Error(`runtime HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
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
      metadata,
    }),
  })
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

export type ConversationMessage = {
  id: string
  thread_id: string
  workspace_id: string
  role: 'USER' | 'ASSISTANT' | string
  content: string
  created_at: string
  run_id?: string | null
  metadata?: Record<string, unknown>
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

/** Save allowlisted keys to local `.env.local` via Sai runtime. Never store in browser. */
export async function runtimeSaveProviderKeys(
  keys: Partial<
    Record<'openai' | 'anthropic' | 'kimi' | 'llama4' | 'qwen', string>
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
