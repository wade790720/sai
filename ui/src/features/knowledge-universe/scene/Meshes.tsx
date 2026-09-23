import { Html } from '@react-three/drei'
import type { ThreeEvent } from '@react-three/fiber'
import * as THREE from 'three'
import './NodeMaterial'
import { useTranslation } from 'react-i18next'
import type { KnowledgeVisualNode } from '../adapter/types'
import { displayKnowledgeName } from '../../../i18n/knowledgeDisplay'
import { conceptBodyRadius } from './circuitGeometry'

/* One palette for the spatial layers, matched to the Concept reading
   environment so the two do not look like different products. */
const DOMAIN_DEEP = new THREE.Color('#0e1316')
const DOMAIN_LIGHT = new THREE.Color('#7e94a4')
// WORLD-UI-001: the user's own confirmed Domain carries the one accent hue
// (CIRCUIT.mine) so it reads as theirs, not as another seed Galaxy.
const DOMAIN_LIGHT_MINE = new THREE.Color('#8e95e0')
const CONCEPT_DEEP = new THREE.Color('#121a20')
const CONCEPT_LIGHT = new THREE.Color('#9fb6c9')
const CONCEPT_LIGHT_ON = new THREE.Color('#cfe0ea')

export type Haze = { near: number; far: number }

/** Hover in/out for the cursor + socket highlight. Stops propagation so the
 *  body in front wins over the one behind it. */
function hoverHandlers(id: string, onHover: (id: string | null) => void) {
  return {
    onPointerOver: (e: ThreeEvent<PointerEvent>) => {
      e.stopPropagation()
      onHover(id)
    },
    onPointerOut: () => onHover(null),
  }
}

export function DomainMesh({
  node,
  selected,
  dimmed,
  hovered,
  haze,
  onSelect,
  onEnter,
  onHover,
}: {
  node: KnowledgeVisualNode
  selected: boolean
  dimmed: boolean
  hovered: boolean
  haze: Haze
  onSelect: (id: string) => void
  onEnter: (id: string) => void
  onHover: (id: string | null) => void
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
  const mine = Boolean(node.dynamicDomain) && !provisional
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
  const rim = provisional ? (selected || hovered ? 0.3 : 0.2) : selected ? 0.62 : hovered ? 0.54 : 0.44
  // Glow is earned by selection (WORLD-UI-001): idle bodies shed less light
  // than they used to, so the selected one is the only bright thing.
  const glowStrength = provisional ? (selected ? 0.18 : 0.08) : selected ? 0.42 : 0.14
  const light = mine ? DOMAIN_LIGHT_MINE : DOMAIN_LIGHT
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
        {...hoverHandlers(node.id, onHover)}
      >
        <sphereGeometry args={[r, 48, 48]} />
        {/* A domain is a region, not an object: very low rim, no inner
            energy, so it reads as atmosphere the concepts sit inside. */}
        <nodeMaterial
          key={`${node.id}-${presence}-${haze.far.toFixed(1)}`}
          uDeep={DOMAIN_DEEP}
          uLight={light}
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
          uLight={light}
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
          <div
            className={`ku-label ${selected ? 'is-selected' : ''} ${provisional ? 'is-provisional' : ''}`}
            data-label-priority={selected || hovered ? 9 : provisional ? 2 : 3}
          >
            {label}
            {provisional && <span className="ku-label-tag">{tk('runtimeDomainProvisional')}</span>}
            {mine && <span className="ku-label-tag is-mine">{tk('runtimeDomainConfirmed')}</span>}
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
  hovered,
  haze,
  onSelect,
  onEnter,
  onHover,
}: {
  node: KnowledgeVisualNode
  selected: boolean
  related: boolean
  dimmed: boolean
  showLabel: boolean
  hovered: boolean
  haze: Haze
  onSelect: (id: string) => void
  onEnter: (id: string) => void
  onHover: (id: string | null) => void
}) {
  const { t } = useTranslation(['knowledgeEntities', 'knowledge'])
  const label = displayKnowledgeName(node.id, node.label, t)
  // Importance drove a 0.28-0.63 range, too narrow to read as hierarchy.
  // Widened, but bounded by the curated layout spacing — larger and
  // neighbouring concepts start intersecting.
  const size = conceptBodyRadius(node.importance)
  // Brightness is earned: a concept with more recorded reasoning behind it
  // genuinely glows more. Derived from real counts, not decoration.
  const weight = Math.min(
    1,
    (node.claimCount * 1.5 + node.evidenceCount + node.relationCount * 0.5) / 8,
  )
  const presence = dimmed ? 0.22 : selected ? 1 : related || hovered ? 0.9 : 0.62
  const rim = selected ? 1.05 : related || hovered ? 0.72 : 0.5
  const light = selected ? CONCEPT_LIGHT_ON : CONCEPT_LIGHT
  const tag = `${node.id}-${presence}-${rim}-${selected}-${haze.far.toFixed(1)}`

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
        {...hoverHandlers(node.id, onHover)}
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
          uStrength={(selected ? 0.55 : 0.18) * (0.4 + weight * 0.6)}
          uPresence={presence}
          uFogNear={haze.near}
          uFogFar={haze.far}
          transparent
          depthWrite={false}
          side={THREE.BackSide}
          blending={THREE.AdditiveBlending}
        />
      </mesh>

      {/* Hung under the body, centred, at a constant pixel size: a label
          on top of a translucent sphere read as off-centre, and a
          distance-scaled one grew huge inside a galaxy. The prototype flag
          lives in the inspector (原型資料), not on the label. */}
      {showLabel && (
        <Html
          position={[0, -size - 0.1, 0]}
          style={{ pointerEvents: 'none', transform: 'translate(-50%, 0)' }}
        >
          <div
            className={`ku-label ku-label--sm ${selected ? 'is-selected' : ''} ${related && !selected ? 'is-related' : ''}`}
            data-label-priority={selected || hovered ? 9 : related ? 4 : 1 + node.importance}
          >
            {label}
          </div>
        </Html>
      )}
    </group>
  )
}
