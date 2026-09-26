import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { Environment, Html, Lightformer, Line, OrbitControls } from '@react-three/drei'
import { useEffect, useMemo, useRef, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import * as THREE from 'three'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { PostFX } from '../board3d/boardFx'
import { routeOctilinear } from '../knowledge-universe/scene/circuitGeometry'
import { moduleById } from './moduleRegistry'
import type { RuntimeTrace, TraceStep } from './runtimeTrace'

/**
 * The runtime circuit as a small 3D stage under Sai Core (WORLD-UI-003.1).
 *
 * Sai sits on an arc-reactor platform. A spark of information drops into it;
 * the core and rings light; gold traces draw outward with violet current on
 * them; each module THIS turn actually used is projected onto the board —
 * its footprint traces itself, a chip-package pedestal rises out of it and a
 * hologram of the module lifts off the top. What appears, and in what order
 * (the numbers), comes from the RuntimeTrace (recorded events + job phases).
 * Nothing unused is drawn, nothing is reasoning. The board, its components
 * and the reactor's coils are decoration: never lit, never labelled.
 *
 * Drag to turn the camera, scroll to zoom, double-click to reset.
 * frameloop="demand": frames only while something grows, a step runs or the
 * camera moves.
 */

type V2 = [number, number]

/** Where each module rises, on the board plane (x right, z toward you). */
const SLOTS: Record<string, V2> = {
  read: [-3.9, -2.4],
  // LIVING-004D: research coordinator (mirrors read) and external web search.
  research: [3.9, -2.4],
  search: [0, -3.9],
  request: [-6.9, 0.8],
  context: [-6.3, 3.5],
  personal: [-3.8, 5.3],
  knowledge: [3.8, 5.3],
  model: [6.3, 3.5],
  response: [6.9, 0.8],
  growth: [-4.7, 8.2],
  world: [0, 8.5],
  domain: [4.7, 8.2],
}
// Presentation grouping: sources are shown on the knowledge pedestal,
// conversation/memory on the context pedestal (cardDetail below).

const PED = 1.9
const HALF = PED / 2
/** Reactor housing radius — traces leave from its rim. */
const RING = 2.46
const TARGET: [number, number, number] = [0, 0, 4.1]
const BG = '#030306'

const VIOLET = new THREE.Color('#8f7dff')
const CORE = new THREE.Color('#e4ddff')
const AMBER = new THREE.Color('#ffb45a')
const FAIL = new THREE.Color('#ff6474')

const T_TRACE = 520
const T_RIM = [300, 820] as const
const T_FILL = [640, 1250] as const
const GROW_DONE = 1350

const clamp01 = (v: number) => Math.max(0, Math.min(1, v))
const span = (t: number, [a, b]: readonly [number, number]) => clamp01((t - a) / (b - a))
const ease = (u: number) => 1 - Math.pow(1 - u, 3)
/** Frame delta after an idle gap can be seconds long: never jump. */
const tick = (dt: number) => Math.min(dt, 1 / 30)

// --- shared resources (made once per page, reused by every mount) -----------

function canvasTexture(w: number, h: number, draw: (g: CanvasRenderingContext2D) => void, srgb = true) {
  const c = document.createElement('canvas')
  c.width = w
  c.height = h
  draw(c.getContext('2d')!)
  const tex = new THREE.CanvasTexture(c)
  if (srgb) tex.colorSpace = THREE.SRGBColorSpace
  tex.anisotropy = 4
  return tex
}

let haloTex: THREE.Texture | null = null
const halo = () =>
  (haloTex ??= canvasTexture(64, 64, (g) => {
    const r = g.createRadialGradient(32, 32, 0, 32, 32, 32)
    r.addColorStop(0, 'rgba(255,255,255,1)')
    r.addColorStop(0.3, 'rgba(255,255,255,0.35)')
    r.addColorStop(1, 'rgba(255,255,255,0)')
    g.fillStyle = r
    g.fillRect(0, 0, 64, 64)
  }))

/** alphaMap for light shafts: solid at the bottom, gone at the top. */
let fadeTex: THREE.Texture | null = null
const fadeUp = () =>
  (fadeTex ??= canvasTexture(
    4,
    128,
    (g) => {
      const r = g.createLinearGradient(0, 0, 0, 128)
      r.addColorStop(0, '#000')
      r.addColorStop(1, '#fff')
      g.fillStyle = r
      g.fillRect(0, 0, 4, 128)
    },
    false,
  ))

function makeMaterials() {
  const windings = canvasTexture(8, 64, (g) => {
    for (let y = 0; y < 64; y += 4) {
      g.fillStyle = y % 8 ? '#9a5a2c' : '#e0a066'
      g.fillRect(0, y, 8, 4)
    }
  })
  return {
    housing: new THREE.MeshStandardMaterial({ color: '#2a2742', metalness: 0.92, roughness: 0.3, side: THREE.DoubleSide }),
    deep: new THREE.MeshStandardMaterial({ color: '#100e20', metalness: 0.8, roughness: 0.38 }),
    gold: new THREE.MeshStandardMaterial({ color: '#e3b465', metalness: 1, roughness: 0.24 }),
    copper: new THREE.MeshStandardMaterial({ color: '#ffffff', map: windings, metalness: 1, roughness: 0.33 }),
    obsidian: new THREE.MeshStandardMaterial({ color: '#0a0916', metalness: 0.6, roughness: 0.06 }),
    chip: new THREE.MeshStandardMaterial({ color: '#15131f', metalness: 0.25, roughness: 0.48 }),
    ceramic: new THREE.MeshStandardMaterial({ color: '#4a3d5a', metalness: 0.1, roughness: 0.55 }),
    alu: new THREE.MeshStandardMaterial({ color: '#a7a4c0', metalness: 1, roughness: 0.3 }),
    dome: new THREE.MeshStandardMaterial({ color: '#d8d0ff', metalness: 1, roughness: 0.04, transparent: true, opacity: 0.12, depthWrite: false }),
  }
}
let mats: ReturnType<typeof makeMaterials> | null = null
const M = () => (mats ??= makeMaterials())

function roundedRect(w: number, r: number): THREE.Shape {
  const h = w / 2
  const s = new THREE.Shape()
  s.moveTo(-h + r, -h)
  s.lineTo(h - r, -h)
  s.quadraticCurveTo(h, -h, h, -h + r)
  s.lineTo(h, h - r)
  s.quadraticCurveTo(h, h, h - r, h)
  s.lineTo(-h + r, h)
  s.quadraticCurveTo(-h, h, -h, h - r)
  s.lineTo(-h, -h + r)
  s.quadraticCurveTo(-h, -h, -h + r, -h)
  return s
}

/** A machined slab: rounded square, bevelled, bottom at y = 0. */
function slab(w: number, r: number, depth: number, bevel: number) {
  const g = new THREE.ExtrudeGeometry(roundedRect(w - 2 * bevel, r), {
    depth,
    bevelEnabled: true,
    bevelThickness: bevel,
    bevelSize: bevel,
    bevelSegments: 3,
    curveSegments: 8,
  })
  g.rotateX(-Math.PI / 2)
  g.translate(0, bevel, 0)
  return g
}

/** Copies of one box, placed around a ring, merged into one geometry. */
function ringOf(n: number, radius: number, y: number, box: [number, number, number], offset = 0) {
  const parts: THREE.BufferGeometry[] = []
  for (let i = 0; i < n; i++) {
    const a = offset + (i / n) * Math.PI * 2
    const b = new THREE.BoxGeometry(...box)
    b.rotateY(Math.PI / 2 - a)
    b.translate(radius * Math.cos(a), y, radius * Math.sin(a))
    parts.push(b)
  }
  return mergeGeometries(parts)!
}

function makeGeometries() {
  // Reactor housing, lathed: outer lip -> coil trench -> inner collar -> core
  // cavity. Listed outside-in so the lathe's normals face up.
  const profile: V2[] = [
    [2.46, 0], [2.44, 0.2], [2.38, 0.28], [2.1, 0.3], [2.04, 0.26], [1.98, 0.13],
    [1.3, 0.13], [1.26, 0.24], [1.2, 0.3], [0.66, 0.3], [0.6, 0.24], [0.58, 0],
  ]
  const pins: THREE.BufferGeometry[] = []
  for (let side = 0; side < 4; side++)
    for (let i = 0; i < 6; i++) {
      const b = new THREE.BoxGeometry(0.08, 0.035, 0.24)
      b.translate(-PED * 0.33 + (i * PED * 0.66) / 5, 0.03, HALF + 0.06)
      b.rotateY((side * Math.PI) / 2)
      pins.push(b)
    }
  const inset = new THREE.ShapeGeometry(roundedRect(PED * 0.62, 0.08), 6)
  inset.rotateX(-Math.PI / 2)
  const ribbon = new THREE.BoxGeometry(1, 0.03, 0.13)
  ribbon.translate(0.5, 0, 0)
  const diamond = new THREE.BoxGeometry(0.26, 0.06, 0.26)
  diamond.rotateY(Math.PI / 4)
  const arcs = mergeGeometries(
    [0, 1, 2].map((i) =>
      new THREE.TorusGeometry(2.24, 0.022, 8, 64, 1.75)
        .rotateZ((i * Math.PI * 2) / 3)
        .rotateX(Math.PI / 2),
    ),
  )!
  return {
    housing: new THREE.LatheGeometry(profile.map(([x, y]) => new THREE.Vector2(x, y)), 128),
    coils: ringOf(12, 1.64, 0.23, [0.5, 0.2, 0.58], Math.PI / 12),
    bolts: ringOf(12, 1.64, 0.17, [0.08, 0.1, 0.08]),
    ticks: ringOf(72, 2.24, 0.305, [0.018, 0.012, 0.16]),
    spokes: ringOf(6, 0.31, 0.25, [0.05, 0.05, 0.36]),
    arcs,
    base: slab(PED, 0.16, 0.16, 0.04),
    tier: slab(PED * 0.79, 0.12, 0.08, 0.025),
    inset,
    pins: mergeGeometries(pins)!,
    ribbon,
    diamond,
    viaRing: new THREE.TorusGeometry(0.1, 0.024, 8, 24).rotateX(Math.PI / 2),
    disc: new THREE.CircleGeometry(1, 32).rotateX(-Math.PI / 2),
    cone: new THREE.CylinderGeometry(0.66, 0.3, 1.1, 40, 1, true),
    column: new THREE.CylinderGeometry(0.36, 0.52, 9, 40, 1, true),
    unit: new THREE.BoxGeometry(1, 1, 1),
    can: new THREE.CylinderGeometry(1, 1, 1, 20),
  }
}
let geos: ReturnType<typeof makeGeometries> | null = null
const G = () => (geos ??= makeGeometries())

// --- routing ------------------------------------------------------------------

function lengthOf(pts: THREE.Vector3[]): number {
  let l = 0
  for (let i = 1; i < pts.length; i++) l += pts[i].distanceTo(pts[i - 1])
  return l
}

function pointAt(pts: THREE.Vector3[], u: number, out: THREE.Vector3): THREE.Vector3 {
  let walk = u * lengthOf(pts)
  for (let i = 1; i < pts.length; i++) {
    const seg = pts[i].distanceTo(pts[i - 1])
    if (walk <= seg || i === pts.length - 1) return out.lerpVectors(pts[i - 1], pts[i], seg ? clamp01(walk / seg) : 1)
    walk -= seg
  }
  return out.copy(pts[pts.length - 1])
}

type Lane = 'answer' | 'background'
const laneOf = (module: string): Lane => (moduleById.get(module)?.runtime === 'background' ? 'background' : 'answer')

/** Reactor rim -> the pedestal edge facing it, octilinear. */
function route(to: V2, lane: Lane): THREE.Vector3[] {
  const y = 0.012
  if (lane === 'background') {
    // one trunk straight down from the reactor, then out to the pedestal
    const bus = 6.75
    const pts: V2[] = [[0, RING], [0, bus], [to[0], bus], [to[0], to[1] - HALF]]
    return pts.filter((p, i) => i === 0 || p[0] !== pts[i - 1][0] || p[1] !== pts[i - 1][1]).map(([x, z]) => new THREE.Vector3(x, y, z))
  }
  const side = Math.sign(to[0]) || 1
  const a = Math.atan2(to[1], to[0])
  const start: V2 = [RING * Math.cos(a), RING * Math.sin(a)]
  const end: V2 = [to[0] - side * HALF, to[1]]
  return routeOctilinear(start, end, y).map(([x, yy, z]) => new THREE.Vector3(x, yy, z))
}

interface Seg {
  a: THREE.Vector3
  len: number
  /** distance along the route where this segment starts */
  s0: number
  angle: number
}

function segmentsOf(pts: THREE.Vector3[]): Seg[] {
  const out: Seg[] = []
  let s0 = 0
  for (let i = 1; i < pts.length; i++) {
    const dx = pts[i].x - pts[i - 1].x
    const dz = pts[i].z - pts[i - 1].z
    const len = Math.hypot(dx, dz)
    if (len < 1e-4) continue
    out.push({ a: pts[i - 1], len, s0, angle: Math.atan2(-dz, dx) })
    s0 += len
  }
  return out
}

// ---------------------------------------------------------------------------

export default function RuntimeCircuit3D({
  trace,
  replay,
  openedAt,
  reduced,
  onInteract,
}: {
  trace: RuntimeTrace | null
  /** Re-grow the whole recorded path in order instead of as events arrive. */
  replay: boolean
  /** Changes on every replay request, so the same turn can be replayed again. */
  openedAt?: number
  reduced: boolean
  /** The viewer handled the stage (drag / zoom): keep it open. */
  onInteract?: () => void
}) {
  return (
    <Canvas
      className="sai-rc3__canvas"
      frameloop="demand"
      dpr={[1, 1.75]}
      camera={{ fov: 30, near: 0.5, far: 90, position: [0, 9.4, 16.6] }}
      gl={{ antialias: false, powerPreference: 'high-performance' }}
      onPointerDown={onInteract}
      onWheel={onInteract}
      aria-hidden
    >
      <color attach="background" args={[BG]} />
      <fog attach="fog" args={[BG, 20, 40]} />
      <Studio />
      <directionalLight position={[-6, 12, 9]} intensity={1.1} color="#e4dcff" />
      <Stage trace={trace} replay={replay} openedAt={openedAt} reduced={reduced} />
      <Controls />
      <PostFX />
    </Canvas>
  )
}

/** Procedural studio: a soft top box, a violet strip left, a warm strip
 *  right — something for the metal to reflect, no HDRI download. */
function Studio() {
  return (
    <Environment resolution={128} frames={1} environmentIntensity={0.85}>
      <Lightformer form="rect" intensity={2.4} position={[0, 10, 2]} rotation-x={Math.PI / 2} scale={[18, 10, 1]} />
      <Lightformer form="rect" intensity={2.2} color="#9d8cff" position={[-12, 4, 6]} rotation-y={Math.PI / 2} scale={[12, 2.5, 1]} />
      <Lightformer form="rect" intensity={1.6} color="#ffc27a" position={[12, 4, 8]} rotation-y={-Math.PI / 2} scale={[12, 2.5, 1]} />
      <Lightformer form="rect" intensity={1.1} position={[0, 4, 18]} scale={[20, 2.5, 1]} />
    </Environment>
  )
}

/** Drag to turn, scroll to zoom (within limits); double-click resets. */
function Controls() {
  const controls = useThree((s) => s.controls) as unknown as { saveState(): void; reset(): void } | null
  const gl = useThree((s) => s.gl)
  useEffect(() => {
    if (!controls) return
    controls.saveState()
    const el = gl.domElement
    const reset = () => controls.reset()
    el.addEventListener('dblclick', reset)
    return () => el.removeEventListener('dblclick', reset)
  }, [controls, gl])
  return (
    <OrbitControls
      makeDefault
      target={TARGET}
      enablePan={false}
      enableDamping
      dampingFactor={0.08}
      rotateSpeed={0.55}
      zoomSpeed={0.6}
      minDistance={12}
      maxDistance={27}
      minPolarAngle={0.3}
      maxPolarAngle={1.2}
      minAzimuthAngle={-1.05}
      maxAzimuthAngle={1.05}
    />
  )
}

interface Growth {
  /** When each visible node started growing (performance.now ms). */
  at: Map<string, number>
  turnAt: number
}

function Stage({ trace, replay, openedAt, reduced }: { trace: RuntimeTrace | null; replay: boolean; openedAt?: number; reduced: boolean }) {
  const invalidate = useThree((s) => s.invalidate)
  // turnAt is stamped by the effect below on mount and on every new turn.
  const growth = useRef<Growth>({ at: new Map(), turnAt: 0 })

  const steps = useMemo(() => trace?.steps ?? [], [trace])
  const cards = useMemo(() => steps.filter((s) => SLOTS[s.module]), [steps])
  const runId = trace?.runId ?? null

  // New turn (or a replay): start growing from the reactor again.
  useEffect(() => {
    growth.current = { at: new Map(), turnAt: performance.now() }
    invalidate()
  }, [runId, replay, openedAt, invalidate])

  // Stamp each node the first time it is seen: live -> now; replay -> staggered.
  useEffect(() => {
    const g = growth.current
    const now = performance.now()
    let k = 0
    for (const c of cards) {
      if (g.at.has(c.module)) continue
      g.at.set(c.module, replay ? g.turnAt + 700 + k * 380 : Math.max(now, g.turnAt + 700))
      k++
    }
    invalidate()
  }, [cards, replay, invalidate])

  const running = steps.some((s) => s.status === 'active')
  useFrame(({ camera, size }) => {
    // Narrower column (e.g. a thread sheet open beside it): pull back so both
    // wings stay on the stage instead of being cropped.
    const zoom = Math.min(1, size.width / Math.max(1, size.height) / 2.5)
    if (camera.zoom !== zoom) {
      camera.zoom = zoom
      camera.updateProjectionMatrix()
    }
    if (reduced) return
    const now = performance.now()
    const g = growth.current
    const growing = now - g.turnAt < 1400 || [...g.at.values()].some((t) => now - t < GROW_DONE)
    if (growing || running) invalidate()
  })

  const cap = steps.find((s) => s.module === 'capability')?.detail
  return (
    <group>
      <Board />
      <Spark growth={growth} reduced={reduced} />
      <ArcReactor growth={growth} reduced={reduced} lit={Boolean(trace)} capability={cap} />
      {cards.map((s, i) => (
        <Branch key={s.module} step={s} index={i + 1} trace={trace!} growth={growth} reduced={reduced} />
      ))}
    </group>
  )
}

// --- the board ----------------------------------------------------------------

/** mulberry32 — the ambient board is the same on every visit. */
function rng(seed: number) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const BOARD = { w: 38, d: 24, cz: 3 }

function distToSeg(x: number, z: number, a: THREE.Vector3, b: THREE.Vector3) {
  const dx = b.x - a.x
  const dz = b.z - a.z
  const u = clamp01(((x - a.x) * dx + (z - a.z) * dz) / (dx * dx + dz * dz || 1))
  return Math.hypot(x - (a.x + u * dx), z - (a.z + u * dz))
}

/** Keep decoration off the reactor, the pedestals, their labels and every
 *  trace a module could ever use. */
function isFree(x: number, z: number, r: number, routes: THREE.Vector3[][]): boolean {
  if (Math.hypot(x, z) < RING + 0.7 + r) return false
  for (const [sx, sz] of Object.values(SLOTS)) {
    if (Math.abs(x - sx) < HALF + 0.5 + r && Math.abs(z - sz) < HALF + 0.5 + r) return false
    const side = Math.sign(sx) || 1
    const l0 = sx + side * HALF
    const l1 = sx + side * (HALF + 3.8)
    if (x > Math.min(l0, l1) - r && x < Math.max(l0, l1) + r && Math.abs(z - sz) < 0.8 + r) return false
  }
  for (const pts of routes) for (let i = 1; i < pts.length; i++) if (distToSeg(x, z, pts[i - 1], pts[i]) < 0.32 + r) return false
  return true
}

let boardTex: { map: THREE.Texture; metal: THREE.Texture } | null = null
/** The substrate: dark laminate with an inner layer of gold hair traces,
 *  pads and silkscreen. Drawn twice from one seed — colour, and a metalness
 *  map so only the copper reflects. */
function boardTextures() {
  if (boardTex) return boardTex
  const W = 2048
  const H = Math.round((W * BOARD.d) / BOARD.w)
  const draw = (g: CanvasRenderingContext2D, metal: boolean) => {
    const rand = rng(0x5a1c0de)
    g.fillStyle = metal ? '#000' : '#0b0a17'
    g.fillRect(0, 0, W, H)
    if (!metal) {
      const r = g.createRadialGradient(W / 2, H * 0.3, 0, W / 2, H * 0.3, W * 0.45)
      r.addColorStop(0, 'rgba(70,58,150,0.22)')
      r.addColorStop(1, 'rgba(70,58,150,0)')
      g.fillStyle = r
      g.fillRect(0, 0, W, H)
    }
    const copper = metal ? '#fff' : '#5a4828'
    const pad = metal ? '#fff' : '#7a6236'
    const dirs: V2[] = [[1, 0], [0, 1], [-1, 0], [0, -1], [0.7071, 0.7071], [-0.7071, 0.7071], [0.7071, -0.7071], [-0.7071, -0.7071]]
    // buses of parallel traces
    g.lineWidth = 2.2
    for (let b = 0; b < 46; b++) {
      const n = 3 + Math.floor(rand() * 5)
      const x = rand() * W
      const y = rand() * H
      let d = dirs[Math.floor(rand() * 4)]
      const turns: { d: V2; l: number }[] = []
      for (let k = 0; k < 3; k++) {
        turns.push({ d, l: 30 + rand() * 170 })
        d = rand() < 0.5 ? dirs[4 + Math.floor(rand() * 4)] : dirs[Math.floor(rand() * 4)]
      }
      for (let i = 0; i < n; i++) {
        const off = i * 8
        let px = x + (turns[0].d[1] ? off : 0)
        let py = y + (turns[0].d[0] ? off : 0)
        g.strokeStyle = copper
        g.beginPath()
        g.moveTo(px, py)
        for (const t of turns) {
          px += t.d[0] * t.l
          py += t.d[1] * t.l
          g.lineTo(px, py)
        }
        g.stroke()
        g.fillStyle = pad
        g.beginPath()
        g.arc(px, py, 3.2, 0, Math.PI * 2)
        g.fill()
      }
    }
    // single traces with pads
    g.lineWidth = 1.6
    for (let i = 0; i < 260; i++) {
      let x = rand() * W
      let y = rand() * H
      g.strokeStyle = copper
      g.beginPath()
      g.moveTo(x, y)
      const segs = 2 + Math.floor(rand() * 3)
      for (let k = 0; k < segs; k++) {
        const d = dirs[Math.floor(rand() * (rand() < 0.7 ? 4 : 8))]
        const l = 16 + rand() * 90
        x += d[0] * l
        y += d[1] * l
        g.lineTo(x, y)
      }
      g.stroke()
      g.fillStyle = pad
      g.beginPath()
      g.arc(x, y, 2.6, 0, Math.PI * 2)
      g.fill()
    }
    // vias
    for (let i = 0; i < 220; i++) {
      const x = rand() * W
      const y = rand() * H
      g.fillStyle = pad
      g.beginPath()
      g.arc(x, y, 3.4, 0, Math.PI * 2)
      g.fill()
      g.fillStyle = metal ? '#000' : '#05040b'
      g.beginPath()
      g.arc(x, y, 1.4, 0, Math.PI * 2)
      g.fill()
    }
    // silkscreen footprints and a faint dot grid (colour only)
    if (!metal) {
      g.lineWidth = 1
      g.strokeStyle = 'rgba(120,108,200,0.28)'
      for (let i = 0; i < 90; i++) g.strokeRect(rand() * W, rand() * H, 14 + rand() * 60, 10 + rand() * 40)
      g.fillStyle = 'rgba(157,146,255,0.12)'
      for (let x = 10; x < W; x += 24) for (let y = 10; y < H; y += 24) g.fillRect(x, y, 1.5, 1.5)
    }
    // dissolve every edge into the page (the far one most)
    const edge = (x0: number, y0: number, x1: number, y1: number) => {
      const r = g.createLinearGradient(x0, y0, x1, y1)
      r.addColorStop(0, metal ? 'rgba(0,0,0,1)' : 'rgba(3,3,6,1)')
      r.addColorStop(1, metal ? 'rgba(0,0,0,0)' : 'rgba(3,3,6,0)')
      g.fillStyle = r
      g.fillRect(0, 0, W, H)
    }
    edge(0, 0, 0, H * 0.32)
    edge(0, H, 0, H * 0.82)
    edge(0, 0, W * 0.16, 0)
    edge(W, 0, W * 0.84, 0)
  }
  boardTex = {
    map: canvasTexture(W, H, (g) => draw(g, false)),
    metal: canvasTexture(W, H, (g) => draw(g, true), false),
  }
  return boardTex
}

/** Instanced ICs (with gold leads), passives and a few capacitors. */
function boardParts() {
  const routes = Object.entries(SLOTS).map(([id, s]) => route(s, laneOf(id)))
  const rand = rng(0xb0a2d)
  const Y = new THREE.Vector3(0, 1, 0)
  const at = (x: number, y: number, z: number, sx: number, sy: number, sz: number, rot = 0) =>
    new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), new THREE.Quaternion().setFromAxisAngle(Y, rot), new THREE.Vector3(sx, sy, sz))
  const ics: THREE.Matrix4[] = []
  const leads: THREE.Matrix4[] = []
  const bodies: THREE.Matrix4[] = []
  const caps: THREE.Matrix4[] = []
  const cans: THREE.Matrix4[] = []
  const rx = () => (rand() - 0.5) * 34
  const rz = () => -8 + rand() * 21
  for (let tries = 0; tries < 900 && ics.length < 30; tries++) {
    const x = rx()
    const z = rz()
    const w = 0.6 + rand() * 0.9
    const d = 0.45 + rand() * 0.55
    const rot = rand() < 0.5 ? 0 : Math.PI / 2
    if (!isFree(x, z, Math.max(w, d) / 2 + 0.15, routes)) continue
    ics.push(at(x, 0.06, z, w, 0.1, d, rot))
    const c = Math.cos(rot)
    const sn = Math.sin(rot)
    const n = Math.max(3, Math.floor(w / 0.17))
    for (let i = 0; i < n; i++) {
      const lx = -w / 2 + ((i + 0.5) * w) / n
      for (const s of [-1, 1]) {
        const lz = s * (d / 2 + 0.05)
        leads.push(at(x + lx * c + lz * sn, 0.02, z - lx * sn + lz * c, 0.05, 0.025, 0.12, rot))
      }
    }
  }
  for (let tries = 0; tries < 1400 && bodies.length < 150; tries++) {
    const x = rx()
    const z = rz()
    if (!isFree(x, z, 0.14, routes)) continue
    const rot = rand() < 0.5 ? 0 : Math.PI / 2
    const c = Math.cos(rot)
    const sn = Math.sin(rot)
    bodies.push(at(x, 0.035, z, 0.14, 0.07, 0.09, rot))
    for (const s of [-1, 1]) caps.push(at(x + s * 0.09 * c, 0.035, z - s * 0.09 * sn, 0.04, 0.072, 0.092, rot))
  }
  for (let tries = 0; tries < 600 && cans.length < 10; tries++) {
    const x = rx()
    const z = rz()
    const r = 0.16 + rand() * 0.08
    if (!isFree(x, z, r + 0.1, routes)) continue
    cans.push(at(x, 0.16, z, r, 0.32, r))
  }
  return { ics, leads, bodies, caps, cans }
}

