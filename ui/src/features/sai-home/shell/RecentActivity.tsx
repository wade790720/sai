import { useTranslation } from 'react-i18next'
import type { HomeEvent, PartId } from './useHomeLive'

function ago(iso: string, lang: string): string {
  const s = (Date.parse(iso) - Date.now()) / 1000
  if (!Number.isFinite(s)) return ''
  const fmt = new Intl.RelativeTimeFormat(lang, { numeric: 'auto', style: 'short' })
  const abs = Math.abs(s)
  if (abs < 60) return fmt.format(0, 'minute')
  if (abs < 3600) return fmt.format(Math.round(s / 60), 'minute')
  if (abs < 86400) return fmt.format(Math.round(s / 3600), 'hour')
  return fmt.format(Math.round(s / 86400), 'day')
}

/** Follows the View panel: clicking Sai Core hides both. */
export function RecentActivity({ open, events, palette }: { open: boolean; events: HomeEvent[]; palette: Record<PartId, string> }) {
  const { t, i18n } = useTranslation('saiShell')
  return (
    <aside className={`sn-activity ${open ? '' : 'off'}`} aria-label={t('activity.title')} aria-hidden={!open} inert={!open}>
      <div className="a-head">{t('activity.title')}</div>
      {events.length === 0 ? (
        <p className="a-empty">{t('activity.empty')}</p>
      ) : (
        <>
          <ul>
            {events.slice(0, 6).map((e) => (
              <li key={e.id} style={{ ['--c' as string]: palette[e.part] }}><i /><span>{t(e.key, { count: e.count ?? 1 })}</span><b>{ago(e.at, i18n.language)}</b></li>
            ))}
          </ul>
          <p>{t('activity.note')}</p>
        </>
      )}
    </aside>
  )
}
