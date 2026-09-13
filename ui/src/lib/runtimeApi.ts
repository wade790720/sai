/**
 * Optional Sai Core local runtime client (RUNTIME-002).
 *
 * Browser → http://127.0.0.1:8787 → SaiCore → ModelRouter
 * Never send provider credentials from the browser.
 *
 * Enable with: VITE_SAI_API=http://127.0.0.1:8787
 * Start backend: python -m sai.runtime.server
 */

const BASE = (import.meta.env.VITE_SAI_API as string | undefined)?.replace(/\/$/, '') ?? ''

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
}

export async function runtimeStatus(): Promise<Record<string, unknown>> {
  if (!BASE) throw new Error('VITE_SAI_API not configured')
  const res = await fetch(`${BASE}/v1/status`)
  if (!res.ok) throw new Error(`runtime status HTTP ${res.status}`)
  return res.json()
}

export async function runtimeChat(
  input: string,
  opts?: { capability?: string; selected_context?: RuntimeSelectedContext; locale?: string },
): Promise<RuntimeChatResponse> {
  if (!BASE) throw new Error('VITE_SAI_API not configured')
  const res = await fetch(`${BASE}/v1/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      input,
      capability: opts?.capability,
      selected_context: opts?.selected_context,
      locale: opts?.locale,
    }),
  })
  if (!res.ok) throw new Error(`runtime chat HTTP ${res.status}`)
  return res.json()
}

export async function runtimeClearSession(): Promise<void> {
  if (!BASE) throw new Error('VITE_SAI_API not configured')
  await fetch(`${BASE}/v1/session/clear`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
}