function instanced(geometry: THREE.BufferGeometry, material: THREE.Material, matrices: THREE.Matrix4[]) {
  const im = new THREE.InstancedMesh(geometry, material, matrices.length)
  matrices.forEach((m, i) => im.setMatrixAt(i, m))
  im.instanceMatrix.needsUpdate = true
  return im
}

let parts: ReturnType<typeof boardParts> | null = null
function Board() {
  const { map, metal } = boardTextures()
  const meshes = useMemo(() => {
    parts ??= boardParts()
    const g = G()
    const m = M()
    return [
      instanced(g.unit, m.chip, parts.ics),
      instanced(g.unit, m.gold, parts.leads),
      instanced(g.unit, m.ceramic, parts.bodies),
      instanced(g.unit, m.gold, parts.caps),
      instanced(g.can, m.alu, parts.cans),
    ]
  }, [])
  return (
    <group>
      <mesh rotation-x={-Math.PI / 2} position={[0, 0, BOARD.cz]}>
        <planeGeometry args={[BOARD.w, BOARD.d]} />
        <meshStandardMaterial map={map} metalnessMap={metal} metalness={1} roughness={0.42} />
      </mesh>
      {meshes.map((im, i) => (
        <primitive key={i} object={im} />
      ))}
    </group>
  )
}

