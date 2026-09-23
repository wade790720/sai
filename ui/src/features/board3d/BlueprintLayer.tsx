import { Edges, Html, Line } from '@react-three/drei'
import * as THREE from 'three'
import { useMemo } from 'react'
import type { SaiScene } from '../../lib/sai-docs/types'
import { statusColor } from '../docs/components/StatusBadge'
import { ringOrder } from '../scene-map/ringOrder'
import { BOARD, PLATE_TOP } from './boardModel'

/**
 * The architecture layer: the docs scene (Perception / Memory / Universes …),
 * floated above the live board like a glass overlay.
 *
 * It is the PLAN, not telemetry - chips are coloured by implementation status
 * from the docs and nothing on this layer lights up from runtime events. The
 * runtime's real stages live on the board underneath; drawing them onto these
 * nodes would claim a mapping the code does not have.
 */

const RX = 10.5
const RZ = 5.6
const CHIP_W = 3
const CHIP_D = 1.5
const CHIP_H = 0.55
const REST = 2.4
const RISE = 7.5

const smooth = (a: number, b: number, x: number) => {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)))
  return t * t * (3 - 2 * t)
}

function blueprintPositions(scene: SaiScene) {
  const ordered = ringOrder(scene.nodes, scene.relations)
  const pos = new Map<string, [number, number]>()
  ordered.forEach((n, i) => {
    const a = ((360 / Math.max(ordered.length, 1)) * i - 90) * (Math.PI / 180)
    pos.set(n.id, [RX * Math.cos(a), RZ * Math.sin(a)])
  })
  return { ordered, pos }
}

export function BlueprintLayer({
  scene,
  level,
  selectedId,
  onSelect,
  onEnter,
  showLabels,
}: {
  scene: SaiScene
  /** 0 hidden .. 1 fully lifted. */
  level: number
  selectedId: string | null
  onSelect: (id: string | null) => void
  onEnter: (path: string) => void
  showLabels: boolean
}) {
  const { ordered, pos } = useMemo(() => blueprintPositions(scene), [scene])
  const opacity = smooth(0, 0.18, level)
  const y = REST + RISE * level

  if (opacity <= 0.01) return null

  return (
    <group>
      {/* Guide posts from the board's corners up to the layer. */}
      {(
        [
          [-1, -1],
          [1, -1],
          [-1, 1],
          [1, 1],
        ] as const
      ).map(([sx, sz]) => (
        <Line
          key={`${sx}${sz}`}
          points={[
            [sx * (BOARD.w / 2 - 0.7), PLATE_TOP, sz * (BOARD.d / 2 - 0.7)],
            [sx * (BOARD.w / 2 - 0.7), y, sz * (BOARD.d / 2 - 0.7)],
          ]}
          color="#57d3c4"
          lineWidth={1}
          dashed
          dashSize={0.3}
          gapSize={0.3}
          transparent
          opacity={0.35 * opacity}
        />
      ))}

      <group position={[0, y, 0]}>
        {/* glass plate */}
        <mesh rotation={[-Math.PI / 2, 0, 0]}>
          <planeGeometry args={[BOARD.w, BOARD.d]} />
          <meshBasicMaterial
            color="#7c93ff"
            transparent
            // MAP-3D-002: a whisper of glass, not a blue sheet over the board
            opacity={0.006 * opacity}
            side={THREE.DoubleSide}
            depthWrite={false}
          />
        </mesh>
        <lineSegments position={[0, 0.001, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <edgesGeometry args={[new THREE.PlaneGeometry(BOARD.w, BOARD.d)]} />
          <lineBasicMaterial color="#7c93ff" transparent opacity={0.28 * opacity} />
        </lineSegments>

        {/* relations */}
        {scene.relations.map((r) => {
          const a = pos.get(r.source)
          const b = pos.get(r.target)
          if (!a || !b) return null
          const touched = selectedId === r.source || selectedId === r.target
          return (
            <Line
              key={`${r.source}-${r.target}-${r.type}`}
              points={[
                [a[0], CHIP_H, a[1]],
                [b[0], CHIP_H, b[1]],
              ]}
              color={touched ? '#9be5da' : '#7c93ff'}
              lineWidth={touched ? 2 : 1.2}
              transparent
              opacity={(touched ? 0.9 : 0.45) * opacity}
            />
          )
        })}

        {/* the scene's own identity at the centre */}
        <mesh position={[0, CHIP_H / 2, 0]}>
          <cylinderGeometry args={[1.2, 1.2, CHIP_H, 32]} />
          <meshBasicMaterial color="#9b8cff" transparent opacity={0.1 * opacity} />
          <Edges color="#9b8cff" transparent opacity={0.6 * opacity} />
        </mesh>
        {showLabels && (
          <Html position={[0, CHIP_H + 0.7, 0]} center zIndexRange={[12, 0]} style={{ pointerEvents: 'none' }}>
            <div className="b3d-tag is-blueprint" style={{ opacity }}>
              <span>{scene.name}</span>
              <em>{scene.type}</em>
            </div>
          </Html>
        )}

        {ordered.map((n) => {
          const p = pos.get(n.id)!
          const color = statusColor(n.status)
          const planned = n.status === 'not-implemented'
          const selected = selectedId === n.id
          return (
            <group key={n.id} position={[p[0], 0, p[1]]}>
              <mesh
                position={[0, CHIP_H / 2, 0]}
                onClick={(e) => {
                  e.stopPropagation()
                  onSelect(n.id)
                }}
                onDoubleClick={(e) => {
                  e.stopPropagation()
                  if (n.enterPath) onEnter(n.enterPath)
                }}
              >
                <boxGeometry args={[CHIP_W, CHIP_H, CHIP_D]} />
                <meshBasicMaterial
                  color={color}
                  transparent
                  opacity={(planned ? 0.03 : 0.08) * opacity}
                  depthWrite={false}
                />
                <Edges color={selected ? '#ffffff' : color} transparent opacity={(planned ? 0.45 : 0.85) * opacity} />
              </mesh>
              {showLabels && (
                <Html
                  position={[0, CHIP_H + 0.65, 0]}
                  center
                  zIndexRange={[12, 0]}
                  style={{ pointerEvents: 'none' }}
                >
                  <div
                    className={`b3d-tag is-blueprint${selected ? ' is-selected' : ''}${planned ? ' is-planned' : ''}`}
                    style={{ opacity, ['--tag-accent' as string]: color }}
                  >
                    <span>{n.name}</span>
                    <em>{n.type}</em>
                  </div>
                </Html>
              )}
            </group>
          )
        })}
      </group>
    </group>
  )
}
