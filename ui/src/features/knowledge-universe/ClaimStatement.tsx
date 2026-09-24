import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { sourceProvenance } from './adapter/semantics'
import type { ClaimDetailView, EvidenceGroup } from './adapter/types'
import { CertaintyMark, ProvenanceMark, SupportBalance } from './marks'
import { formatStance } from '../../i18n/formatters'

/**
 * One claim as a structured statement (K-003 TASK 05, restyled K-003.1).
 *
 * Deliberately not a card: an ordinal, the statement carrying the type weight,
 * then status, then evidence — grouping comes from a hairline rail and
 * spacing rather than a bordered panel. The reading order is the argument.
 */
export function ClaimStatement({
  item,
  index,
  showOrdinal,
  defaultOpen = false,
}: {
  item: ClaimDetailView
  index: number
  showOrdinal: boolean
  defaultOpen?: boolean
}) {
  const { t } = useTranslation('knowledge')
  const [open, setOpen] = useState(defaultOpen)
  const counts = countStances(item.evidenceGroups)
  const belief = item.belief

  return (
    <article className={`ku-claim ${open ? 'is-open' : ''}`}>
      {showOrdinal && (
        <p className="ku-claim__ordinal" aria-hidden>
          {String(index + 1).padStart(2, '0')}
        </p>
      )}

      <button
        type="button"
        className="ku-claim__statement"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        {item.claim.statement || item.claim.id}
      </button>

      <p className="ku-claim__status">
        <CertaintyMark tier={item.certainty} confidence={belief?.confidence} />
        <SupportBalance {...counts} />
      </p>

      {open && (
        <div className="ku-claim__body">
          {belief?.reason_summary && <p className="ku-claim__reason">{belief.reason_summary}</p>}

          {/* Readable relation, not a machine triple. */}
          {item.triple && (
            <p className="ku-claim__relation">
              <span>{item.triple.subject}</span>
              <em>{item.triple.predicate}</em>
              {item.triple.object && <span>{item.triple.object}</span>}
            </p>
          )}

          {item.contexts.length > 0 && (
            <section className="ku-sub">
              <h4>{t('holdsWhen')}</h4>
              <ul className="ku-conditions">
                {item.contexts.map((ctx) => (
                  <li key={ctx.id}>
                    {ctx.label || ctx.id}
                    {ctx.conditions && ctx.conditions.length > 0 && (
                      <span className="ku-muted">
                        {' — '}
                        {ctx.conditions.map(readableToken).join('; ')}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {belief?.uncertainty_flags && belief.uncertainty_flags.length > 0 && (
            <section className="ku-sub">
              <h4>{t('uncertainty')}</h4>
              <p className="ku-muted">{belief.uncertainty_flags.join(' · ')}</p>
            </section>
          )}

          {item.evidenceGroups.map((group) => (
            <section key={group.stance} className={`ku-sub ku-ev-group is-${group.stance.toLowerCase()}`}>
              <h4>{formatStance(group.stance, t)}</h4>
              <ul className="ku-ev-list">
                {group.items.map(({ evidence, source }) => (
                  <EvidenceItem key={evidence.id} evidence={evidence} source={source} />
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </article>
  )
}

/**
 * Evidence as a citation, not a table row (K-003.1 TASK 08/09).
 *
 * The whole item is the disclosure control, so there is no competing
 * "Inspect" link — but it stays a real <button> with aria-expanded, so
 * keyboard and screen-reader access is unchanged.
 */
function EvidenceItem({
  evidence,
  source,
}: {
  evidence: import('./adapter/types').BundleEvidence
  source: import('./adapter/types').BundleSource | null
}) {
  const { t } = useTranslation('knowledge')
  const [open, setOpen] = useState(false)

  return (
    <li className={`ku-ev ${open ? 'is-open' : ''}`}>
      <button
        type="button"
        className="ku-ev__main"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <span className="ku-ev__claim">{evidence.summary || evidence.id}</span>
        <span className="ku-ev__cite">
          {source?.title || evidence.source_ref}
          <ProvenanceMark provenance={sourceProvenance(source)} />
        </span>
      </button>

      {open && (
        <dl className="ku-ev__detail">
          {source?.authors && source.authors.length > 0 && (
            <Row label={t('authors')} value={source.authors.join(', ')} />
          )}
          {source?.published_at && <Row label={t('published')} value={source.published_at} />}
          {source?.citation && <Row label={t('citation')} value={source.citation} />}
          {evidence.evidence_type && (
            <Row label={t('evidenceType')} value={evidence.evidence_type.replace(/_/g, ' ')} />
          )}
          {evidence.observed_at && <Row label={t('observedAt')} value={evidence.observed_at} />}
          {evidence.independence_group && (
            <Row label={t('independenceGroup')} value={evidence.independence_group} />
          )}
          {/* SEC-SOURCE-PATH-001: only a web link is a link — never a local path. */}
          {source?.uri && /^https?:\/\//i.test(source.uri) && (
            <div className="ku-ev__row">
              <dt>{t('link')}</dt>
              <dd>
                <a href={source.uri} target="_blank" rel="noopener noreferrer">
                  {source.uri}
                </a>
              </dd>
            </div>
          )}
          {/* Machine identity belongs here and nowhere shallower. */}
          <Row label={t('identifier')} value={evidence.id} mono />
        </dl>
      )}
    </li>
  )
}

function Row({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="ku-ev__row">
      <dt>{label}</dt>
      <dd className={mono ? 'is-mono' : undefined}>{value}</dd>
    </div>
  )
}

/** Context conditions are snake_case tokens in the bundle; only display changes. */
function readableToken(token: string): string {
  return token.replace(/_/g, ' ')
}

function countStances(groups: EvidenceGroup[]) {
  const get = (s: string) => groups.find((g) => g.stance === s)?.items.length || 0
  return { supports: get('SUPPORTS'), challenges: get('CHALLENGES'), qualifies: get('QUALIFIES') }
}
