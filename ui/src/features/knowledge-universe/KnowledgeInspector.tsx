import { useTranslation } from 'react-i18next'
import type { KnowledgeVisualNode } from './adapter/types'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'
import { formatKnowledgeType } from '../../i18n/formatters'

export function KnowledgeInspector({
  node,
  placementMethod,
  onEnter,
  canEnter,
  compact = false,
}: {
  node: KnowledgeVisualNode | null
  placementMethod: string
  onEnter: () => void
  canEnter: boolean
  compact?: boolean
}) {
  const { t } = useTranslation('knowledge')

  if (!node) {
    return (
      <aside className={`ku-inspector ${compact ? 'ku-inspector--compact' : ''}`}>
        <p className="ku-muted">{t('selectPrompt')}</p>
        <p className="ku-chip">{placementMethod}</p>
      </aside>
    )
  }

  const kindLabel = formatKnowledgeType(node.kind, t)
  const title = displayKnowledgeName(node.id, node.label, t)
  const domainLabels = node.domains.map((d) =>
    d.startsWith('domain.') ? displayKnowledgeName(d, d, t) : d,
  )

  return (
    <aside className={`ku-inspector ${compact ? 'ku-inspector--compact' : ''}`}>
      <div className="ku-inspector__type">{t('quickLook', { kind: kindLabel })}</div>
      <h2>{title}</h2>
      {!compact && node.description && <p>{node.description}</p>}
      {domainLabels.length > 0 && (
        <div className="ku-meta">
          <span>{t('domains')}</span>
          <strong>{domainLabels.join(' · ')}</strong>
        </div>
      )}
      {node.kind === 'concept' && !node.runtime && !compact && (
        <div className="ku-stats">
          <div>
            <em>{t('relationsLabel')}</em>
            <strong>{node.relationCount}</strong>
          </div>
          <div>
            <em>{t('claims')}</em>
            <strong>{node.claimCount}</strong>
          </div>
          <div>
            <em>{t('sources')}</em>
            <strong>{node.sourceCount}</strong>
          </div>
          <div>
            <em>{t('evidence')}</em>
            <strong>{node.evidenceCount}</strong>
          </div>
        </div>
      )}
      {node.runtime && !compact && <RuntimeNodeMeta runtime={node.runtime} />}
      {node.prototype && <p className="ku-chip">{t('prototypeData')}</p>}
      {canEnter && (
        <button type="button" className="ku-enter" onClick={onEnter}>
          {t('enter')}
        </button>
      )}
      {compact && <p className="ku-muted">{t('epistemicHint')}</p>}
    </aside>
  )
}

/**
 * LIVING-003-LIVE-002B: the same facts the LIVING-003-LIVE-002 runtime
 * inspector shows in the 2D panel (status, provenance, placement, growth
 * history) — reused here rather than re-derived, so a node grown by Sai
 * never dead-ends into a poorer inspector just because it was selected in 3D.
 */
function RuntimeNodeMeta({ runtime }: { runtime: NonNullable<KnowledgeVisualNode['runtime']> }) {
  const { t } = useTranslation('knowledge')
  const placementLabel =
    runtime.placement.method === 'assigned' && runtime.placement.galaxyId
      ? runtime.placement.galaxyId
      : t('runtimeUnassigned')
  return (
    <div className="ku-runtime-meta">
      <div className="ku-meta">
        <span>{t('runtimeStatus')}</span>
        <strong>{runtime.status}</strong>
      </div>
      <div className="ku-meta">
        <span>{t('runtimePlacement')}</span>
        <strong>{placementLabel}</strong>
      </div>
      {runtime.origin && (
        <div className="ku-meta">
          <span>{t('runtimeOrigin')}</span>
          <strong>{runtime.origin}</strong>
        </div>
      )}
      {runtime.confirmedAt && (
        <div className="ku-meta">
          <span>{t('runtimeConfirmedAt')}</span>
          <strong>
            {runtime.confirmedAt.slice(0, 16).replace('T', ' ')}
            {runtime.confirmedBy ? ` · ${runtime.confirmedBy}` : ''}
          </strong>
        </div>
      )}
      {runtime.rationale && <p className="ku-runtime-meta__rationale">{runtime.rationale}</p>}
      {runtime.growthHistory.length > 0 && (
        <ul className="ku-runtime-meta__history">
          {runtime.growthHistory.map((h, i) => (
            <li key={`${h.kind}-${i}`}>
              <span>{h.mark}</span>
              {h.note || h.kind}
            </li>
          ))}
        </ul>
      )}
      <p className="ku-chip">{t('runtimeChip')}</p>
    </div>
  )
}
