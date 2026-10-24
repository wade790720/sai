/** Human-facing status language for AI Engines (RUNTIME-SETTINGS-002.1). */

import type { RouteHealthState, RouteState } from '../../lib/runtimeApi'

const BY_CODE: Record<string, string> = {
  AVAILABLE: '可用',
  DEGRADED: '不穩',
  BLOCKED: '暫時不可用',
  UNKNOWN: '尚未檢查',
  UNVERIFIED: '未驗證',
  NOT_CONFIGURED: '尚未連接',
  QUOTA_EXHAUSTED: '免費額度已用完',
  BILLING_REQUIRED: '需要儲值',
  AUTH_FAILED: '金鑰無效',
  RATE_LIMITED: '暫時繁忙',
  NETWORK: '連線異常',
  NETWORK_ERROR: '連線異常',
  TIMEOUT: '連線逾時',
  INVALID_MODEL: '模型不可用',
  MODEL_UNAVAILABLE: '模型不可用',
  PROVIDER_ERROR: '服務異常',
  PROVIDER_UNAVAILABLE: '服務異常',
  INVALID_REQUEST: '請求無效',
  MALFORMED: '回應異常',
}

/** Compact card / summary label. Prefer error code over bare health when blocked. */
export function humanStatus(
  health: RouteHealthState | string,
  route?: RouteState | null,
  configured?: boolean,
): string {
  if (configured === false) return BY_CODE.NOT_CONFIGURED
  // Saved without a test: an older error belongs to before the change.
  if (health === 'UNVERIFIED') return BY_CODE.UNVERIFIED
  const code = route?.last_error_code || route?.last_error_category
  if (health !== 'AVAILABLE' && code && BY_CODE[code]) return BY_CODE[code]
  if (health === 'BLOCKED' && code && BY_CODE[code]) return BY_CODE[code]
  return BY_CODE[health] ?? '尚未檢查'
}

export function statusTone(
  health: RouteHealthState | string,
  route?: RouteState | null,
  configured?: boolean,
): 'ok' | 'warn' | 'bad' | 'muted' {
  if (configured === false) return 'muted'
  if (health === 'AVAILABLE') return 'ok'
  const code = route?.last_error_code || ''
  if (code === 'QUOTA_EXHAUSTED' || code === 'BILLING_REQUIRED' || code === 'RATE_LIMITED') {
    return 'warn'
  }
  if (health === 'BLOCKED' || health === 'DEGRADED' || code === 'AUTH_FAILED') return 'bad'
  return 'muted'
}

export function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1000) return `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}K`
  return String(n)
}
