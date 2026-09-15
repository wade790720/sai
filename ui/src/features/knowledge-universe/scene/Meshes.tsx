import { Html, Line } from '@react-three/drei'
import * as THREE from 'three'
import { useTranslation } from 'react-i18next'
import type { KnowledgeVisualEdge, KnowledgeVisualNode } from '../adapter/types'
import { displayKnowledgeName } from '../../../i18n/knowledgeDisplay'
import { formatEdgeLabel } from '../../../i18n/formatters'

/** Deterministic tiny label offset to reduce overlap (not a physics engine). */
function labelOffset(id: string): [number, number] {
  let h = 0
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0
  const ox = ((h % 7) - 3) * 6
  const oy = (((h >> 3) % 5) - 2) * 8
  return [ox, oy]
}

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
  const { t } = useTranslation('knowledgeEntities')
  const label = displayKnowledgeName(node.id, node.label, t)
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
      {/* A low-frequency shell reads as a region with volume. The previous
          24×24 wireframe rendered ~1100 segments per domain, which looked
          like a node graph — the one thing the Universe must not look like. */}
      <mesh>
        <sphereGeometry args={[r * 1.02, 10, 7]} />
        <meshBasicMaterial color="#8faaa5" wireframe transparent opacity={dimmed ? 0.03 : 0.07} />
      </mesh>
      {/* Back-side shell gives the rim its edge without adding lines. */}
      <mesh>
        <sphereGeometry args={[r * 1.04, 32, 32]} />
        <meshBasicMaterial
          color={selected ? '#b9ccc7' : '#8faaa5'}
          transparent
          opacity={dimmed ? 0.03 : selected ? 0.12 : 0.07}
          side={THREE.BackSide}
          depthWrite={false}
        />
      </mesh>
      {!dimmed && (
        <Html center distanceFactor={28} style={{ pointerEvents: 'none' }}>
          <div className={`ku-label ${selected ? 'is-selected' : ''}`}>{label}</div>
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
  showLabel,
  onSelect,
  onEnter,
}: {
  node: KnowledgeVisualNode
  selected: boolean
  related: boolean
  dimmed: boolean
  showLabel: boolean
  onSelect: (id: string) => void
  onEnter: (id: string) => void
}) {
  const { t } = useTranslation(['knowledgeEntities', 'knowledge'])
  const label = displayKnowledgeName(node.id, node.label, t)
  const size = 0.28 + node.importance * 0.35
  const opacity = dimmed ? 0.12 : selected ? 1 : related ? 0.85 : 0.7
  const color = selected ? '#c5d8d3' : related ? '#9fb8b2' : '#8faaa5'
  const [ox, oy] = labelOffset(node.id)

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
      {showLabel && (
        <Html
          center
          distanceFactor={16}
          style={{ pointerEvents: 'none', transform: `translate(${ox}px, ${oy}px)` }}
        >
          <div
            className={`ku-label ku-label--sm ${selected ? 'is-selected' : ''} ${related && !selected ? 'is-related' : ''}`}
          >
            {label}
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
  showLabel,
}: {
  edge: KnowledgeVisualEdge
  nodes: KnowledgeVisualNode[]
  emphasize: boolean
  showLabel: boolean
}) {
  const { t } = useTranslation('knowledge')
  const a = nodes.find((n) => n.id === edge.sourceVisualId)
  const b = nodes.find((n) => n.id === edge.targetVisualId)
  if (!a || !b) return null

  const isBridge = Boolean(edge.aggregated)
  const opacity = emphasize
    ? edge.weak
      ? 0.55
      : 0.9
    : edge.weak
      ? 0.22
      : isBridge
        ? 0.4
        : 0.35

  const color = edge.weak ? '#a89878' : isBridge ? '#9aa8b8' : '#6f8380'
  const dashed = edge.weak || (edge.crossDomain && !isBridge)
  const mid: [number, number, number] = [
    (a.position[0] + b.position[0]) / 2,
    (a.position[1] + b.position[1]) / 2 + 0.35,
    (a.position[2] + b.position[2]) / 2,
  ]
  const label = formatEdgeLabel(edge, t)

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
        dashed={dashed}
        dashSize={edge.weak ? 0.25 : 0.18}
        gapSize={edge.weak ? 0.2 : 0.12}
        lineWidth={emphasize || isBridge ? 1.6 : 1}
      />
      {showLabel && (
        <Html position={mid} center style={{ pointerEvents: 'none' }}>
          <div className={`ku-edge-label ${edge.weak ? 'is-weak' : ''} ${isBridge ? 'is-bridge' : ''}`}>
            {edge.weak ? '· · · ' : ''}
            {label}
            {edge.weak ? ' · · ·' : ''}
          </div>
        </Html>
      )}
    </group>
  )
}
