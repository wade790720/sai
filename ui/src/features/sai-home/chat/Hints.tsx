import { useTranslation } from 'react-i18next'
import { Link } from '../../../components/Link'
import type { Hint } from '../../../lib/runtimeApi'
import { sourceRoute } from '../../v84/library/model'
import { UsefulChoice } from './UsefulChoice'

export function Hints({ hints, rate }: { hints: Hint[]; rate: (id: string, useful: boolean) => Promise<void> }) {
  const { t } = useTranslation('saiChat')
  if (!hints.length) return null
  return (
    <section className="sn-chat-related" aria-label={t('hints.title')} data-testid="hints">
      <p className="sn-chat-related-head"><i aria-hidden />{t('hints.title')}</p>
      <ul className="sn-chat-used-list sn-chat-related-list sn-chat-hints">
        {hints.map((h) => {
          const where = h.heading ? t('hints.section', { heading: h.heading }) : t('hints.passage')
          return (
            <li key={h.id}>
              <Link data-go={sourceRoute(h.source_id, h.segment_id)}>{h.title}</Link>
              <span>{h.shared ? t('hints.shared', { shared: h.shared, where }) : t('hints.near', { where })}</span>
              <q>{h.quote}</q>
              <UsefulChoice label={t('hints.rate', { title: h.title })} useful={h.useful} save={(useful) => rate(h.id, useful)} />
            </li>
          )
        })}
      </ul>
    </section>
  )
}
