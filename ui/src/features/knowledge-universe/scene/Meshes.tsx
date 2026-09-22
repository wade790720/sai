import { Html, Line } from '@react-three/drei'
import * as THREE from 'three'
import './NodeMaterial'
import { useTranslation } from 'react-i18next'
import type { KnowledgeVisualEdge, KnowledgeVisualNode } from '../adapter/types'
import { displayKnowledgeName } from '../../../i18n/knowledgeDisplay'
import { formatEdgeLabel } from '../../../i18n/formatters'

/* One palette for the spatial layers, matched to the Concept reading
   environment so the two do not look like different products. */
const DOMAIN_DEEP = new THREE.Color('#0e1316')
const DOMAIN_LIGHT = new THREE.Color('#7e94a4')
const CONCEPT_DEEP = new THREE.Color('#121a20')
const CONCEPT_LIGHT = new THREE.Color('#9fb6c9')
const CONCEPT_LIGHT_ON = new THREE.Color('#cfe0ea')

/** Deterministic tiny label offset to reduce overlap (not a physics engine). */
function labelOffset(id: string): [number, number] {
  let h = 0
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0
  const ox = ((h % 7) - 3) * 6
  const oy = (((h >> 3) % 5) - 2) * 8
  return [ox, oy]
}

export type Haze = { near: number; far: number }

export function DomainMesh({
  node,
  selected,
  dimmed,
  haze,
  onSelect,
  onEnter,
}: {
  node: KnowledgeVisualNode
  selected: boolean
  dimmed: boolean
  haze: Haze
  onSelect: (id: string) => void
  onEnter: (id: string) => void
}) {
  const { t } = useTranslation('knowledgeEntities')
  const { t: tk } = useTranslation('knowledge')
  const label = displayKnowledgeName(node.id, node.label, t)
  const r = node.radius ?? 3.5
  // WORLD-001C: a DomainCandidate is not a static/governed Galaxy — it must
  // never read as equally solid. Presence and rim both drop further than
  // ordinary `dimmed` ever goes (0.34 floor), so it stays visibly a forming
  // shell even when selected, and the label carries the same distinction in
  // text (no icon-only signal — WORLD-001C requirement #4).
  const provisional = Boolean(node.provisional)
  const presence = provisional
    ? dimmed
      ? 0.16
      : selected
        ? 0.5
        : 0.32
    : dimmed
      ? 0.34
      : selected
        ? 1
        : 0.88
  const rim = provisional ? (selected ? 0.3 : 0.2) : selected ? 0.62 : 0.44
  const glowStrength = provisional ? (selected ? 0.18 : 0.1) : selected ? 0.42 : 0.26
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
        <sphereGeometry args={[r, 48, 48]} />
        {/* A domain is a region, not an object: very low rim, no inner
            energy, so it reads as atmosphere the concepts sit inside. */}
        <nodeMaterial
          key={`${node.id}-${presence}-${haze.far.toFixed(1)}`}
          uDeep={DOMAIN_DEEP}
          uLight={DOMAIN_LIGHT}
          uRim={rim}
          uEnergy={0}
          uPresence={presence}
          uFogNear={haze.near}
          uFogFar={haze.far}
          transparent
          depthWrite={false}
        />
      </mesh>

      <mesh scale={1.035}>
        <sphereGeometry args={[r, 32, 32]} />
        <nodeGlowMaterial
          key={`${node.id}-glow-${presence}-${haze.far.toFixed(1)}`}
          uLight={DOMAIN_LIGHT}
          uStrength={glowStrength}
          uPresence={presence}
          uFogNear={haze.near}
          uFogFar={haze.far}
          transparent
          depthWrite={false}
          side={THREE.BackSide}
          blending={THREE.AdditiveBlending}
        />
      </mesh>

      {!dimmed && (
        <Html center distanceFactor={28} style={{ pointerEvents: 'none' }}>
          <div className={`ku-label ${selected ? 'is-selected' : ''} ${provisional ? 'is-provisional' : ''}`}>
            {label}
            {provisional && <span className="ku-label-tag">{tk('runtimeDomainProvisional')}</span>}
          </div>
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
  haze,
  onSelect,
  onEnter,
}: {
  node: KnowledgeVisualNode
  selected: boolean
  related: boolean
  dimmed: boolean
  showLabel: boolean
  haze: Haze
  onSelect: (id: string) => void
  onEnter: (id: string) => void
}) {
  const { t } = useTranslation(['knowledgeEntities', 'knowledge'])
  const label = displayKnowledgeName(node.id, node.label, t)
  // Importance drove a 0.28-0.63 range, too narrow to read as hierarchy.
  // Widened, but bounded by the curated layout spacing — larger and
  // neighbouring concepts start intersecting.
  const size = 0.26 + node.importance * 0.42
  // Brightness is earned: a concept with more recorded reasoning behind it
  // genuinely glows more. Derived from real counts, not decoration.
  const weight = Math.min(
    1,
    (node.claimCount * 1.5 + node.evidenceCount + node.relationCount * 0.5) / 8,
  )
  const presence = dimmed ? 0.22 : selected ? 1 : related ? 0.9 : 0.62
  const rim = selected ? 1.05 : related ? 0.72 : 0.5
  const light = selected ? CONCEPT_LIGHT_ON : CONCEPT_LIGHT
  const tag = `${node.id}-${presence}-${rim}-${selected}-${haze.far.toFixed(1)}`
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
        <sphereGeometry args={[size, 40, 40]} />
        <nodeMaterial
          key={tag}
          uDeep={CONCEPT_DEEP}
          uLight={light}
          uRim={rim}
          uEnergy={weight}
          uPresence={presence}
          uFogNear={haze.near}
          uFogFar={haze.far}
          transparent
          depthWrite={false}
        />
      </mesh>

      {/* Light shed into the surrounding space, scaled by the same weight. */}
      <mesh scale={1.16 + weight * 0.18}>
        <sphereGeometry args={[size, 24, 24]} />
        <nodeGlowMaterial
          key={`${tag}-glow`}
          uLight={light}
          uStrength={(selected ? 0.55 : 0.3) * (0.4 + weight * 0.6)}
          uPresence={presence}
          uFogNear={haze.near}
          uFogFar={haze.far}
          transparent
          depthWrite={false}
          side={THREE.BackSide}
          blending={THREE.AdditiveBlending}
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
