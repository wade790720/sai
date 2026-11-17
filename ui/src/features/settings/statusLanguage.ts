/** Human-facing status language for AI Engines (RUNTIME-SETTINGS-002.1). */

import type { BadgeTone } from '../../components/Badge'
import type { ProviderCard, RouteHealthState, RouteState } from '../../lib/runtimeApi'

export const LOGIN_TEXT: Record<NonNullable<ProviderCard['login']>['state'], string> = {
  SIGNED_IN: '已用 ChatGPT 登入',
  SIGNED_OUT: '尚未登入',
  NOT_CHATGPT: 'Codex 用 API 金鑰登入，Sai 不會使用。請改用 ChatGPT 登入。',
  NOT_FOUND: '找不到 Codex。請先安裝 Codex 桌面版或 CLI。',
  CHECK_FAILED: '無法確認登入狀態',
}

const BY_CODE: Record<string, string> = {
  AVAILABLE: '可用',
  DEGRADED: '不穩',
  BLOCKED: '暫時不可用',
  UNKNOWN: '尚未檢查',
  UNVERIFIED: '未驗證',
  NOT_CONFIGURED: '未設定金鑰',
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

/** The one status rule for a provider, shared by the chain list and the editor, so
 *  both always say the same thing. Order: 停用 → not signed in or no key → last check.
 *  `health` / `route` default to the current model; the editor passes the model it shows. */
export function providerStatus(
  card: ProviderCard,
  health: RouteHealthState | string = card.health,
  route: RouteState | null = card.route,
): { text: string; tone: 'ok' | 'warn' | 'bad' | 'muted' } {
  if (!card.enabled) return { text: '停用', tone: 'muted' }
  const tone = statusTone(health, route, card.configured)
  if (card.login && card.login.state !== 'SIGNED_IN') return { text: LOGIN_TEXT[card.login.state], tone }
  if (!card.configured) return { text: BY_CODE.NOT_CONFIGURED, tone }
  // The local model is listed only after it has answered once, so a lost connection means Ollama stopped.
  const code = route?.last_error_code
  if (card.kind === 'local' && health !== 'AVAILABLE' && (code === 'NETWORK' || code === 'NETWORK_ERROR')) {
    return { text: 'Ollama 沒有執行', tone: 'bad' }
  }
  return { text: humanStatus(health, route, true), tone }
}

/** Sentence words. The compact pill keeps its own shorter labels. */
const SENTENCE_REASON: Record<string, string> = {
  RATE_LIMITED: '限速',
  QUOTA_EXHAUSTED: '額度用完',
  BILLING_REQUIRED: '需要儲值',
  AUTH_FAILED: '金鑰無效',
  NOT_CONFIGURED: '未設定金鑰',
}

const CHECK_BUCKET: Record<string, string> = {
  rate_limit: '限速',
  quota: '額度用完',
  auth: '金鑰無效',
  provider_error: '服務異常',
}

export type SentenceRoute = {
  health: string
  last_checked_at: string | null
  cooldown_until: string | null
  last_error_code: string | null
}

type Copy = (text: string) => string

export function reasonWord(code: string | null | undefined): string {
  if (!code) return '服務異常'
  return SENTENCE_REASON[code] ?? '服務異常'
}

export function clockHm(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return `${hh}:${mm}`
}

function english(copy: Copy, key: string): boolean {
  return copy(key) !== key
}

/** 「上次 14:02 檢查：限速，15:00 後再試」. Empty check time stays 「尚未檢查」. */
export function routeSentence(route: SentenceRoute | null | undefined, copy: Copy = (s) => s): string {
  if (!route?.last_checked_at) return copy('尚未檢查')
  const when = clockHm(route.last_checked_at)
  const en = english(copy, '上次')
  if (route.health === 'AVAILABLE') {
    const ok = copy('可用')
    return en ? `${copy('上次')} ${when}: ${ok}` : `上次 ${when} 檢查：${ok}`
  }
  const why = copy(reasonWord(route.last_error_code))
  const until = route.cooldown_until ? clockHm(route.cooldown_until) : null
  if (en) {
    return until ? `${copy('上次')} ${when}: ${why}, ${copy('後再試')} ${until}` : `${copy('上次')} ${when}: ${why}`
  }
  return until ? `上次 ${when} 檢查：${why}，${until} 後再試` : `上次 ${when} 檢查：${why}`
}

export type CheckReport = {
  ok: boolean
  model?: string
  latency_ms?: number | null
  reason?: string | null
  error_code?: string | null
  cooldown_until?: string | null
  usage?: { total_tokens?: number | null } | null
}

/** What the existing 測試連線 button reports. Tokens only when the provider sent them. */
export function checkReport(check: CheckReport, copy: Copy = (s) => s): string {
  if (check.ok) {
    const tokens = check.usage?.total_tokens
    const cost = tokens != null ? ` · ${copy('這次檢查用了')} ${tokens} ${copy('個 token')}` : ''
    return `${copy('測試通過')} · ${check.model ?? ''} · ${Math.round(check.latency_ms ?? 0)} ms${cost}`
  }
  const why = copy((check.reason && CHECK_BUCKET[check.reason]) || reasonWord(check.error_code))
  if (!check.cooldown_until) return why
  const until = clockHm(check.cooldown_until)
  return english(copy, '後再試') ? `${why}, ${copy('後再試')} ${until}` : `${why}，${until} 後再試`
}

/** The shared Badge tone for a status tone. */
export const TONE_BADGE: Record<'ok' | 'warn' | 'bad' | 'muted' | 'checking', BadgeTone> = { ok: 'success', warn: 'warning', bad: 'error', muted: 'neutral', checking: 'neutral' }