/** Information dropping from Sai Core (the orb above) into the reactor. */
function Spark({ growth, reduced }: { growth: RefObject<Growth>; reduced: boolean }) {
  const spark = useRef<THREE.Group>(null)
  useFrame(() => {
    const t = reduced ? 1e9 : performance.now() - growth.current.turnAt
    const p = ease(clamp01(t / 600))
    if (spark.current) {
      spark.current.visible = p < 1
      spark.current.position.set(0, 9 - 8.7 * p, 0)
    }
  })
  return (
    <group ref={spark} visible={false}>
      <mesh>
        <sphereGeometry args={[0.1, 16, 16]} />
        <meshBasicMaterial color={CORE.clone().multiplyScalar(6)} />
      </mesh>
      <sprite scale={1.4}>
        <spriteMaterial map={halo()} color={VIOLET} transparent opacity={0.9} blending={THREE.AdditiveBlending} depthWrite={false} />
      </sprite>
    </group>
  )
}

// --- the reactor ----------------------------------------------------------------

function ArcReactor({
  growth,
  reduced,
  lit,
  capability,
}: {
  growth: RefObject<Growth>
  reduced: boolean
  lit: boolean
  capability?: string
}) {
  const g = G()
  const m = M()
  const core = useRef<THREE.MeshBasicMaterial>(null)
  const inner = useRef<THREE.MeshBasicMaterial>(null)
  const mid = useRef<THREE.MeshBasicMaterial>(null)
  const outer = useRef<THREE.MeshBasicMaterial>(null)
  const arcs = useRef<THREE.Mesh>(null)
  const light = useRef<THREE.PointLight>(null)
  const column = useRef<THREE.MeshBasicMaterial>(null)
  useFrame((_, dt) => {
    const t = reduced ? 1e9 : performance.now() - growth.current.turnAt
    const p = lit ? ease(span(t, [450, 1000])) : 0
    const q = lit ? ease(span(t, [650, 1300])) : 0
    core.current?.color.copy(CORE).multiplyScalar(0.25 + 1.9 * p)
    inner.current?.color.copy(VIOLET).multiplyScalar(0.3 + 1.7 * p)
    mid.current?.color.copy(VIOLET).multiplyScalar(0.15 + 1.1 * q)
    outer.current?.color.copy(AMBER).multiplyScalar(0.15 + 1.4 * q)
    if (light.current) light.current.intensity = 3 + 22 * p
    if (column.current) column.current.opacity = 0.03 + 0.16 * p
    if (arcs.current && !reduced) arcs.current.rotation.y += tick(dt) * 0.35
  })
  return (
    <group>
      <mesh geometry={g.housing} material={m.housing} />
      <mesh geometry={g.coils} material={m.copper} />
      <mesh geometry={g.bolts} material={m.gold} />
      <mesh geometry={g.ticks} material={m.deep} />
      {/* glowing rings: collar (violet), trench edge, outer arcs (amber) */}
      <mesh position-y={0.3} rotation-x={Math.PI / 2}>
        <torusGeometry args={[0.93, 0.05, 16, 96]} />
        <meshBasicMaterial ref={inner} color={VIOLET} />
      </mesh>
      <mesh position-y={0.14} rotation-x={Math.PI / 2}>
        <torusGeometry args={[1.3, 0.018, 8, 128]} />
        <meshBasicMaterial ref={mid} color={VIOLET} />
      </mesh>
      <mesh ref={arcs} geometry={g.arcs} position-y={0.33}>
        <meshBasicMaterial ref={outer} color={AMBER} />
      </mesh>
      {/* the core under a glass dome, gold spokes across it */}
      <mesh position-y={0.2}>
        <cylinderGeometry args={[0.52, 0.52, 0.06, 48]} />
        <meshBasicMaterial ref={core} color={CORE} />
      </mesh>
      <mesh geometry={g.spokes} material={m.gold} />
      <mesh position-y={0.27} material={m.gold}>
        <cylinderGeometry args={[0.13, 0.15, 0.1, 24]} />
      </mesh>
      <mesh position-y={0.22} scale={[1, 0.42, 1]} material={m.dome}>
        <sphereGeometry args={[0.62, 48, 16, 0, Math.PI * 2, 0, Math.PI / 2]} />
      </mesh>
      <pointLight ref={light} position={[0, 1.1, 0]} color="#9a88ff" distance={11} decay={2} intensity={3} />
      {/* the light column up to Sai Core */}
      <mesh geometry={g.column} position-y={4.8}>
        <meshBasicMaterial
          ref={column}
          color={VIOLET.clone().multiplyScalar(1.4)}
          alphaMap={fadeUp()}
          transparent
          opacity={0.04}
          side={THREE.DoubleSide}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
      {capability && (
        <Html position={[-2.05, 0.05, -2.05]} center zIndexRange={[4, 0]} style={{ pointerEvents: 'none' }}>
          <span className="sai-rc3__chip">{capability}</span>
        </Html>
      )}
    </group>
  )
}

