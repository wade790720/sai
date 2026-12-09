import type { RouteState } from '../../lib/runtimeApi'
import { humanStatus, statusTone } from './statusLanguage'
import type { PickerModel } from './ModelPicker'

/** One row's status, from observed route health and the live list. */
export function describeModel(
  id: string,
  routes: RouteState[],
  retired: boolean,
  /** Waiting in the background check that is running now. */
  checking = false,
): PickerModel {
  if (retired) return { id, tone: 'bad', label: '已不提供' }
  if (checking) return { id, tone: 'checking', label: '檢查中' }
  const route = routes.find((r) => r.model === id)
  if (!route || route.health === 'UNKNOWN') return { id, tone: 'muted', label: '尚未檢查' }
  const tone = statusTone(route.health, route)
  const note = tone === 'ok' && route.last_latency_ms ? `${Math.round(route.last_latency_ms)} ms` : undefined
  return { id, tone: tone === 'muted' ? 'warn' : tone, label: humanStatus(route.health, route), note }
}
