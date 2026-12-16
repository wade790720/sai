/** One move during a turn from a model that did not answer (`provider`, `from`) to the next model called, of any provider.
 *  `fewerSources`: the model it moved from would have read more sources this turn. */
export interface ModelSwitch { provider: string; from: string; to: string; reason: string; fewerSources: boolean }

/** Reasons with their own words; any other reason reads as "not answering now". */
export const SWITCH_REASONS = ['QUOTA_EXHAUSTED', 'BILLING_REQUIRED', 'INVALID_MODEL', 'RATE_LIMITED', 'AUTH_FAILED']

/** The switches stored on an assistant message (`metadata.model_switches`); malformed rows are dropped. */
export function switchesOf(raw: unknown): ModelSwitch[] {
  if (!Array.isArray(raw)) return []
  return raw.filter((s): s is ModelSwitch => !!s && typeof s.from === 'string' && typeof s.to === 'string')
    .map((s) => ({
      provider: String(s.provider ?? ''), from: s.from, to: s.to, reason: String(s.reason ?? ''),
      fewerSources: (s as { fewer_sources?: unknown }).fewer_sources === true,
    }))
}

/** The i18n key under saiChat `switch.` for a reason. */
export function switchReasonKey(reason: string): string {
  return SWITCH_REASONS.includes(reason) ? reason : 'other'
}
