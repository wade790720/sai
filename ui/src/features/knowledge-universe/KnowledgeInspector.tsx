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
      {node.kind === 'concept' && !compact && (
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
