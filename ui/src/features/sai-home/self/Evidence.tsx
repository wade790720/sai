import { useTranslation } from 'react-i18next'
import type { SelfDocItem } from '../../../lib/runtimeApi'
import { Link } from '../../../components/Link'
import { useHighlightActions } from '../highlight/HighlightStore'
import { evidenceOf } from './model'

/** PC-EVIDENCE-001: the person's own words behind an item, with a link to that turn. */
export function Evidence({ source }: { source: SelfDocItem['source'] }) {
  const { t } = useTranslation('saiSelf')
  const { openSource } = useHighlightActions()
  const ev = evidenceOf(source)
  if (!ev) return null
  if (ev.kind !== 'turn') return <p className="sn-g-meta sn-self-ev">{t(`item.evidence.${ev.kind}`)}</p>
  return (
    <div className="sn-self-ev">
      <blockquote>「{ev.text}」</blockquote>
      <p className="sn-g-meta">
        {t('item.evidence.said', { date: ev.date })} ·{' '}
        <Link onClick={() => openSource({ thread_id: ev.threadId, message_id: ev.messageId })}>
          {t('item.evidence.open')}
        </Link>
      </p>
    </div>
  )
}
