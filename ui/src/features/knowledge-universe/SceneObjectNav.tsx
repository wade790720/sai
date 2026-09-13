import type { KnowledgeSceneViewModel, KnowledgeVisualNode } from './adapter/types'

/**
 * HTML semantic equivalent of the current 3D scene objects.
 * Shares the same nav callbacks — does not fork state.
 */
export function SceneObjectNav({
  scene,
  selectedId,
  canEnterSelected,
  onSelect,
  onEnter,
  onBack,
  canGoBack,
}: {
  scene: KnowledgeSceneViewModel
  selectedId: string | null
  canEnterSelected: boolean
  onSelect: (id: string) => void
  onEnter: (id?: string) => void
  onBack: () => void
  canGoBack: boolean
}) {
  const nodes = scene.nodes.filter((n) => n.kind === 'domain' || n.kind === 'concept')
  // Prefer primary cluster nodes first (higher importance)
  const ordered = [...nodes].sort((a, b) => b.importance - a.importance)

  return (
    <nav className="ku-scene-nav" aria-label="Knowledge scene objects">
      <div className="ku-scene-nav__head">
        <span>Scene objects</span>
        {canGoBack && (
          <button type="button" className="ku-scene-nav__back" onClick={onBack}>
            Back
          </button>
        )}
      </div>
      <ul className="ku-scene-nav__list">
        {ordered.map((node) => (
          <SceneNavItem
            key={node.id}
            node={node}
            selected={selectedId === node.id}
            canEnter={canEnterSelected && selectedId === node.id}
            onSelect={onSelect}
            onEnter={onEnter}
          />
        ))}
      </ul>
    </nav>
  )
}

function SceneNavItem({
  node,
  selected,
  canEnter,
  onSelect,
  onEnter,
}: {
  node: KnowledgeVisualNode
  selected: boolean
  canEnter: boolean
  onSelect: (id: string) => void
  onEnter: (id?: string) => void
}) {
  return (
    <li>
      <button
        type="button"
        className={`ku-scene-nav__item ${selected ? 'is-selected' : ''}`}
        aria-pressed={selected}
        onClick={() => onSelect(node.id)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && canEnter) {
            e.preventDefault()
            onEnter(node.id)
          }
        }}
      >
        <em>{node.kind}</em>
        <strong>{node.label}</strong>
      </button>
      {canEnter && (
        <button
          type="button"
          className="ku-scene-nav__enter"
          onClick={() => onEnter(node.id)}
        >
          Enter
        </button>
      )}
    </li>
  )
}

/** Pure helper for tests: IDs exposed by a11y nav must be subset of scene nodes. */
export function sceneNavObjectIds(scene: KnowledgeSceneViewModel): string[] {
  return scene.nodes
    .filter((n) => n.kind === 'domain' || n.kind === 'concept')
    .map((n) => n.id)
}
