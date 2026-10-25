/** MODEL-CHAIN-001: one move to the next model of the same provider during a turn. */
export interface ModelSwitch { provider: string; from: string; to: string; reason: string }

/** Reasons with their own words; any other reason reads as "not answering now". */
export const SWITCH_REASONS = ['QUOTA_EXHAUSTED', 'QUOTA_NEARLY_USED', 'QUOTA_EXPIRED', 'BILLING_REQUIRED', 'INVALID_MODEL', 'RATE_LIMITED']

/** The switches stored on an assistant message (`metadata.model_switches`); malformed rows are dropped. */
export function switchesOf(raw: unknown): ModelSwitch[] {
  if (!Array.isArray(raw)) return []
  return raw.filter((s): s is ModelSwitch => !!s && typeof s.from === 'string' && typeof s.to === 'string')
    .map((s) => ({ provider: String(s.provider ?? ''), from: s.from, to: s.to, reason: String(s.reason ?? '') }))
}

/** The i18n key under saiChat `switch.` for a reason. */
export function switchReasonKey(reason: string): string {
  return SWITCH_REASONS.includes(reason) ? reason : 'other'
}
