import { AnimatedLoop } from '../docs/components/AnimatedLoop'
import { StatusBadge } from '../docs/components/StatusBadge'
import type { SaiScene } from '../../lib/sai-docs/types'

export function SceneFlowLens({ scene }: { scene: SaiScene }) {
  if (scene.flow.length === 0) {
    return <p className="docs-empty">No flow defined for this scene.</p>
  }

  const withStatus = scene.flow.filter((s) => s.status)

  return (
    <div className="scene-flow">
      <AnimatedLoop stages={scene.flow.map((s) => s.label)} />
      {withStatus.length > 0 && (
        <ul className="scene-flow__legend">
          {withStatus.map((s) => (
            <li key={s.id}>
              <span>{s.label}</span>
              <StatusBadge status={s.status!} />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
