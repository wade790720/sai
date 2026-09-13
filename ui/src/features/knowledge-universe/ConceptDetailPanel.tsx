import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { buildConceptDetail, claimStatement } from './adapter/epistemics'
import type { KnowledgeExportPayload } from './adapter/types'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'
import { formatStance } from '../../i18n/formatters'

export function ConceptDetailPanel({
  payload,
  conceptId,
}: {
  payload: KnowledgeExportPayload
  conceptId: string
}) {
  const { t } = useTranslation('knowledge')
  const detail = buildConceptDetail(payload, conceptId)
  const [openClaim, setOpenClaim] = useState<string | null>(null)
  const [openStance, setOpenStance] = useState<string | null>(null)

  if (!detail) {
    return (
      <section className="ku-detail">
        <p className="ku-muted">{t('conceptUnavailable')}</p>
      </section>
    )
  }

  const title = displayKnowledgeName(conceptId, detail.name, t)
  const domainLabels = detail.domains.map((d) =>
    d.startsWith('domain.') ? displayKnowledgeName(d, d, t) : d,
  )

  return (
    <section className="ku-detail" aria-label={t('conceptDetailAria')}>
      <header className="ku-detail__head">
        <div>
          <div className="ku-inspector__type">{t('structuredDetail')}</div>
          <h2>{title}</h2>
          {detail.description && <p>{detail.description}</p>}
          {domainLabels.length > 0 && (
            <p className="ku-muted">
              {t('domains')} · {domainLabels.join(' · ')}
            </p>
          )}
        </div>
        <div className="ku-stats ku-stats--inline">
          <div>
            <em>{t('claims')}</em>
            <strong>{detail.claimCount}</strong>
          </div>
          <div>
            <em>{t('sources')}</em>
            <strong>{detail.sourceCount}</strong>
          </div>
          <div>
            <em>{t('evidence')}</em>
            <strong>{detail.evidenceCount}</strong>
          </div>
        </div>
      </header>

      {detail.prototype && <p className="ku-chip">{t('prototypeData')}</p>}

      <div className="ku-detail__claims">
        {detail.claims.length === 0 ? (
          <p className="ku-muted">{t('noClaims')}</p>
        ) : (
          detail.claims.map((item) => {
            const cid = item.claim.id
            const expanded = openClaim === cid
            return (
              <article key={cid} className={`ku-claim ${expanded ? 'is-open' : ''}`}>
                <button
                  type="button"
                  className="ku-claim__toggle"
                  onClick={() => {
                    setOpenClaim(expanded ? null : cid)
                    setOpenStance(null)
                  }}
                >
                  <span className="ku-claim__kicker">{t('claim')}</span>
                  <strong>{claimStatement(item.claim)}</strong>
                  {(item.belief?.judgment || item.claim.status) && (
                    <em>{item.belief?.judgment || item.claim.status}</em>
                  )}
                </button>

                {expanded && (
                  <div className="ku-claim__body">
                    {(item.claim.subject_ref || item.claim.predicate) && (
                      <p className="ku-muted">
                        {[item.claim.subject_ref, item.claim.predicate, item.claim.object_ref || item.claim.object_value]
                          .filter(Boolean)
                          .join(' → ')}
                      </p>
                    )}

                    {item.contexts.length > 0 && (
                      <div className="ku-claim__block">
                        <h4>{t('context')}</h4>
                        <ul>
                          {item.contexts.map((ctx) => (
                            <li key={ctx.id}>
                              <strong>{ctx.label || ctx.id}</strong>
                              {ctx.conditions && ctx.conditions.length > 0 && (
                                <span> — {ctx.conditions.join('; ')}</span>
                              )}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    <div className="ku-claim__block">
                      <h4>{t('evidence')}</h4>
                      {item.evidenceGroups.length === 0 ? (
                        <p className="ku-muted">{t('noEvidence')}</p>
                      ) : (
                        item.evidenceGroups.map((group) => {
                          const key = `${cid}:${group.stance}`
                          const open = openStance === key
                          return (
                            <div key={group.stance} className="ku-stance">
                              <button
                                type="button"
                                onClick={() => setOpenStance(open ? null : key)}
                              >
                                {formatStance(group.stance, t)}
                                <strong>{group.items.length}</strong>
                              </button>
                              {open && (
                                <ul>
                                  {group.items.map(({ evidence, source }) => (
                                    <li key={evidence.id}>
                                      <p>{evidence.summary || evidence.id}</p>
                                      <p className="ku-muted">
                                        {t('source')} ·{' '}
                                        {source
                                          ? `${source.title || source.id}${source.source_kind ? ` (${source.source_kind})` : ''}`
                                          : evidence.source_ref}
                                      </p>
                                    </li>
                                  ))}
                                </ul>
                              )}
                            </div>
                          )
                        })
                      )}
                    </div>
                  </div>
                )}
              </article>
            )
          })
        )}
      </div>
    </section>
  )
}
