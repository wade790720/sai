import { StatusBadge } from '../docs/components/StatusBadge'
import type { SaiScene } from '../../lib/sai-docs/types'

export function SceneStatusLens({ scene }: { scene: SaiScene }) {
  return (
    <div className="scene-status">
      <p className="docs-muted">IMPLEMENTATION STATE — not live runtime telemetry.</p>
      <ul className="docs-kv">
        <li>
          <em>{scene.name} (this scene)</em>
          <StatusBadge status={scene.status} />
        </li>
        {scene.nodes.map((n) => (
          <li key={n.id}>
            <em>{n.name}</em>
            <StatusBadge status={n.status} />
          </li>
        ))}
      </ul>
    </div>
  )
}
