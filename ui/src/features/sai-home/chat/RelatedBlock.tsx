import { useTranslation } from 'react-i18next'
import type { Citation } from '../../../lib/runtimeApi'
import { CitationMark } from '../../home/CitationMark'
import { bySource, citationSource, useCitationTitle } from '../../home/citationTitle'
import { relateOf } from './relate'

/** One row per related source that the answer does not cite: the cited ones are in the source list. A row opens the
 *  first passage and gets no number, because their stored catalog position can equal an answer mark for a different source. */
export function RelatedBlock({
  raw,
  citations = [],
}: {
  raw: unknown
  citations?: readonly Citation[]
}) {
  const { t } = useTranslation('saiChat')
  const titleOf = useCitationTitle()
  const relate = relateOf(raw)
  const cited = new Set(citations.map(citationSource))
  const rows = [...bySource(relate?.related ?? [])].filter(([key]) => !cited.has(key))
  if (!rows.length) return null
  return (
    <section className="sn-chat-related" aria-label={t('relate.title')}>
      <p className="sn-chat-related-head">
        <i aria-hidden />
        {t('relate.titleCount', { count: rows.length })}
      </p>
      <ul className="sn-chat-used-list sn-chat-related-list">
        {rows.map(([key, passages]) => (
          <li key={key}>
            <CitationMark n="" citation={passages[0]} face={titleOf(...passages)} />
            {[...new Set(passages.map((c) => c.why).filter(Boolean))].map((why) => (
              <span key={why} className="sn-chat-related-why"> · {why}</span>
            ))}
          </li>
        ))}
      </ul>
    </section>
  )
}
