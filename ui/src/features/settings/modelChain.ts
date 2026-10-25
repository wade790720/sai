import type { ChainModel, ProviderCard, RouteState } from '../../lib/runtimeApi'
import { humanStatus, statusTone } from './statusLanguage'

/** MODEL-CHAIN-001: the capability groups of a chain, in the words of the Settings page. */
export const CAPABILITY_LABEL: Record<string, string> = {
  GENERAL: '對話',
  REASONING: '推理',
  CODING: '程式',
  KNOWLEDGE_EXTRACTION: '知識擷取',
  VISUAL_DESIGN: '視覺設計',
  FAST: '快速',
}

/** The status of one chain model. The SAI_TRACKED baseline speaks first: routing skips on it. */
export function chainModelStatus(m: ChainModel): { text: string; tone: 'ok' | 'warn' | 'bad' | 'muted' } {
  if (m.quota_state === 'EXPIRED') return { text: '已到期', tone: 'warn' }
  if (m.quota_state === 'NEARLY_USED') return { text: '額度將盡', tone: 'warn' }
  const route = m.last_error_code ? ({ last_error_code: m.last_error_code } as RouteState) : null
  return { text: humanStatus(m.health, route, true), tone: statusTone(m.health, route, true) }
}

/** MODEL-CHAIN-001 §7: SAI_TRACKED baselines that end within `days` of `today` (YYYY-MM-DD), soonest first. */
export function expiringSoon(cards: ProviderCard[], today: string, days = 7) {
  const last = new Date(Date.parse(today) + days * 86_400_000).toISOString().slice(0, 10)
  return cards
    .flatMap((c) => Object.entries(c.usage_tracked_models ?? {}).map(([model, q]) => ({ provider: c.label, model, expiration: q.expiration })))
    .filter((r): r is { provider: string; model: string; expiration: string } => !!r.expiration && r.expiration >= today && r.expiration <= last)
    .sort((a, b) => a.expiration.localeCompare(b.expiration))
}

/** Today in local time, as YYYY-MM-DD (the runtime compares dates the same way). */
export function localToday(now = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}
