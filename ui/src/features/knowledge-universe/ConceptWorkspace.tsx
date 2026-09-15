import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { buildConceptDetail } from './adapter/epistemics'
import { CASE_DISPLAY_LIMIT } from './adapter/semantics'
import type { KnowledgeExportPayload } from './adapter/types'
import { ClaimStatement } from './ClaimStatement'
import { RelationExplainer } from './RelationExplainer'
import { CertaintyMark } from './marks'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'

/**
 * Concept as a 2D cognitive workspace (K-003 TASK 04; visual pass K-003.1).
 *
 * Hierarchy comes from typography and spacing rather than containers, and a
 * section that has nothing to say is not rendered at all — silence is a valid
 * state, and an empty "Cases 0" only communicates database completeness.
 */
export function ConceptWorkspace({
  payload,
  conceptId,
}: {
  payload: KnowledgeExportPayload
  conceptId: string
}) {
  const { t } = useTranslation('knowledge')
  const detail = useMemo(() => buildConceptDetail(payload, conceptId), [payload, conceptId])
  const [showAllCases, setShowAllCases] = useState(false)

  if (!detail) {
    return (
      <section className="ku-workspace">
        <p className="ku-muted">{t('conceptUnavailable')}</p>
      </section>
    )
  }

  const title = displayKnowledgeName(conceptId, detail.name, t)
  const domainLabels = detail.domains.map((d) =>
    d.startsWith('domain.') ? displayKnowledgeName(d, d, t) : d,
  )
  // A concept's standing is the strongest claim Sai currently holds about it.
  const headline = detail.claims[0]
  // A synthesis is rendered only if the bundle actually carries one. Nothing
  // is generated here — an absent synthesis simply shows the description.
  const synthesis =
    typeof detail.synthesis === 'string' && detail.synthesis.trim() ? detail.synthesis : null

  return (
    <article className="ku-workspace" aria-label={t('conceptDetailAria')}>
      <header className="ku-hero">
        <p className="ku-hero__context">
          <span>{domainLabels.join(' · ')}</span>
          {headline && (
            <CertaintyMark tier={headline.certainty} confidence={headline.belief?.confidence} />
          )}
        </p>
        <h2 className="ku-hero__name">{title}</h2>
        {detail.description && <p className="ku-hero__lede">{detail.description}</p>}
        {synthesis && <p className="ku-hero__synthesis">{synthesis}</p>}
        {detail.prototype && <p className="ku-hero__note">{t('prototypeData')}</p>}
      </header>

      {detail.claims.length > 0 && (
        <section className="ku-section">
          <h3>{t('whatSaiBelieves')}</h3>
          <div className="ku-claims">
            {detail.claims.map((item, i) => (
              <ClaimStatement
                key={item.claim.id}
                item={item}
                index={i}
                showOrdinal={detail.claims.length > 1}
                defaultOpen={detail.claims.length === 1 || i === 0}
              />
            ))}
          </div>
        </section>
      )}

      {detail.relations.length > 0 && (
        <section className="ku-section">
          <h3>{t('relationsLabel')}</h3>
          <RelationExplainer relations={detail.relations} conceptId={conceptId} />
        </section>
      )}

      {detail.cases.length > 0 && (
        <section className="ku-section">
          <h3>{t('cases')}</h3>
          <ul className="ku-cases">
            {(showAllCases ? detail.cases : detail.cases.slice(0, CASE_DISPLAY_LIMIT)).map((c) => (
              <li key={c.id}>
                <p className="ku-cases__title">{c.title || c.id}</p>
                {c.summary && <p className="ku-cases__summary">{c.summary}</p>}
                {c.why_representative && <p className="ku-cases__why">{c.why_representative}</p>}
              </li>
            ))}
          </ul>
          {detail.caseTotal > detail.cases.length && (
            <p className="ku-muted">
              {t('casesTruncated', { shown: detail.cases.length, total: detail.caseTotal })}
            </p>
          )}
          {detail.cases.length > CASE_DISPLAY_LIMIT && (
            <button type="button" className="ku-linkbtn" onClick={() => setShowAllCases((v) => !v)}>
              {showAllCases ? t('showFewer') : t('showAll')}
            </button>
          )}
        </section>
      )}
    </article>
  )
}
