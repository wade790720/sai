import { useTranslation } from 'react-i18next'
import type { Citation } from '../../../lib/runtimeApi'
import { CitationMark } from '../../home/CitationMark'
import { bySource, citationSource, useCitationPlace, useCitationTitle } from '../../home/citationTitle'
import { relateOf, type RelatedItem } from './relate'

/** One row per related source that the answer does not cite: the cited ones are in the source list. Passages with
 *  different reasons get a line each under the source's name. A line opens its first passage and gets no number, because
 *  their stored catalog position can equal an answer mark for a different source. */
export function RelatedBlock({
  raw,
  citations = [],
}: {
  raw: unknown
  citations?: readonly Citation[]
}) {
  const { t } = useTranslation('saiChat')
  const titleOf = useCitationTitle()
  const placeOf = useCitationPlace()
  /** Passages of one source by their place, or by their first words when the source gives them none. */
  const placesOf = (passages: RelatedItem[]) =>
    [...new Set(passages.map((c) => placeOf(c).place || (c.snippet ? t('relate.quote', { text: opening(c.snippet) }) : '')))]
      .filter(Boolean).join('、')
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
        {rows.map(([key, passages]) => {
          const reasons = [...new Set(passages.map((c) => c.why ?? ''))]
          if (reasons.length === 1) return <li key={key}><Line passages={passages} face={titleOf(...passages)} /></li>
          return (
            <li key={key}>
              {placeOf(passages[0]).name || t('home:citation.unknownSource')}
              <ul>
                {reasons.map((why) => {
                  const said = passages.filter((c) => (c.why ?? '') === why)
                  return <li key={why}><Line passages={said} face={placesOf(said) || titleOf(...said)} /></li>
                })}
              </ul>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** Passages that share one reason. */
function Line({ passages, face }: { passages: RelatedItem[]; face: string }) {
  return (
    <>
      <CitationMark n="" citation={passages[0]} face={face} />
      {passages[0].why && <span className="sn-chat-related-why"> · {passages[0].why}</span>}
    </>
  )
}

const OPENING = 24
const opening = (text: string) => {
  const line = text.replace(/\s+/g, ' ').trim()
  return line.length > OPENING ? `${line.slice(0, OPENING)}…` : line
}
