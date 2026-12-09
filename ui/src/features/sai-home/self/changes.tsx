import { useTranslation } from 'react-i18next'
import { Badge } from '../../../components/Badge'
import type { SelfDocument } from '../../../lib/runtimeApi'

export type Act = (run: () => Promise<unknown>, done?: string, fail?: string) => Promise<boolean>

/** The change list of the last 30 days: added, corrected (with the old text), put away, crossed out. */
export function ChangeList({ changes }: { changes: SelfDocument['changes'] }) {
  const { t } = useTranslation('saiSelf')
  const { t: ts } = useTranslation('saiShell')
  return (
    <section className="sn-g-card" aria-label={t('changes.title')}>
      <h3>{t('changes.title')}</h3>
      {changes.length === 0 ? <p className="sn-g-empty">{t('changes.empty')}</p> : changes.map((c) => (
        <div key={`${c.item_id}:${c.kind}`} className="sn-g-row sn-self-change">
          <b>{c.at.slice(0, 10)}</b>
          <Badge tone={c.kind === 'corrected' ? 'warning' : 'neutral'}>{t(`changes.${c.kind}`)}</Badge>
          <p>
            <span className="sn-g-meta">{ts(`category.${c.category}`)} · </span>{c.content || c.title}
            {c.previous && <small className="sn-g-dim"> {t('changes.was', { text: c.previous.content || c.previous.title })}</small>}
          </p>
        </div>
      ))}
    </section>
  )
}
