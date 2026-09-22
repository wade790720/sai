import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { Edges, Grid, Html, Line, OrbitControls } from '@react-three/drei'
import * as THREE from 'three'
import { memo, useEffect, useLayoutEffect, useMemo, useRef, type ReactNode } from 'react'
import type { BoardEngine, ChipPhase, EngineSnapshot } from './boardEngine'
import {
  BOARD,
  CHIPS,
  PLATE_TOP,
  TRACES,
  pointOnPath,
  tracePath,
  type ChipDef,
  type TraceDef,
} from './boardModel'

/**
 * The 3D board. Everything that moves is driven from `engine` inside
 * `useFrame`, by mutating materials directly: React re-renders only when a
 * chip's label or selection changes, never per frame.
 *
 * Colours mirror ui/src/design/tokens.css (--sai-accent, --sai-sem-*). three.js
 * cannot read CSS variables, so they are repeated here; keep them in step.
 */

const C = {
  bg: '#050808',
  plate: '#0a1513',
  copper: '#1a3a36',
  copperLit: '#57d3c4',
  chip: '#101b1c',
  pin: '#a99a6a',
  accentSoft: '#9be5da',
  ok: '#6fae8f',
  warn: '#c9a26a',
  bad: '#b46a6a',
  off: '#3a403f',
  dev: '#7c93ff',
} as const

const TONE: Record<ChipPhase, THREE.Color> = {
  idle: new THREE.Color('#000000'),
  active: new THREE.Color('#bff5ec'),
  done: new THREE.Color(C.copperLit),
  failed: new THREE.Color('#d05a5a'),
  degraded: new THREE.Color(C.warn),
}

/** Steady state from the system/provider polls: the LED and how lit the body is. */
export interface ChipBase {
  led: string
  /** 0..1 - a blocked or unconfigured chip is drawn darker than a ready one. */
  body: number
}

export interface ChipLabel {
  name: string
  sub: string
}

export interface CameraGoal {
  pos: [number, number, number]
  target: [number, number, number]
  nonce: number
}

export const PRESETS = {
  iso: { pos: [0, 17, 22], target: [0, 0, 0] },
  top: { pos: [0, 28.5, 0.01], target: [0, 0, 0] },
  side: { pos: [0, 5.5, 31], target: [0, 0, 0] },
  layers: { pos: [0, 21, 25], target: [0, 4, 0] },
} as const satisfies Record<string, Omit<CameraGoal, 'nonce'>>

const ease = (u: number) => (u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2)

// ---------------------------------------------------------------- textures

let haloTexture: THREE.CanvasTexture | null = null
function halo(): THREE.CanvasTexture {
  if (haloTexture) return haloTexture
  const size = 128
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = size
  const ctx = canvas.getContext('2d')!
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2)
  g.addColorStop(0, 'rgba(255,255,255,1)')
  g.addColorStop(0.35, 'rgba(255,255,255,0.45)')
  g.addColorStop(1, 'rgba(255,255,255,0)')
  ctx.fillStyle = g
  ctx.fillRect(0, 0, size, size)
  haloTexture = new THREE.CanvasTexture(canvas)
  return haloTexture
}

// ------------------------------------------------------------------- board

function Plate() {
  return (
    <group>
      <mesh position={[0, PLATE_TOP - BOARD.thick / 2, 0]}>
        <boxGeometry args={[BOARD.w, BOARD.thick, BOARD.d]} />
        <meshStandardMaterial color={C.plate} roughness={0.85} metalness={0.15} />
        <Edges color="#1f4a45" />
      </mesh>
      <Grid
        position={[0, PLATE_TOP + 0.004, 0]}
        args={[BOARD.w, BOARD.d]}
        cellSize={1}
        cellThickness={0.5}
        cellColor="#0f2624"
        sectionSize={5}
        sectionThickness={0.9}
        sectionColor="#17403b"
        fadeDistance={70}
        fadeStrength={1}
      />
      {/* mounting holes */}
      {(
        [
          [-1, -1],
          [1, -1],
          [-1, 1],
          [1, 1],
        ] as const
      ).map(([sx, sz]) => (
        <mesh
          key={`${sx}${sz}`}
          position={[sx * (BOARD.w / 2 - 0.7), PLATE_TOP + 0.01, sz * (BOARD.d / 2 - 0.7)]}
          rotation={[-Math.PI / 2, 0, 0]}
        >
          <ringGeometry args={[0.16, 0.3, 24]} />
          <meshBasicMaterial color="#1f4a45" />
        </mesh>
      ))}
    </group>
  )
}

