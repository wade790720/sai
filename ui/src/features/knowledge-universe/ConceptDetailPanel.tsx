import { useState } from 'react'
import { buildConceptDetail, claimStatement } from './adapter/epistemics'
import type { KnowledgeExportPayload } from './adapter/types'

const STANCE_LABEL: Record<string, string> = {
  SUPPORTS: '+ Supporting',
  CHALLENGES: '− Challenging',
  QUALIFIES: '± Qualifying',
  NEUTRAL: '○ Neutral',
}

export function ConceptDetailPanel({
  payload,
  conceptId,
}: {
  payload: KnowledgeExportPayload
  conceptId: string
}) {
  const detail = buildConceptDetail(payload, conceptId)
  const [openClaim, setOpenClaim] = useState<string | null>(null)
  const [openStance, setOpenStance] = useState<string | null>(null)

  if (!detail) {
    return (
      <section className="ku-detail">
        <p className="ku-muted">Concept detail unavailable.</p>
      </section>
    )
  }

  return (
    <section className="ku-detail" aria-label="Concept epistemic detail">
      <header className="ku-detail__head">
        <div>
          <div className="ku-inspector__type">Concept · structured detail</div>
          <h2>{detail.name}</h2>
          {detail.description && <p>{detail.description}</p>}
          {detail.domains.length > 0 && (
            <p className="ku-muted">Domains · {detail.domains.join(' · ')}</p>
          )}
        </div>
        <div className="ku-stats ku-stats--inline">
          <div>
            <em>Claims</em>
            <strong>{detail.claimCount}</strong>
          </div>
          <div>
            <em>Sources</em>
            <strong>{detail.sourceCount}</strong>
          </div>
          <div>
            <em>Evidence</em>
            <strong>{detail.evidenceCount}</strong>
          </div>
        </div>
      </header>

      {detail.prototype && <p className="ku-chip">PROTOTYPE DATA</p>}

      <div className="ku-detail__claims">
        {detail.claims.length === 0 ? (
          <p className="ku-muted">No claims linked to this concept.</p>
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
                  <span className="ku-claim__kicker">CLAIM</span>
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
                        <h4>Context</h4>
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
                      <h4>Evidence</h4>
                      {item.evidenceGroups.length === 0 ? (
                        <p className="ku-muted">No evidence linked.</p>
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
                                {STANCE_LABEL[group.stance] || group.stance}
                                <strong>{group.items.length}</strong>
                              </button>
                              {open && (
                                <ul>
                                  {group.items.map(({ evidence, source }) => (
                                    <li key={evidence.id}>
                                      <p>{evidence.summary || evidence.id}</p>
                                      <p className="ku-muted">
                                        Source ·{' '}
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
