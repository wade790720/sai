/** One move during a turn from a model that did not answer (`provider`, `from`) to the next model called, of any provider.
 *  `toProvider`: '' on a switch stored before the runtime named it.
 *  `local`, `toLocal`: that model runs on this computer. False on a switch stored before the runtime kept it.
 *  `fewerSources`: the model it moved from would have read more sources this turn. */
export interface ModelSwitch { provider: string; from: string; to: string; toProvider: string; reason: string; local: boolean; toLocal: boolean; fewerSources: boolean }

/** Reasons with their own words; any other reason reads as "not answering now". */
export const SWITCH_REASONS = ['QUOTA_EXHAUSTED', 'BILLING_REQUIRED', 'INVALID_MODEL', 'RATE_LIMITED', 'AUTH_FAILED', 'EMPTY_ANSWER', 'CERTIFICATE_FILE', 'ANSWERED_LAST']

/** The switches stored on an assistant message or an essence (`model_switches`); malformed rows are dropped. */
export function switchesOf(raw: unknown): ModelSwitch[] {
  if (!Array.isArray(raw)) return []
  return raw.filter((s): s is ModelSwitch => !!s && typeof s.from === 'string' && typeof s.to === 'string')
    .map((s) => ({
      provider: String(s.provider ?? ''), from: s.from, to: s.to, toProvider: String((s as { to_provider?: unknown }).to_provider ?? ''), reason: String(s.reason ?? ''),
      local: s.local === true, toLocal: (s as { to_local?: unknown }).to_local === true,
      fewerSources: (s as { fewer_sources?: unknown }).fewer_sources === true,
    }))
}

export function switchReasonKey(reason: string): string {
  return SWITCH_REASONS.includes(reason) ? reason : 'other'
}
