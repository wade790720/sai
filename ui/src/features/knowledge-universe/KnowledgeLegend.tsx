export function KnowledgeLegend() {
  return (
    <details className="ku-legend">
      <summary>Visual semantics</summary>
      <ul>
        <li>
          <strong>Cluster</strong> = Domain / Galaxy
        </li>
        <li>
          <strong>Distance</strong> = curated conceptual proximity (not embeddings)
        </li>
        <li>
          <strong>Node size</strong> = presentation importance (not evidence strength)
        </li>
        <li>
          <strong>Solid edge</strong> = direct relationship
        </li>
        <li>
          <strong>Dashed / weak</strong> = weak, inferred, or ANALOGOUS_TO
        </li>
        <li>
          <strong>Dimmed</strong> = outside current focus
        </li>
        <li>
          <strong>3D</strong> = Universe / Galaxy / Concept neighborhood ·{' '}
          <strong>2D</strong> = Claims / Evidence / Sources
        </li>
      </ul>
    </details>
  )
}
