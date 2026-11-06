import { useTranslation } from 'react-i18next'
import { CitationMark } from '../../home/CitationMark'
import { relateOf } from './relate'

/**
 * The lower layer under an answer: the Librarian's picks, each with its
 * citation and why; never merged into the answer. A run with no result shows
 * nothing, so it cannot contradict the highlights line beside it.
 */
export function RelatedBlock({ raw }: { raw: unknown }) {
  const { t } = useTranslation('saiChat')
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
            <CitationMark n={String(c.display_id || c.id)} citation={c} /> {c.title}
            {c.why && <span className="sn-chat-related-why"> · {c.why}</span>}
          </li>
        ))}
      </ul>
    </section>
  )
}
