import type { TFunction } from 'i18next'
import type { Together } from '../../lib/runtimeApi'

export type Span = { days: number } | { months: number } | { years: number; months: number }

const DAY = 86_400_000
const utc = (iso: string) => { const [y, m, d] = iso.split('-').map(Number); return Date.UTC(y, m - 1, d) }

/** Calendar days and months between two local dates (YYYY-MM-DD). A start after today counts as today. */
export function togetherSpan(since: string, today: string): Span {
  const [sy, sm, sd] = since.split('-').map(Number)
  const [ty, tm, td] = today.split('-').map(Number)
  const months = Math.max(0, (ty - sy) * 12 + (tm - sm) - (td < sd ? 1 : 0))
  if (months < 1) return { days: Math.max(0, Math.round((utc(today) - utc(since)) / DAY)) }
  return months < 12 ? { months } : { years: Math.floor(months / 12), months: months % 12 }
}

/** The sidebar line and its tooltip, or null when there is nothing real to say. */
export function togetherLabel(together: Together | null, t: TFunction): { label: string; title: string } | null {
  if (!together?.since) return null
  const span = togetherSpan(together.since, together.today)
  const unit = (key: 'days' | 'months' | 'years', count: number) => t(`timeline.together.${key}`, { count })
  let label: string
  if ('days' in span) {
    label = span.days === 0 ? t('timeline.together.today') : t('timeline.together.walked', { span: unit('days', span.days) })
  } else if ('years' in span) {
    const years = unit('years', span.years)
    label = t('timeline.together.walked', { span: span.months ? t('timeline.together.join', { a: years, b: unit('months', span.months) }) : years })
  } else {
    label = t('timeline.together.walked', { span: unit('months', span.months) })
  }
  return { label, title: t('timeline.together.conversations', { count: together.conversations }) }
}