// ------------------------------------------------------------------- chips

function Pins({ def }: { def: ChipDef }) {
  const ref = useRef<THREE.InstancedMesh>(null)
  const alongX = def.w >= def.d
  useLayoutEffect(() => {
    const mesh = ref.current
    if (!mesh) return
    const m = new THREE.Matrix4()
    const span = (alongX ? def.w : def.d) - 0.5
    let i = 0
    for (const side of [-1, 1]) {
      for (let k = 0; k < def.pins; k++) {
        const t = def.pins === 1 ? 0 : k / (def.pins - 1) - 0.5
        const along = t * span
        const off = ((alongX ? def.d : def.w) / 2 + 0.09) * side
        m.setPosition(alongX ? along : off, 0.05, alongX ? off : along)
        mesh.setMatrixAt(i++, m)
      }
    }
    mesh.instanceMatrix.needsUpdate = true
  }, [def, alongX])
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, def.pins * 2]}>
      <boxGeometry args={alongX ? [0.13, 0.05, 0.3] : [0.3, 0.05, 0.13]} />
      <meshStandardMaterial color={C.pin} roughness={0.4} metalness={0.7} />
    </instancedMesh>
  )
}

interface ChipProps {
  def: ChipDef
  engine: BoardEngine
  base: ChipBase
  phase: ChipPhase
  label: ChipLabel
  selected: boolean
  showLabel: boolean
  onSelect: (id: string) => void
}

