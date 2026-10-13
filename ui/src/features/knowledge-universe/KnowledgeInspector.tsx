import { useEffect, useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowRight, ArrowUpRight, ChevronDown, ChevronUp } from 'lucide-react'
import type { DomainCandidateView } from '../../lib/runtimeApi'
import type { KnowledgeVisualNode } from './adapter/types'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'
import { formatKnowledgeType } from '../../i18n/formatters'

/** Selected-object disclosure. The scene and governed review panel keep their
 * existing data and selection boundaries; this is their visible read-only entry. */
export function KnowledgeInspector({
  node,
  placementMethod,
  onEnter,
  canEnter,
  expanded,
  onExpandedChange,
  onReviewCandidate,
  runtimeDomain,
  compact = false,
}: {
  node: KnowledgeVisualNode | null
  placementMethod: string
  onEnter: () => void
  canEnter: boolean
  expanded: boolean
  onExpandedChange: (expanded: boolean) => void
  onReviewCandidate?: (candidateId: string) => void
  runtimeDomain?: DomainCandidateView
  compact?: boolean
}) {
  const { t } = useTranslation('knowledge')
  const titleId = useId()
  const detailId = useId()
  const toggleRef = useRef<HTMLButtonElement>(null)
  const detailRef = useRef<HTMLDivElement>(null)
  const requestedFocusId = useRef<string | null>(null)

  // Only an explicit Open action enters the details. A pointer selection in
  // the canvas/list must not steal focus from the person's current control.
  useEffect(() => {
    if (expanded && requestedFocusId.current === node?.id) {
      detailRef.current?.focus({ preventScroll: true })
      detailRef.current?.scrollIntoView({ block: 'nearest', behavior: 'auto' })
    }
    requestedFocusId.current = null
  }, [expanded, node?.id])

  const setExpanded = (next: boolean) => {
    requestedFocusId.current = next ? node?.id ?? null : null
    onExpandedChange(next)
    if (!next) toggleRef.current?.focus({ preventScroll: true })
  }

  if (!node) {
    return (
      <section className="ku-inspector ku-inspector--empty" data-testid="knowledge-inspector" aria-label={t('inspector.landmark')}>
        <p className="ku-inspector__empty-title">{t('inspector.emptyTitle')}</p>
        <p className="ku-muted">{t('selectPrompt')}</p>
        <p className="ku-inspector__method">{placementMethod}</p>
      </section>
    )
  }

  const kindLabel = formatKnowledgeType(node.kind, t)
  const title = displayKnowledgeName(node.id, node.label, t)
  const candidateId = node.runtime?.candidateId
  const domainLabels = node.domains.map((domain) =>
    domain.startsWith('domain.') ? displayKnowledgeName(domain, domain, t) : domain,
  )

  return (
    <section
      className={`ku-inspector ku-inspector--selected ${expanded ? 'is-expanded' : ''} ${compact ? 'ku-inspector--compact' : ''}`}
      data-testid="knowledge-inspector"
      data-selected-id={node.id}
      aria-label={t('inspector.landmark')}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && expanded && !event.defaultPrevented) {
          event.preventDefault()
          event.stopPropagation()
          setExpanded(false)
        }
      }}
    >
      <div className="ku-inspector__head">
        <div className="ku-inspector__identity">
          <h2 id={titleId}>{title}</h2>
        </div>
        <button
          ref={toggleRef}
          type="button"
          className="ku-inspector__toggle"
          data-testid="inspector-toggle"
          aria-expanded={expanded}
          aria-controls={detailId}
          aria-label={t(expanded ? 'inspector.closeAria' : 'inspector.openAria', { name: title })}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? t('inspector.close') : t('inspect')}
          {expanded ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
        </button>
      </div>

        <div
          ref={detailRef}
          id={detailId}
          className="ku-inspector__detail"
          data-testid="inspector-detail"
          hidden={!expanded}
          role="region"
          aria-labelledby={titleId}
          tabIndex={-1}
        >
          <div className="ku-meta"><span>{t('inspector.kind')}</span><strong>{kindLabel}</strong></div>
          {!compact && !runtimeDomain && node.description && <p className="ku-inspector__description">{node.description}</p>}
          {domainLabels.length > 0 && (
            <div className="ku-meta"><span>{t('domains')}</span><strong>{domainLabels.join(' · ')}</strong></div>
          )}
          {node.kind === 'concept' && !node.runtime && !compact && (
            <div className="ku-stats">
              <div><em>{t('relationsLabel')}</em><strong>{node.relationCount}</strong></div>
              <div><em>{t('claims')}</em><strong>{node.claimCount}</strong></div>
              <div><em>{t('sources')}</em><strong>{node.sourceCount}</strong></div>
              <div><em>{t('evidence')}</em><strong>{node.evidenceCount}</strong></div>
            </div>
          )}
          {node.runtime && !compact && <RuntimeNodeMeta runtime={node.runtime} />}
          {runtimeDomain && !compact && <RuntimeDomainMeta domain={runtimeDomain} />}
          {node.prototype && <p className="ku-chip">{t('prototypeData')}</p>}

          <div className="ku-inspector__actions">
            {canEnter && (
              <button type="button" className="ku-enter" onClick={onEnter}>
                {t('inspector.enterWorkspace')}
                <ArrowRight size={16} aria-hidden="true" />
              </button>
            )}
            {candidateId && onReviewCandidate && (
              <button
                type="button"
                className="ku-inspector__review"
                data-testid="inspector-review"
                data-candidate-id={candidateId}
                onClick={() => onReviewCandidate(candidateId)}
              >
                {t('inspector.reviewCandidate')}
                <ArrowUpRight size={16} aria-hidden="true" />
              </button>
            )}
          </div>
          {node.runtime && <p className="ku-inspector__note">{t('inspector.reviewBoundary')}</p>}
          {runtimeDomain && <p className="ku-inspector__note">{t('inspector.domainBoundary')}</p>}
          {compact && <p className="ku-muted">{t('epistemicHint')}</p>}
        </div>
    </section>
  )
}

