/**
 * Model picker for an AI engine (RUNTIME-SETTINGS-MODELS-002).
 *
 * A plain list cannot say which models work. Each row here carries what Sai actually
 * observed for that route (provider + model): a successful call, a quota the
 * provider refused, a model it no longer serves — or nothing yet. Sai cannot
 * see a console's free-quota table; it learns a model's state the first time a
 * call (or 「測試連線」) meets it, and remembers it across restarts.
 */

import { Badge } from '../../components/Badge'
import { Select } from '../../components/Select'
import type { RouteState } from '../../lib/runtimeApi'
import { TONE_BADGE, humanStatus, statusTone } from './statusLanguage'
import { useSettingsCopy } from './settingsCopy'
import './settings.css'

type Tone = 'ok' | 'warn' | 'bad' | 'muted' | 'checking'

/** name: shown instead of id, for a row whose id says nothing ("" = the CLI's own default). */
export type PickerModel = { id: string; tone: Tone; label: string; note?: string; name?: string }

const GROUPS: { tone: Tone[]; title: string }[] = [
  { tone: ['ok'], title: '可用' },
  { tone: ['checking'], title: '檢查中' },
  { tone: ['muted'], title: '尚未檢查' },
  { tone: ['warn', 'bad'], title: '無法使用' },
]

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

/** The shared dropdown with one row per model: a status dot, the id, the status word, grouped by status. */
export function ModelPicker({ value, models, onChange, label = '模型' }: {
  value: string
  models: PickerModel[]
  onChange: (id: string) => void
  label?: string
}) {
  const copy = useSettingsCopy()
  const options = GROUPS.flatMap((g) => models.filter((m) => g.tone.includes(m.tone)).map((m) => ({
    value: m.id,
    label: m.name ? copy(m.name) : m.id,
    group: copy(g.title),
    before: <span className={`sai-model-dot is-${m.tone}`} aria-hidden="true" />,
    after: <>{m.note && <span className="sai-model-note">{m.note}</span>}<Badge tone={TONE_BADGE[m.tone]}>{copy(m.label)}</Badge></>,
  })))
  return (
    <Select
      value={value}
      options={options}
      onChange={onChange}
      label={label}
      title={value || undefined}
      placeholder={value || copy('選擇模型')}
      search={{ label: copy('搜尋模型'), placeholder: `${copy('搜尋模型')} · ${models.length}` }}
      emptyText={copy('沒有符合的模型')}
      foot={copy('狀態來自 Sai 實際呼叫的紀錄。每次打開 Sai，都會在背景重新檢查啟用的供應商。')}
    />
  )
}
