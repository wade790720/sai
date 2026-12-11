/**
 * Never send provider credentials from the browser.
 *
 * VITE_SAI_API overrides the base: an absolute origin, or a same-origin path such as
 * `/api` that the dev proxy (vite.config.ts) or the hosting server forwards.
 */

import { noteRuntimeReachable, noteRuntimeUnreachable } from '../runtimeConnection'

const DEFAULT_BASE = import.meta.env.DEV ? 'http://127.0.0.1:8787' : window.location.origin

const BASE = (
  import.meta.env.VITE_SAI_API?.trim() || DEFAULT_BASE
).replace(/\/$/, '')

export function getRuntimeApiBase(): string {
  return BASE
}

/** A runtime answer that was not 2xx. `status` and the runtime's stable
 *  `code` let callers tell a definite refusal (4xx) from an unknown outcome. */
export class RuntimeHttpError extends Error {
  status: number
  code: string | null
  reason: string | null

  constructor(status: number, code: string | null, reason: string | null = null) {
    super(`runtime HTTP ${status}`)
    this.status = status
    this.code = code
    this.reason = reason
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

export async function httpError(res: Response): Promise<RuntimeHttpError> {
  let code: string | null = null
  let reason: string | null = null
  try {
    const body = (await res.json()) as { error?: string; reason?: string }
    code = body.error ?? null
    reason = body.reason ?? null
  } catch {
    /* not JSON */
  }
  return new RuntimeHttpError(res.status, code, reason)
}

export async function fetchJson<T>(path: string, init?: RequestInit, base = getRuntimeApiBase()): Promise<T> {
  try {
    const res = await fetch(`${base}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers || {}),
      },
    })
    // fetch resolves on any HTTP status, so getting here means the runtime process answered.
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
