/** Pure helpers for Calm AI Engines UX (RUNTIME-SETTINGS-002.1). */

import type { ReportedUsage } from '../../lib/runtimeApi'

/** Progress bar only when provider returned both numerator and denominator. */
export function hasAuthoritativeQuota(reported: ReportedUsage): boolean {
  return !!(reported && typeof reported.used === 'number' && reported.limit > 0)
}

/** Fields that must never appear on the default engine card. */
export const CARD_FORBIDDEN_SUBSTRINGS = [
  'DASHSCOPE_API_KEY',
  'ANTHROPIC_API_KEY',
  'OPENAI_API_KEY',
  'MOONSHOT_API_KEY',
  'GROQ_API_KEY',
  'AllocationQuota',
  'FreeTierOnly',
  'fallback_order',
  'cooldown_until',
  'env override',
] as const

export type CardSurface = {
  label: string
  model: string
  status: string
  enabled: boolean
}

/** What a non-technical user sees on a card — nothing else. */
export function cardSurface(input: {
  label: string
  model: string
  statusLabel: string
  enabled: boolean
}): CardSurface {
  return {
    label: input.label,
    model: input.model,
    status: input.statusLabel,
    enabled: input.enabled,
  }
}

export function surfaceContainsForbidden(text: string): string | null {
  for (const bad of CARD_FORBIDDEN_SUBSTRINGS) {
    if (text.includes(bad)) return bad
  }
  return null
}