// --- one module: trace -> footprint -> pedestal -> hologram + label ---------------

type Glowing = { material: THREE.Material & { dashOffset: number; opacity: number } }

function Branch({
  step: s,
  index,
  trace,
  growth,
  reduced,
}: {
  step: TraceStep
  index: number
  trace: RuntimeTrace
  growth: RefObject<Growth>
  reduced: boolean
}) {
  const { t } = useTranslation(['home', 'board'])
  const g = G()
  const m = M()
  const slot = SLOTS[s.module]
  const lane: Lane = s.lane === 'background' ? 'background' : 'answer'
  const pts = useMemo(() => route(slot, lane), [slot, lane])
  const L = useMemo(() => lengthOf(pts), [pts])
  const segs = useMemo(() => segmentsOf(pts), [pts])
  const bends = useMemo(() => segs.slice(1).map((x) => ({ p: x.a, u: x.s0 / L })), [segs, L])
  const glowPts = useMemo(() => pts.map((p) => p.clone().setY(0.034)), [pts])
  const failed = s.status === 'failed'
  const active = s.status === 'active'
  const k = lane === 'background' ? 0.6 : 1
  const hue = failed ? FAIL : VIOLET
  const glow = useMemo(() => hue.clone().multiplyScalar(1.8 * k), [hue, k])
  const current = useMemo(() => hue.clone().multiplyScalar(1.5 * k), [hue, k])
  const holoInk = useMemo(() => hue.clone().multiplyScalar(1.25), [hue])
  const side = Math.sign(slot[0]) || 1
  const foot = useMemo(() => rim(PED + 0.36, 0.22, 0.014), [])
  const top = useMemo(() => rim(PED * 0.79 + 0.02, 0.12, 0.378), [])
  const FL = useMemo(() => lengthOf(foot), [foot])

  const segRefs = useRef<(THREE.Group | null)[]>([])
  const viaRefs = useRef<(THREE.Group | null)[]>([])
  const traceGlow = useRef<Glowing | null>(null)
  const pulse = useRef<Glowing | null>(null)
  const footLine = useRef<Glowing | null>(null)
  const topLine = useRef<Glowing | null>(null)
  const head = useRef<THREE.Group>(null)
  const pad = useRef<THREE.Mesh>(null)
  const body = useRef<THREE.Group>(null)
  const led = useRef<THREE.MeshBasicMaterial>(null)
  const holo = useRef<THREE.Group>(null)
  const icon = useRef<THREE.Group>(null)
  const label = useRef<HTMLDivElement>(null)
  const via = useRef<THREE.Group>(null)
  const viaLabel = useRef<HTMLSpanElement>(null)
  const at = useRef(new THREE.Vector3())

  // Router is drawn as a via on the model's trace, not a pedestal of its own.
  const router = s.module === 'model' ? trace.steps.find((x) => x.module === 'router') : undefined
  const routerAt = useMemo(() => (router ? pointAt(pts, 0.5, new THREE.Vector3()) : null), [router, pts])

  useFrame((state, dt) => {
    const start = growth.current.at.get(s.module)
    const e = reduced || start === undefined ? 1e9 : performance.now() - start
    const pT = ease(clamp01(e / T_TRACE))
    const pR = ease(span(e, T_RIM))
    const pF = ease(span(e, T_FILL))
    const time = state.clock.elapsedTime
    const beat = active ? 0.6 + 0.4 * Math.sin(time * 4) : 1

    // the trace: gold copper laid down, violet current on it
    const walk = pT * L
    segs.forEach((x, i) => {
      const grp = segRefs.current[i]
      if (!grp) return
      const f = clamp01((walk - x.s0) / x.len)
      grp.visible = f > 0
      grp.scale.x = Math.max(f, 1e-3)
    })
    if (pad.current) pad.current.visible = pT > 0
    if (traceGlow.current) {
      traceGlow.current.material.dashOffset = L * (1 - pT)
      traceGlow.current.material.opacity = 0.9
    }
    if (head.current) {
      head.current.visible = pT > 0 && pT < 1
      pointAt(glowPts, pT, at.current)
      head.current.position.copy(at.current)
    }
    bends.forEach((b, i) => {
      const v = viaRefs.current[i]
      if (v) v.visible = pT >= b.u
    })
    if (via.current) via.current.visible = pT >= 0.5
    if (viaLabel.current) viaLabel.current.style.opacity = pT >= 0.5 ? '1' : '0'
    if (pulse.current) {
      pulse.current.material.opacity = active && pT >= 1 ? 1 : 0
      pulse.current.material.dashOffset -= 0.09
    }

    // footprint traces itself, then settles to a thin glow around the base
    if (footLine.current) {
      footLine.current.material.dashOffset = FL * (1 - pR)
      footLine.current.material.opacity = pR > 0 ? 1 - 0.75 * pF : 0
    }
    // the pedestal rises out of the footprint
    if (body.current) {
      body.current.visible = pF > 0
      body.current.scale.y = Math.max(pF, 1e-3)
    }
    if (topLine.current) topLine.current.material.opacity = ease(span(e, [950, 1250])) * beat
    if (led.current) led.current.color.copy(failed ? FAIL : active ? VIOLET : AMBER).multiplyScalar(pF >= 1 ? 3 * beat : 0)
    // the hologram projects up off the top
    if (holo.current) {
      const pH = ease(span(e, [1000, 1350]))
      holo.current.visible = pH > 0.01
      holo.current.traverse((o) => {
        const base = o.userData.o as number | undefined
        if (base !== undefined) ((o as THREE.Mesh).material as THREE.Material).opacity = base * pH * k
      })
      if (icon.current) {
        icon.current.scale.setScalar(0.8 + 0.55 * pH)
        icon.current.position.y = 0.95 + (reduced ? 0 : 0.05 * Math.sin(time * 1.6 + index))
        if (!reduced) icon.current.rotation.y += tick(dt) * 0.5
      }
    }
    if (label.current) label.current.style.opacity = String(pF * (lane === 'background' ? 0.88 : 1))
  })

  const name = t(`board:${moduleById.get(s.module)?.labelKey ?? s.module}`)
  const detail = cardDetail(s, trace, t)
  const statusWord = active ? t('circuit.running') : failed ? t('circuit.failed') : s.status === 'skipped' ? t('circuit.skipped') : null
  const start = pts[0]

  return (
    <group>
      {/* gold trace, grown segment by segment */}
      {segs.map((x, i) => (
        <group
          key={i}
          ref={(el) => {
            segRefs.current[i] = el
          }}
          position={x.a}
          rotation-y={x.angle}
          visible={false}
        >
          <mesh geometry={g.ribbon} material={m.gold} position-x={-0.04} scale-x={x.len + 0.08} />
        </group>
      ))}
      <mesh ref={pad} geometry={g.disc} material={m.gold} position={[start.x, 0.016, start.z]} scale={0.13} visible={false} />
      <Line ref={traceGlow as never} points={glowPts} color={current} lineWidth={1.1} transparent opacity={0} dashed dashSize={L} gapSize={L} depthWrite={false} />
      <Line
        ref={pulse as never}
        points={glowPts}
        color={CORE.clone().multiplyScalar(3.5 * k)}
        lineWidth={2.8}
        transparent
        opacity={0}
        dashed
        dashSize={0.7}
        gapSize={Math.max(2.5, L * 0.6)}
        depthWrite={false}
      />
      <group ref={head} visible={false}>
        <mesh>
          <sphereGeometry args={[0.07, 12, 12]} />
          <meshBasicMaterial color={CORE.clone().multiplyScalar(6)} />
        </mesh>
        <sprite scale={1.1}>
          <spriteMaterial map={halo()} color={hue} transparent opacity={0.95} blending={THREE.AdditiveBlending} depthWrite={false} />
        </sprite>
      </group>
      {/* vias at every bend: a gold ring whose centre lights as current passes */}
      {bends.map((b, i) => (
        <group
          key={i}
          ref={(el) => {
            viaRefs.current[i] = el
          }}
          position={[b.p.x, 0.02, b.p.z]}
          visible={false}
        >
          <mesh geometry={g.viaRing} material={m.gold} />
          <mesh geometry={g.disc} position-y={0.012} scale={0.075}>
            <meshBasicMaterial color={AMBER.clone().multiplyScalar(3.2 * k)} />
          </mesh>
        </group>
      ))}
      {routerAt && (
        <group ref={via} position={[routerAt.x, 0.05, routerAt.z]} visible={false}>
          <mesh geometry={g.diamond} material={m.gold} />
          <mesh geometry={g.disc} position-y={0.035} scale={0.11}>
            <meshBasicMaterial color={AMBER.clone().multiplyScalar(3)} />
          </mesh>
          <Html position={[0, 0, 0.55]} center zIndexRange={[4, 0]} style={{ pointerEvents: 'none' }}>
            <span ref={viaLabel} className="sai-rc3__via" style={{ opacity: 0 }}>
              {t('board:chip.router')}
            </span>
          </Html>
        </group>
      )}

      <group position={[slot[0], 0, slot[1]]}>
        <Line ref={footLine as never} points={foot} color={glow} lineWidth={1.2} transparent opacity={0} dashed dashSize={FL} gapSize={FL} depthWrite={false} />
        {/* a chip package: bevelled base with gold leads, a darker tier, an obsidian top */}
        <group ref={body} visible={false}>
          <mesh geometry={g.base} material={m.housing} />
          <mesh geometry={g.pins} material={m.gold} />
          <mesh geometry={g.tier} material={m.deep} position-y={0.24} />
          <mesh geometry={g.inset} material={m.obsidian} position-y={0.372} />
          <mesh position={[PED * 0.29, 0.39, PED * 0.29]}>
            <boxGeometry args={[0.14, 0.03, 0.07]} />
            <meshBasicMaterial ref={led} color="#000" />
          </mesh>
        </group>
        <Line ref={topLine as never} points={top} color={glow} lineWidth={1.5} transparent opacity={0} depthWrite={false} />
        {/* hologram: emitter, light cone, ring, and the module's glyph */}
        <group ref={holo} visible={false}>
          <mesh geometry={g.disc} position-y={0.382} scale={0.4} userData={{ o: 0.45 }}>
            <meshBasicMaterial color={hue.clone().multiplyScalar(1.3)} transparent opacity={0} blending={THREE.AdditiveBlending} depthWrite={false} />
          </mesh>
          <mesh geometry={g.cone} position-y={0.94} userData={{ o: 0.3 }}>
            <meshBasicMaterial
              color={hue}
              alphaMap={fadeUp()}
              transparent
              opacity={0}
              side={THREE.DoubleSide}
              blending={THREE.AdditiveBlending}
              depthWrite={false}
            />
          </mesh>
          <mesh position-y={0.6} rotation-x={Math.PI / 2} userData={{ o: 1 }}>
            <torusGeometry args={[0.5, 0.01, 6, 64]} />
            <meshBasicMaterial color={holoInk} transparent opacity={0} depthWrite={false} />
          </mesh>
          <group ref={icon} position-y={0.95}>
            <Icon module={s.module} color={holoInk} />
          </group>
        </group>
        <Html position={[side * (HALF + 0.5), 0.25, 0]} zIndexRange={[6, 0]} style={{ pointerEvents: 'none' }}>
          <div
            ref={label}
            className={`sai-rc3__card is-${s.status}${lane === 'background' ? ' is-bg' : ''}${side < 0 ? ' is-left' : ''}`}
            style={{ opacity: 0 }}
          >
            <b>{String(index).padStart(2, '0')}</b>
            <strong>{name}</strong>
            {(statusWord || detail) && (
              <span>
                {statusWord && <em>{statusWord}</em>}
                {statusWord && detail ? ' · ' : ''}
                {detail}
              </span>
            )}
          </div>
        </Html>
      </group>
    </group>
  )
}