/** Same runtime snapshot as before; human copy never upgrades its authority. */
function RuntimeNodeMeta({ runtime }: { runtime: NonNullable<KnowledgeVisualNode['runtime']> }) {
  const { t } = useTranslation('knowledge')
  const placementLabel = runtime.placement.method === 'assigned' && runtime.placement.galaxyId
    ? displayKnowledgeName(runtime.placement.galaxyId.replace(/^galaxy\./, 'domain.'), t('inspector.assignedGalaxy'), t)
    : t('runtimeUnassigned')
  return (
    <div className="ku-runtime-meta">
      <div className="ku-meta"><span>{t('runtimeStatus')}</span><strong>{t(`inspector.status.${runtime.status}`, { defaultValue: t('inspector.unknownStatus') })}</strong></div>
      <div className="ku-meta"><span>{t('runtimePlacement')}</span><strong>{placementLabel}</strong></div>
      {runtime.origin && (
        <div className="ku-meta"><span>{t('runtimeOrigin')}</span><strong>{t(`inspector.origin.${runtime.origin}`, { defaultValue: t('inspector.unknownOrigin') })}</strong></div>
      )}
      {runtime.confirmedAt && (
        <div className="ku-meta">
          <span>{t('runtimeConfirmedAt')}</span>
          <strong>{runtime.confirmedAt.slice(0, 16).replace('T', ' ')}{runtime.confirmedBy ? ` · ${runtime.confirmedBy}` : ''}</strong>
        </div>
      )}
      {runtime.rationale && <p className="ku-runtime-meta__rationale">{runtime.rationale}</p>}
      {runtime.growthHistory.length > 0 && (
        <ul className="ku-runtime-meta__history">
          {runtime.growthHistory.map((history, index) => (
            <li key={`${history.kind}-${index}`}><span>{history.mark}</span>{history.note || t(`inspector.change.${history.kind}`, { defaultValue: t('inspector.recordedChange') })}</li>
          ))}
        </ul>
      )}
      <p className="ku-chip">{t('runtimeChip')}</p>
    </div>
  )
}

/** A Personal World Domain remains distinct from a governed Galaxy. */
function RuntimeDomainMeta({ domain }: { domain: DomainCandidateView }) {
  const { t } = useTranslation('knowledge')
  return (
    <div className="ku-runtime-meta">
      <div className="ku-meta"><span>{t('runtimeStatus')}</span><strong>{t(`inspector.status.${domain.lifecycle}`, { defaultValue: t('inspector.unknownStatus') })}</strong></div>
      <div className="ku-meta"><span>{t('runtimeDomainObservationCount')}</span><strong>{domain.observation_count}</strong></div>
      {domain.formation_reason && <p className="ku-runtime-meta__rationale">{domain.formation_reason}</p>}
    </div>
  )
}
