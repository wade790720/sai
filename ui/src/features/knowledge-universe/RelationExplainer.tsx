import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TIER_LINE } from './adapter/semantics'
import type { RelationExplanation } from './adapter/types'
import { CertaintyMark } from './marks'
import { formatRelationType } from '../../i18n/formatters'

/**
 * "Why are these connected?" (K-003 TASK 07; presentation reworked K-003.1).
 *
 * The related concept carries the weight and the relation type reads as
 * words, so a connection looks like knowledge rather than a database row.
 * The explanation logic is untouched: it is still the relation's own `notes`,
 * with an explicit "no explanation recorded" state when the bundle has none.
 */
export function RelationExplainer({
  relations,
  conceptId,
}: {
  relations: RelationExplanation[]
  conceptId: string
}) {
  const { t } = useTranslation('knowledge')
  const [openId, setOpenId] = useState<string | null>(null)

  return (
    <ul className="ku-relations">
      {relations.map((rel) => {
        const open = openId === rel.relation.id
        // Read the link outward from this concept, whichever end it sits on.
        const outgoing = rel.relation.source_ref === conceptId
        const other = outgoing ? rel.targetLabel : rel.sourceLabel

        return (
          <li key={rel.relation.id} className={`ku-rel ${open ? 'is-open' : ''}`}>
            <button
              type="button"
              className="ku-rel__head"
              onClick={() => setOpenId(open ? null : rel.relation.id)}
              aria-expanded={open}
            >
              <span className={`ku-rel__line is-${TIER_LINE[rel.certainty]}`} aria-hidden />
              <span className="ku-rel__body">
                <span className="ku-rel__target">{other}</span>
                <span className="ku-rel__type">
                  {formatRelationType(rel.relationType, t)}
                  {!outgoing && <span className="ku-muted"> · {t('incoming')}</span>}
                </span>
              </span>
            </button>

            {open && (
              <div className="ku-rel__detail">
                <p className="ku-rel__why">
                  {rel.explanation ?? <em className="ku-muted">{t('noExplanationRecorded')}</em>}
                </p>

                <p className="ku-rel__facts">
                  <CertaintyMark tier={rel.certainty} confidence={rel.confidence} />
                  {typeof rel.strength === 'number' && (
                    <span className="ku-muted">
                      {t('strength')} {rel.strength.toFixed(2)}
                    </span>
                  )}
                  {rel.evidenceCount > 0 && (
                    <span className="ku-muted">
                      {rel.evidenceCount} {t('evidence').toLowerCase()}
                    </span>
                  )}
                </p>

                {rel.supportingClaims.length > 0 && (
                  <ul className="ku-rel__claims">
                    {rel.supportingClaims.map((c) => (
                      <li key={c.id}>{c.statement || c.id}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}
