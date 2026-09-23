import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { ContactShadows, Html, OrbitControls } from '@react-three/drei'
import * as THREE from 'three'
import { memo, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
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
import { Floor, PostFX, Pump, StaticShadows, StudioLight } from './boardFx'
import { CopperTraces, Leads, Package, Passives, Plate, TraceGlow } from './boardParts'

/**
 * The 3D board. Everything that moves is driven from `engine` inside
 * `useFrame`, by mutating materials directly: React re-renders only when a
 * chip's label or selection changes, never per frame. MAP-3D-002: detailed
 * procedural parts (boardParts), studio light + bloom that only catches what
 * the engine lit (boardFx), and on-demand rendering — an idle board draws
 * nothing.
 *
 * Colours mirror ui/src/design/tokens.css (--sai-accent, --sai-sem-*). three.js
 * cannot read CSS variables, so they are repeated here; keep them in step.
 */

const C = {
  bg: '#070a0b',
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

/** Camera lens. A long lens from further back flattens the perspective into
 *  the calm, near-isometric "diorama" read; presets are placed to match. */
export const FOV = 26

export const PRESETS = {
  iso: { pos: [0, 29.5, 38], target: [0, 0, 0.8] },
  top: { pos: [0, 54, 0.01], target: [0, 0, 0] },
  side: { pos: [0, 9, 54], target: [0, 0, 0] },
  layers: { pos: [0, 37, 44], target: [0, 4, 0] },
} as const satisfies Record<string, Omit<CameraGoal, 'nonce'>>

const ease = (u: number) => (u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2)

// ------------------------------------------------------------------- chips

interface ChipProps {
  def: ChipDef
  engine: BoardEngine
  base: ChipBase
  phase: ChipPhase
  label: ChipLabel
  selected: boolean
  showLabel: boolean
  /** Live overlay on: the engine may light this chip. Off: structure only. */
  live: boolean
  onSelect: (id: string) => void
}

const IDLE_VISUAL = { phase: 'idle' as ChipPhase, glow: 0 }

const LED_OFF = new THREE.Color(C.off)
/** Core brightness per phase. Red/amber are kept lower: pushed as hard as
 *  teal, ACES tone mapping washes them out to pink/cream. */
const CORE_GAIN: Record<ChipPhase, number> = { idle: 0, active: 3.2, done: 3.2, failed: 1.3, degraded: 1.5 }

const Chip = memo(function Chip({
  def,
  engine,
  base,
  phase,
  label,
  selected,
  showLabel,
  live,
  onSelect,
}: ChipProps) {
  const core = useRef<THREE.MeshStandardMaterial | null>(null)
  const led = useRef<THREE.MeshStandardMaterial | null>(null)
  const [hovered, setHovered] = useState(false)
  // On a phone-width canvas 23 labels bury the board; the stage list
  // beside it already names every step.
  const roomy = useThree((s) => s.size.width >= 560)
  const baseLed = useMemo(() => new THREE.Color(base.led), [base.led])

  useFrame(() => {
    const v = live ? engine.visual(def.id, performance.now()) : IDLE_VISUAL
    if (core.current) {
      // The glass core is the only chip surface the engine lights. Above
      // ~0.35 glow it crosses 1.0 and the bloom pass picks it up; hover
      // only ever adds a faint, sub-bloom tint.
      core.current.emissive.copy(v.phase === 'idle' ? TONE.active : TONE[v.phase])
      core.current.emissiveIntensity = v.phase === 'idle' ? (hovered ? 0.12 : 0) : v.glow * CORE_GAIN[v.phase]
    }
    if (led.current) {
      const off = v.phase === 'idle' && baseLed.equals(LED_OFF)
      led.current.emissive.copy(v.phase === 'idle' ? baseLed : TONE[v.phase])
      led.current.emissiveIntensity = off ? 0.25 : 1.8 * (0.55 + 0.45 * base.body)
    }
  })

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
          setHovered(true)
          document.body.style.cursor = 'pointer'
        }}
        onPointerOut={() => {
          setHovered(false)
          document.body.style.cursor = ''
        }}
      >
        <Package def={def} coreRef={core} ledRef={led} />
      </group>

      {/* Hover: a dim frame says "this is a module you can open". */}
      {(selected || hovered) && <SelectFrame def={def} dim={!selected} />}

      {showLabel && roomy && (
        <Html
          // Screen-aligned (never skewed onto the board) and hung just in
          // front of the chip on the plate, like a silkscreen legend.
          position={[0, PLATE_TOP + 0.02, def.d / 2 + (compact ? 0.3 : 0.55)]}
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

/** Selection: accent corner brackets on the plate, just outside the
 *  footprint's own silkscreen brackets. Slightly HDR so it reads as lit. */
function SelectFrame({ def, dim = false }: { def: ChipDef; dim?: boolean }) {
  const geo = useMemo(() => {
    const hx = def.w / 2 + 0.62
    const hz = def.d / 2 + 0.62
    const k = 0.45
    const y = PLATE_TOP + 0.01
    const pos: number[] = []
    for (const [sx, sz] of [
      [-1, -1],
      [1, -1],
      [-1, 1],
      [1, 1],
    ] as const) {
      pos.push(sx * hx, y, sz * hz, sx * (hx - k), y, sz * hz)
      pos.push(sx * hx, y, sz * hz, sx * hx, y, sz * (hz - k))
    }
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
    return g
  }, [def])
  const color = useMemo(() => new THREE.Color(C.accentSoft).multiplyScalar(dim ? 0.5 : 1.6), [dim])
  return (
    <lineSegments geometry={geo} raycast={() => null}>
      <lineBasicMaterial color={color} toneMapped={false} transparent={dim} opacity={dim ? 0.7 : 1} />
    </lineSegments>
  )
}

// ------------------------------------------------------------------ traces

const Trace = memo(function Trace({ def, engine, live }: { def: TraceDef; engine: BoardEngine; live: boolean }) {
  const glow = useRef<THREE.Mesh>(null)
  useFrame(() => {
    const m = glow.current
    if (!m) return
    const o = live ? engine.traceGlow(def.id, performance.now()) : 0
    // Invisible (and so not drawn at all) unless a packet crossed it.
    m.visible = o > 0.004
    ;(m.material as THREE.MeshBasicMaterial).opacity = o
  })
  return <TraceGlow ref={glow} def={def} />
})

const POOL = 24
const TRAIL = 3

/** Packets riding the copper, each with a short fading trail. A fixed pool,
 *  so a busy run allocates nothing. */
function Packets({ engine, enabled }: { engine: BoardEngine; enabled: boolean }) {
  const refs = useRef<(THREE.Group | null)[]>([])
  const ok = useMemo(() => new THREE.Color('#dffaf5').multiplyScalar(4), [])
  const bad = useMemo(() => new THREE.Color('#d05a5a').multiplyScalar(3), [])
  useFrame(() => {
    const list = enabled ? engine.packets(performance.now()) : []
    for (let i = 0; i < POOL; i++) {
      const g = refs.current[i]
      if (!g) continue
      const p = list[i]
      const path = p ? tracePath(p.trace) : null
      g.visible = Boolean(p && path)
      if (!p || !path) continue
      g.children.forEach((child, k) => {
        const [x, z] = pointOnPath(path, ease(Math.max(0, p.u - k * 0.028)))
        child.position.set(x, PLATE_TOP + 0.16, z)
        const m = (child as THREE.Mesh).material as THREE.MeshBasicMaterial
        m.color.copy(p.fail ? bad : ok)
        m.opacity = 1 - k / (TRAIL + 1)
      })
    }
  })
  return (
    <group>
      {Array.from({ length: POOL }, (_, i) => (
        <group
          key={i}
          ref={(g) => {
            refs.current[i] = g
          }}
          visible={false}
        >
          {Array.from({ length: TRAIL + 1 }, (_, k) => (
            <mesh key={k} scale={1 - k * 0.2} raycast={() => null}>
              <sphereGeometry args={[0.13, 14, 14]} />
              <meshBasicMaterial transparent toneMapped={false} depthWrite={false} />
            </mesh>
          ))}
        </group>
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
  const invalidate = useThree((s) => s.invalidate)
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

  // frameloop="demand": a new goal has to ask for the first frame itself.
  useEffect(() => invalidate(), [goal.nonce, controls, invalidate])

  useFrame(() => {
    if (!controls) return

    if (begun.current !== goal.nonce) {
      begun.current = goal.nonce
      // A narrow canvas has to stand further back to keep the whole board in
      // frame: scale the offset from the target by how far short of 16:9 it is.
      const fit = Math.min(3.4, Math.max(1, 1.55 / (size.width / Math.max(size.height, 1))))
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
    else invalidate()
  })
  return null
}

// ------------------------------------------------------------------- canvas

/** Section captions on the plate; like chip labels, left out when narrow. */
function Captions({ captions }: { captions: BoardCanvasProps['captions'] }) {
  const roomy = useThree((s) => s.size.width >= 560)
  if (!roomy) return null
  return captions.map((c) => (
    <Html key={c.id} position={[c.x, PLATE_TOP + 0.05, c.z]} center zIndexRange={[5, 0]} style={{ pointerEvents: 'none' }}>
      <span className="b3d-cap">{c.text}</span>
    </Html>
  ))
}

/** Bloom where there is room for it; a phone-width canvas renders plain. */
function Lens() {
  const wide = useThree((s) => s.size.width >= 700)
  return wide ? <PostFX /> : null
}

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
  /** WORLD-UI-003: live overlay (opt-in). Off = the board is pure structure. */
  live: boolean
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
  live,
  children,
}: BoardCanvasProps) {
  return (
    <Canvas
      className="b3d__canvas"
      frameloop="demand"
      shadows="percentage"
      dpr={[1, 1.75]}
      camera={{ fov: FOV, near: 0.5, far: 400, position: [...PRESETS.iso.pos] }}
      gl={{ antialias: true, alpha: false, toneMapping: THREE.ACESFilmicToneMapping, toneMappingExposure: 1.25 }}
      onPointerMissed={() => onSelect(null)}
      aria-hidden
    >
      <color attach="background" args={[C.bg]} />
      <fog attach="fog" args={[C.bg, 90, 260]} />
      <StudioLight />
      <ambientLight intensity={0.12} />
      <directionalLight
        position={[-9, 18, 11]}
        intensity={1.6}
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-bias={-0.0004}
        shadow-normalBias={0.02}
        shadow-camera-left={-18}
        shadow-camera-right={18}
        shadow-camera-top={11}
        shadow-camera-bottom={-11}
        shadow-camera-near={1}
        shadow-camera-far={60}
      />
      <StaticShadows />
      <Pump engine={engine} enabled={live} />
      <Lens />

      <OrbitControls
        makeDefault
        enableDamping
        dampingFactor={0.08}
        minDistance={12}
        maxDistance={190}
        maxPolarAngle={1.45}
        screenSpacePanning={false}
      />
      <CameraRig goal={goal} reduced={reduced} />

      <Floor y={PLATE_TOP - BOARD.thick - 0.002} />
      <ContactShadows
        position={[0, PLATE_TOP - BOARD.thick - 0.001, 0]}
        scale={[BOARD.w + 8, BOARD.d + 8]}
        resolution={512}
        frames={1}
        far={3}
        blur={2.4}
        opacity={0.75}
        color="#000000"
      />
      <Plate />
      <CopperTraces />
      <Leads />
      <Passives />
      {TRACES.map((t) => (
        <Trace key={t.id} def={t} engine={engine} live={live} />
      ))}
      {CHIPS.map((c) => (
        <Chip
          key={c.id}
          def={c}
          engine={engine}
          base={base[c.id] ?? { led: C.off, body: 0.6 }}
          phase={live ? (snap.phases[c.id] ?? 'idle') : 'idle'}
          label={labels[c.id] ?? { name: c.id, sub: '' }}
          selected={selected === c.id}
          showLabel={showLabels}
          live={live}
          onSelect={onSelect}
        />
      ))}
      <Packets engine={engine} enabled={!reduced && live} />

      <Captions captions={captions} />

      {children}
    </Canvas>
  )
}