/** A rounded square outline (pedestal-local) as one polyline starting at the
 *  back-left, so it can "trace itself". */
function rim(w: number, r: number, y: number): THREE.Vector3[] {
  const h = w / 2
  const pts: THREE.Vector3[] = []
  const corner = (x: number, z: number, a0: number) => {
    for (let i = 0; i <= 5; i++) {
      const a = a0 + (i / 5) * (Math.PI / 2)
      pts.push(new THREE.Vector3(x + r * Math.cos(a), y, z + r * Math.sin(a)))
    }
  }
  corner(-h + r, -h + r, Math.PI)
  corner(h - r, -h + r, (3 * Math.PI) / 2)
  corner(h - r, h - r, 0)
  corner(-h + r, h - r, Math.PI / 2)
  pts.push(pts[0].clone())
  return pts
}

function cardDetail(step: TraceStep, trace: RuntimeTrace, t: (k: string, o?: Record<string, unknown>) => string): string | null {
  const count = (m: string) => trace.steps.find((s) => s.module === m)?.count
  const provider = (id: string) => t(`board:chip.provider_${id}`, { defaultValue: id })
  switch (step.module) {
    case 'read': {
      const outcome =
        step.status === 'active'
          ? null
          : step.code === 'READ'
            ? t('readNow.readShort')
            : step.code === 'METADATA_ONLY'
              ? t('readNow.titleOnlyShort')
              : t('readNow.failedShort')
      return [step.detail, outcome].filter(Boolean).join(' · ') || null
    }
    case 'personal':
      return step.count ? String(step.count) : null
    case 'research':
      return [step.code ? t(`circuit.researchStage.${step.code}`, { defaultValue: step.code }) : null,
        step.count ? t('circuit.researchSources', { n: step.count }) : null].filter(Boolean).join(' · ') || null
    case 'search':
      return [step.detail ? provider(step.detail) : null, step.count ? `× ${step.count}` : null].filter(Boolean).join(' ') || null
    case 'knowledge': {
      const src = count('sources')
      return [step.count, src ? `${t('board:module.sources')} ${src}` : null].filter(Boolean).join(' · ') || null
    }
    case 'context': {
      const parts = [
        count('conversation') ? `${t('board:chip.store_conversations')} ${count('conversation')}` : null,
        count('memory') ? `${t('board:chip.store_memory')} ${count('memory')}` : null,
      ].filter(Boolean)
      return parts.join(' · ') || null
    }
    case 'model': {
      // The engine that answered (or is answering); a real fallback is noted,
      // the full attempt list stays in the summary / 2D view.
      const a = trace.final ?? (trace.attempts.length ? trace.attempts[trace.attempts.length - 1] : undefined)
      if (!a) return null
      return [provider(a.provider), trace.fellBack ? t('circuit.fellBack') : null].filter(Boolean).join(' · ')
    }
    case 'response':
      return trace.answerMs !== undefined ? t('circuit.seconds', { s: (trace.answerMs / 1000).toFixed(1) }) : null
    case 'growth':
      return step.status === 'succeeded' ? (trace.changes.knowledge ? t('circuit.addedKnowledge', { n: trace.changes.knowledge }) : t('circuit.nothingNew')) : null
    case 'world':
      return step.status === 'succeeded' ? t('circuit.worldCounts', { self: trace.changes.selfItems ?? 0, signals: trace.changes.signals ?? 0 }) : null
    case 'domain':
      return step.status === 'succeeded' ? t('circuit.domainCounts', { formed: trace.changes.domains ?? 0, placed: trace.changes.placements ?? 0 }) : null
    default:
      return null
  }
}

