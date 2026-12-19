import { useTranslation } from 'react-i18next'
import type { Citation } from '../../../lib/runtimeApi'
import { CitationMark } from '../../home/CitationMark'
import { useCitationTitle } from '../../home/citationTitle'
import { relateOf, type RelatedItem } from './relate'

function displayNumber(item: RelatedItem, citations: readonly Citation[]): string | null {
  const hit = citations.find((c) => c.cite_id && c.cite_id === item.cite_id)
  if (hit) return String(hit.display_id || hit.id || '')
  // Uncited related rows still carry the catalog position. After appearance
  // numbering that position can equal an answer mark for a different source.
  return null
}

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
  if (!relate || !relate.related.length) return null
  return (
    <section className="sn-chat-related" aria-label={t('relate.title')}>
      <p className="sn-chat-related-head">
        <i aria-hidden />
        {t('relate.titleCount', { count: relate.related.length })}
      </p>
      <ul className="sn-chat-used-list sn-chat-related-list">
        {relate.related.map((c) => {
          const n = displayNumber(c, citations)
          return (
            <li key={c.cite_id}>
              {n ? (
                <>
                  <CitationMark n={n} citation={c} /> {titleOf(c)}
                </>
              ) : (
                <CitationMark n="" citation={c} face={titleOf(c)} />
              )}
              {c.why && <span className="sn-chat-related-why"> · {c.why}</span>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
