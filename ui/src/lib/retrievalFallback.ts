/** Reasons a person can act on when a turn searched by words because vector or rerank did not run. */

export const RETRIEVAL_FALLBACK_REASONS = ['quota_exhausted', 'missing_key', 'timeout', 'unreachable', 'host_unreachable', 'not_installed'] as const

export type RetrievalFallbackReason = (typeof RETRIEVAL_FALLBACK_REASONS)[number]

const REASONS: readonly string[] = RETRIEVAL_FALLBACK_REASONS

export function asRetrievalFallback(value: unknown): RetrievalFallbackReason | null {
  return typeof value === 'string' && REASONS.includes(value) ? (value as RetrievalFallbackReason) : null
}

/** The notice for one turn, or null for hybrid, an explicit pick, and every other lexical reason. */
export function retrievalFallback(raw: unknown): { mode: 'lexical'; reason: RetrievalFallbackReason } | null {
  if (raw === null || typeof raw !== 'object') return null
  const rec = raw as { mode?: unknown; reason?: unknown; cause?: unknown }
  const reason = rec.reason === 'provider_resting' ? rec.cause : rec.reason
  const named = asRetrievalFallback(reason)
  if (rec.mode !== 'lexical' || named === null) return null
  return { mode: 'lexical', reason: named }
}