// --- holographic glyphs: glowing wire over a faint additive fill ----------------

const glassCache = new Map<string, { g: THREE.BufferGeometry; edges: THREE.BufferGeometry }>()
function glassGeometry(geo: 'box' | 'sphere' | 'cyl' | 'ico', args: number[]) {
  const key = `${geo}:${args.join(',')}`
  let hit = glassCache.get(key)
  if (!hit) {
    const g =
      geo === 'sphere'
        ? new THREE.SphereGeometry(args[0], 16, 12)
        : geo === 'ico'
          ? new THREE.IcosahedronGeometry(args[0], 1)
          : geo === 'cyl'
            ? new THREE.CylinderGeometry(args[0], args[0], args[1], 28)
            : new THREE.BoxGeometry(args[0], args[1], args[2])
    hit = { g, edges: new THREE.EdgesGeometry(g, 20) }
    glassCache.set(key, hit)
  }
  return hit
}

function Glass({ args, position, color, geo = 'box' }: { args: number[]; position: [number, number, number]; color: THREE.Color; geo?: 'box' | 'sphere' | 'cyl' | 'ico' }) {
  const { g, edges } = glassGeometry(geo, args)
  return (
    <group position={position}>
      <mesh geometry={g} userData={{ o: 0.07 }}>
        <meshBasicMaterial color={color} transparent opacity={0} blending={THREE.AdditiveBlending} depthWrite={false} />
      </mesh>
      <lineSegments geometry={edges} userData={{ o: 1 }}>
        <lineBasicMaterial color={color} transparent opacity={0} depthWrite={false} />
      </lineSegments>
    </group>
  )
}

