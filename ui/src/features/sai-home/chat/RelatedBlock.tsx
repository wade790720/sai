import { useTranslation } from 'react-i18next'
import { CitationMark } from '../../home/CitationMark'
import { useCitationTitle } from '../../home/citationTitle'
import { relateOf } from './relate'

export function RelatedBlock({ raw }: { raw: unknown }) {
  const { t } = useTranslation('saiChat')
  const titleOf = useCitationTitle()
  const relate = relateOf(raw)
  if (!relate || !relate.related.length) return null
  return (
    <section className="sn-chat-related" aria-label={t('relate.title')}>
      <p className="sn-chat-related-head">
        <i aria-hidden />
        {t('relate.titleCount', { count: relate.related.length })}
      </p>
      <ul className="sn-chat-used-list sn-chat-related-list">
        {relate.related.map((c) => (
          <li key={c.cite_id}>
            <CitationMark n={String(c.display_id || c.id)} citation={c} /> {titleOf(c)}
            {c.why && <span className="sn-chat-related-why"> · {c.why}</span>}
          </li>
        ))}
      </ul>
    </section>
  )
}
