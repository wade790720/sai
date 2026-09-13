import type { KnowledgeVisualNode } from './adapter/types'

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
  if (!node) {
    return (
      <aside className={`ku-inspector ${compact ? 'ku-inspector--compact' : ''}`}>
        <p className="ku-muted">Select a domain or concept.</p>
        <p className="ku-chip">{placementMethod}</p>
      </aside>
    )
  }

  return (
    <aside className={`ku-inspector ${compact ? 'ku-inspector--compact' : ''}`}>
      <div className="ku-inspector__type">{node.kind} · quick look</div>
      <h2>{node.label}</h2>
      {!compact && node.description && <p>{node.description}</p>}
      {node.domains.length > 0 && (
        <div className="ku-meta">
          <span>Domains</span>
          <strong>{node.domains.join(' · ')}</strong>
        </div>
      )}
      {node.kind === 'concept' && !compact && (
        <div className="ku-stats">
          <div>
            <em>Relations</em>
            <strong>{node.relationCount}</strong>
          </div>
          <div>
            <em>Claims</em>
            <strong>{node.claimCount}</strong>
          </div>
          <div>
            <em>Sources</em>
            <strong>{node.sourceCount}</strong>
          </div>
          <div>
            <em>Evidence</em>
            <strong>{node.evidenceCount}</strong>
          </div>
        </div>
      )}
      {node.prototype && <p className="ku-chip">PROTOTYPE DATA</p>}
      {canEnter && (
        <button type="button" className="ku-enter" onClick={onEnter}>
          ENTER
        </button>
      )}
      {compact && (
        <p className="ku-muted">Epistemic detail → structured panel below / beside.</p>
      )}
    </aside>
  )
}