const Chip = memo(function Chip({
  def,
  engine,
  base,
  phase,
  label,
  selected,
  showLabel,
  onSelect,
}: ChipProps) {
  const body = useRef<THREE.MeshStandardMaterial>(null)
  const glow = useRef<THREE.MeshBasicMaterial>(null)
  const led = useRef<THREE.MeshBasicMaterial>(null)
  const hover = useRef(false)
  const baseLed = useMemo(() => new THREE.Color(base.led), [base.led])

  useFrame(() => {
    const v = engine.visual(def.id, performance.now())
    const tone = TONE[v.phase]
    const lift = hover.current ? 0.12 : 0
    if (body.current) {
      body.current.emissive.copy(tone)
      body.current.emissiveIntensity = v.glow * 0.85 + lift
      body.current.color.set(C.chip).multiplyScalar(0.55 + 0.45 * base.body)
    }
    if (glow.current) {
      glow.current.color.copy(tone)
      glow.current.opacity = v.glow * 0.8
    }
    if (led.current) {
      if (v.phase === 'idle') led.current.color.copy(baseLed)
      else led.current.color.copy(tone)
    }
  })

  const y = PLATE_TOP + def.h / 2
  const compact = def.kind === 'provider' || def.kind === 'store'
  return (
    <group position={[def.x, 0, def.z]}>
      <group
        onClick={(e) => {
          e.stopPropagation()
          onSelect(def.id)
        }}
        onPointerOver={(e) => {
          e.stopPropagation()
          hover.current = true
          document.body.style.cursor = 'pointer'
        }}
        onPointerOut={() => {
          hover.current = false
          document.body.style.cursor = ''
        }}
      >
        <mesh position={[0, y, 0]}>
          <boxGeometry args={[def.w, def.h, def.d]} />
          <meshStandardMaterial ref={body} color={C.chip} roughness={0.55} metalness={0.35} />
          <Edges color={selected ? C.accentSoft : '#2c4d49'} />
        </mesh>
        <group position={[0, PLATE_TOP + def.h / 2, 0]}>
          <Pins def={def} />
        </group>
        {/* status LED, top-left corner */}
        <mesh position={[-def.w / 2 + 0.28, PLATE_TOP + def.h + 0.03, def.d / 2 - 0.28]}>
          <boxGeometry args={[0.2, 0.06, 0.2]} />
          <meshBasicMaterial ref={led} color={base.led} toneMapped={false} />
        </mesh>
      </group>

      <mesh position={[0, PLATE_TOP + 0.02, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[def.w + 3, def.d + 3]} />
        <meshBasicMaterial
          ref={glow}
          map={halo()}
          transparent
          opacity={0}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
          toneMapped={false}
        />
      </mesh>

      {showLabel && (
        <Html
          // Small chips sit close together (the engine column is 1.85 apart),
          // so a label floating above each one lands on its neighbour's. They
          // are labelled on their own top surface instead.
          position={[0, PLATE_TOP + def.h + (compact ? 0.05 : 0.85), compact ? 0.05 : 0]}
          center
          zIndexRange={[20, 0]}
          style={{ pointerEvents: 'none' }}
        >
          <div className={`b3d-tag is-${phase}${compact ? ' is-compact' : ''}${selected ? ' is-selected' : ''}`}>
            <span>{label.name}</span>
            {label.sub && !compact && <em>{label.sub}</em>}
          </div>
        </Html>
      )}
    </group>
  )
})

// ------------------------------------------------------------------ traces

type GlowLine = { material: THREE.Material & { opacity: number } }

const Trace = memo(function Trace({ def, engine }: { def: TraceDef; engine: BoardEngine }) {
  const glow = useRef<GlowLine | null>(null)
  const pts = useMemo(
    () => def.points.map(([x, z]) => [x, PLATE_TOP + 0.035, z] as [number, number, number]),
    [def],
  )
  useFrame(() => {
    if (glow.current) glow.current.material.opacity = engine.traceGlow(def.id, performance.now())
  })
  const width = def.kind === 'flow' ? 2.2 : 1.6
  return (
    <group>
      <Line points={pts} color={C.copper} lineWidth={width} />
      <Line
        ref={(o: unknown) => {
          glow.current = o as GlowLine | null
        }}
        points={pts}
        color={C.copperLit}
        lineWidth={width + 1.2}
        transparent
        opacity={0}
        depthWrite={false}
        toneMapped={false}
      />
    </group>
  )
})

const POOL = 24

/** Packets riding the copper. A fixed pool, so a busy run allocates nothing. */
function Packets({ engine, enabled }: { engine: BoardEngine; enabled: boolean }) {
  const refs = useRef<(THREE.Mesh | null)[]>([])
  useFrame(() => {
    const list = enabled ? engine.packets(performance.now()) : []
    for (let i = 0; i < POOL; i++) {
      const mesh = refs.current[i]
      if (!mesh) continue
      const p = list[i]
      const path = p ? tracePath(p.trace) : null
      if (!p || !path) {
        mesh.visible = false
        continue
      }
      const [x, z] = pointOnPath(path, ease(p.u))
      mesh.position.set(x, PLATE_TOP + 0.2, z)
      mesh.visible = true
      ;(mesh.material as THREE.MeshBasicMaterial).color.set(p.fail ? '#d05a5a' : '#dffaf5')
    }
  })
  return (
    <group>
      {Array.from({ length: POOL }, (_, i) => (
        <mesh
          key={i}
          ref={(m) => {
            refs.current[i] = m
          }}
          visible={false}
        >
          <sphereGeometry args={[0.17, 12, 12]} />
          <meshBasicMaterial color="#dffaf5" toneMapped={false} />
        </mesh>
      ))}
    </group>
  )
}

// ------------------------------------------------------------------ camera

interface ControlsLike {
  target: THREE.Vector3
  update: () => void
  addEventListener: (type: 'start', fn: () => void) => void
  removeEventListener: (type: 'start', fn: () => void) => void
}

function CameraRig({ goal, reduced }: { goal: CameraGoal; reduced: boolean }) {
  const camera = useThree((s) => s.camera)
  const size = useThree((s) => s.size)
  const controls = useThree((s) => s.controls) as unknown as ControlsLike | null
  const anim = useRef<{
    t0: number
    fromP: THREE.Vector3
    toP: THREE.Vector3
    fromT: THREE.Vector3
    toT: THREE.Vector3
  } | null>(null)
  // The goal this rig has already begun. Starting from inside the frame loop
  // (rather than an effect keyed on `controls`) is deliberate: the controls
  // object appears after mount, and an effect that misses that moment leaves
  // the first goal - including the narrow-window fit - silently unapplied.
  const begun = useRef(-1)

  useEffect(() => {
    if (!controls) return
    // Grabbing the board cancels a flight in progress.
    const cancel = () => {
      anim.current = null
    }
    controls.addEventListener('start', cancel)
    return () => controls.removeEventListener('start', cancel)
  }, [controls])

  useFrame(() => {
    if (!controls) return

    if (begun.current !== goal.nonce) {
      begun.current = goal.nonce
      // A narrow canvas has to stand further back to keep the whole board in
      // frame: scale the offset from the target by how far short of 16:9 it is.
      const fit = Math.min(3.4, Math.max(1, 1.8 / (size.width / Math.max(size.height, 1))))
      const target = new THREE.Vector3(...goal.target)
      const to = new THREE.Vector3(...goal.pos).sub(target).multiplyScalar(fit).add(target)
      if (reduced) {
        camera.position.copy(to)
        controls.target.copy(target)
        controls.update()
      } else {
        anim.current = {
          t0: performance.now(),
          fromP: camera.position.clone(),
          toP: to,
          fromT: controls.target.clone(),
          toT: target,
        }
      }
    }

    const a = anim.current
    if (!a) return
    const u = Math.min(1, (performance.now() - a.t0) / 800)
    const k = ease(u)
    camera.position.lerpVectors(a.fromP, a.toP, k)
    controls.target.lerpVectors(a.fromT, a.toT, k)
    controls.update()
    if (u >= 1) anim.current = null
  })
  return null
}

// ------------------------------------------------------------------- canvas

export interface BoardCanvasProps {
  engine: BoardEngine
  snap: EngineSnapshot
  base: Record<string, ChipBase>
  labels: Record<string, ChipLabel>
  captions: { id: string; x: number; z: number; text: string }[]
  selected: string | null
  onSelect: (id: string | null) => void
  goal: CameraGoal
  showLabels: boolean
  reduced: boolean
  /** Blueprint layer, rendered inside the same scene. */
  children?: ReactNode
}

export function BoardCanvas({
  engine,
  snap,
  base,
  labels,
  captions,
  selected,
  onSelect,
  goal,
  showLabels,
  reduced,
  children,
}: BoardCanvasProps) {
  return (
    <Canvas
      className="b3d__canvas"
      dpr={[1, 1.75]}
      camera={{ fov: 38, near: 0.1, far: 300, position: [...PRESETS.iso.pos] }}
      gl={{ antialias: true, alpha: false, toneMapping: THREE.NoToneMapping }}
      onPointerMissed={() => onSelect(null)}
      aria-hidden
    >
      <color attach="background" args={[C.bg]} />
      <fog attach="fog" args={[C.bg, 70, 210]} />
      <ambientLight intensity={0.6} />
      <directionalLight position={[-8, 14, 9]} intensity={1.1} />
      <directionalLight position={[10, 6, -8]} intensity={0.25} color="#57d3c4" />

      <OrbitControls
        makeDefault
        enableDamping
        dampingFactor={0.08}
        minDistance={7}
        maxDistance={120}
        maxPolarAngle={1.45}
        screenSpacePanning={false}
      />
      <CameraRig goal={goal} reduced={reduced} />

      <Plate />
      {TRACES.map((t) => (
        <Trace key={t.id} def={t} engine={engine} />
      ))}
      {CHIPS.map((c) => (
        <Chip
          key={c.id}
          def={c}
          engine={engine}
          base={base[c.id] ?? { led: C.off, body: 0.6 }}
          phase={snap.phases[c.id] ?? 'idle'}
          label={labels[c.id] ?? { name: c.id, sub: '' }}
          selected={selected === c.id}
          showLabel={showLabels}
          onSelect={onSelect}
        />
      ))}
      <Packets engine={engine} enabled={!reduced} />

      {captions.map((c) => (
        <Html
          key={c.id}
          position={[c.x, PLATE_TOP + 0.05, c.z]}
          center
          zIndexRange={[5, 0]}
          style={{ pointerEvents: 'none' }}
        >
          <span className="b3d-cap">{c.text}</span>
        </Html>
      ))}

      {children}
    </Canvas>
  )
}

