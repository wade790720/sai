import { Html, Line } from '@react-three/drei'
import type { KnowledgeVisualEdge, KnowledgeVisualNode } from '../adapter/types'

export function DomainMesh({
  node,
  selected,
  dimmed,
  onSelect,
  onEnter,
}: {
  node: KnowledgeVisualNode
  selected: boolean
  dimmed: boolean
  onSelect: (id: string) => void
  onEnter: (id: string) => void
}) {
  const r = node.radius ?? 3.5
  const opacity = dimmed ? 0.08 : selected ? 0.22 : 0.14
  return (
    <group position={node.position as [number, number, number]}>
      <mesh
        onClick={(e) => {
          e.stopPropagation()
          onSelect(node.id)
        }}
        onDoubleClick={(e) => {
          e.stopPropagation()
          onEnter(node.id)
        }}
      >
        <sphereGeometry args={[r, 32, 32]} />
        <meshStandardMaterial
          color={selected ? '#8faaa5' : '#3a4543'}
          transparent
          opacity={opacity}
          roughness={0.85}
          metalness={0.05}
          depthWrite={false}
        />
      </mesh>
      <mesh>
        <sphereGeometry args={[r * 1.02, 24, 24]} />
        <meshBasicMaterial color="#8faaa5" wireframe transparent opacity={dimmed ? 0.04 : 0.12} />
      </mesh>
      {!dimmed && (
        <Html center distanceFactor={28} style={{ pointerEvents: 'none' }}>
          <div className={`ku-label ${selected ? 'is-selected' : ''}`}>{node.label}</div>
        </Html>
      )}
    </group>
  )
}

export function ConceptMesh({
  node,
  selected,
  related,
  dimmed,
  onSelect,
  onEnter,
}: {
  node: KnowledgeVisualNode
  selected: boolean
  related: boolean
  dimmed: boolean
  onSelect: (id: string) => void
  onEnter: (id: string) => void
}) {
  const size = 0.28 + node.importance * 0.35
  const opacity = dimmed ? 0.12 : selected ? 1 : related ? 0.85 : 0.55
  const color = node.kind === 'claim' ? '#a89878' : selected ? '#c5d8d3' : '#8faaa5'
  return (
    <group position={node.position as [number, number, number]}>
      <mesh
        onClick={(e) => {
          e.stopPropagation()
          onSelect(node.id)
        }}
        onDoubleClick={(e) => {
          e.stopPropagation()
          if (node.kind === 'concept') onEnter(node.id)
        }}
      >
        <sphereGeometry args={[size, 20, 20]} />
        <meshStandardMaterial
          color={color}
          transparent
          opacity={opacity}
          roughness={0.55}
          metalness={0.08}
        />
      </mesh>
      {!dimmed && (
        <Html center distanceFactor={18} style={{ pointerEvents: 'none' }}>
          <div className={`ku-label ku-label--sm ${selected ? 'is-selected' : ''}`}>
            {node.label}
            {node.prototype ? <em> proto</em> : null}
          </div>
        </Html>
      )}
    </group>
  )
}

export function RelationLine({
  edge,
  nodes,
  emphasize,
}: {
  edge: KnowledgeVisualEdge
  nodes: KnowledgeVisualNode[]
  emphasize: boolean
}) {
  const a = nodes.find((n) => n.id === edge.sourceVisualId)
  const b = nodes.find((n) => n.id === edge.targetVisualId)
  if (!a || !b) return null

  const opacity = emphasize
    ? edge.weak
      ? 0.55
      : 0.85
    : edge.crossDomain
      ? 0.28
      : edge.weak
        ? 0.22
        : 0.35

  const color = edge.weak ? '#a89878' : edge.crossDomain ? '#8a849c' : '#6f8380'
  const mid: [number, number, number] = [
    (a.position[0] + b.position[0]) / 2,
    (a.position[1] + b.position[1]) / 2 + 0.35,
    (a.position[2] + b.position[2]) / 2,
  ]

  return (
    <group>
      <Line
        points={[
          a.position as [number, number, number],
          b.position as [number, number, number],
        ]}
        color={color}
        transparent
        opacity={opacity}
        dashed={edge.weak || edge.crossDomain}
        dashSize={edge.weak ? 0.25 : 0.18}
        gapSize={edge.weak ? 0.2 : 0.12}
        lineWidth={emphasize ? 1.5 : 1}
      />
      {emphasize && (
        <Html position={mid} center style={{ pointerEvents: 'none' }}>
          <div className={`ku-edge-label ${edge.weak ? 'is-weak' : ''}`}>
            {edge.weak ? '· · · ' : ''}
            {edge.label}
            {edge.weak ? ' · · ·' : ''}
          </div>
        </Html>
      )}
    </group>
  )
}