function Icon({ module, color }: { module: string; color: THREE.Color }) {
  switch (module) {
    case 'research': // weighing evidence: a stack of lenses
      return (
        <group position-y={-0.15}>
          <Glass geo="cyl" args={[0.34, 0.05]} position={[0, 0.05, 0]} color={color} />
          <Glass geo="cyl" args={[0.26, 0.05]} position={[0, 0.25, 0]} color={color} />
          <Glass geo="cyl" args={[0.18, 0.05]} position={[0, 0.45, 0]} color={color} />
        </group>
      )
    case 'search': // an outbound web search: a small beacon
      return <Glass geo="sphere" args={[0.26]} position={[0, 0, 0]} color={color} />
    case 'read': // a link read from the web: a globe
      return (
        <group>
          <Glass geo="sphere" args={[0.36]} position={[0, 0, 0]} color={color} />
          <Glass geo="cyl" args={[0.37, 0.015]} position={[0, 0, 0]} color={color} />
        </group>
      )
    case 'request': // incoming message: a small stack of sheets
      return (
        <group position-y={-0.2}>
          {[0, 1, 2].map((i) => (
            <Glass key={i} args={[0.5, 0.035, 0.64]} position={[i * 0.07, i * 0.11, -i * 0.06]} color={color} />
          ))}
        </group>
      )
    case 'context': // assembled context: a server block
      return (
        <group position-y={-0.3}>
          <Glass args={[0.5, 0.7, 0.4]} position={[0, 0.35, 0]} color={color} />
          <Glass args={[0.42, 0.04, 0.02]} position={[0, 0.5, 0.21]} color={color} />
          <Glass args={[0.42, 0.04, 0.02]} position={[0, 0.34, 0.21]} color={color} />
        </group>
      )
    case 'personal': // you
      return (
        <group position-y={-0.35}>
          <Glass geo="sphere" args={[0.16]} position={[0, 0.62, 0]} color={color} />
          <Glass geo="cyl" args={[0.24, 0.38]} position={[0, 0.25, 0]} color={color} />
        </group>
      )
    case 'knowledge': // knowledge: a geodesic sphere
      return <Glass geo="ico" args={[0.36]} position={[0, 0, 0]} color={color} />
    case 'growth': // growing knowledge: a cube cluster
      return (
        <group position-y={-0.28}>
          <Glass args={[0.28, 0.28, 0.28]} position={[-0.17, 0.14, 0.06]} color={color} />
          <Glass args={[0.28, 0.28, 0.28]} position={[0.17, 0.14, -0.04]} color={color} />
          <Glass args={[0.28, 0.28, 0.28]} position={[0, 0.43, 0]} color={color} />
        </group>
      )
    case 'model': // the engine: stacked layers
      return (
        <group position-y={-0.25}>
          {[0, 1, 2].map((i) => (
            <Glass key={i} args={[0.62, 0.07, 0.62]} position={[0, 0.08 + i * 0.17, 0]} color={color} />
          ))}
        </group>
      )
    case 'response': // the answer leaving: target rings
      return (
        <group rotation-x={-Math.PI / 2 + 0.9}>
          {[0.36, 0.24, 0.1].map((r) => (
            <Glass key={r} geo="cyl" args={[r, 0.03]} position={[0, 0, 0]} color={color} />
          ))}
        </group>
      )
    case 'world': // your world: a person inside a ring
      return (
        <group position-y={-0.3}>
          <Glass geo="cyl" args={[0.4, 0.02]} position={[0, 0.02, 0]} color={color} />
          <Glass geo="sphere" args={[0.12]} position={[0, 0.48, 0]} color={color} />
          <Glass geo="cyl" args={[0.17, 0.28]} position={[0, 0.2, 0]} color={color} />
        </group>
      )
    case 'domain': // a domain forming: stacked plates
      return (
        <group position-y={-0.2}>
          {[0, 1, 2].map((i) => (
            <Glass key={i} geo="cyl" args={[0.36 - i * 0.08, 0.05]} position={[0, 0.05 + i * 0.14, 0]} color={color} />
          ))}
        </group>
      )
    default:
      return null
  }
}
