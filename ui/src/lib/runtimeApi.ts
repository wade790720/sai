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
      metadata,
    }),
  })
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
