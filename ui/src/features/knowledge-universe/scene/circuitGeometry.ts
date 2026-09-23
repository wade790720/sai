/**
 * Render-only circuit geometry for the Knowledge / Personal World scene
 * (WORLD-UI-001).
 *
 * Plain numbers in, plain numbers out — no three.js, no React — so it can be
 * checked in node (ui/scripts/check-circuit-geometry.mjs) and so nothing here
 * can ever become a semantic object. A trace's bend points and the whole
 * ambient layer are drawing instructions: they are never scene nodes, never
 * edges, never selectable, and never labelled.
 */

export type V3 = [number, number, number]
export type XZ = [number, number]

/** Palette for the board layers (WORLD-UI-001): graphite, off-white, one
 *  restrained indigo accent. No red/green, no saturated neon. */
export const CIRCUIT = {
  bg: '#0b0d0e',
  board: '#12161a',
  grid: '#1d242b',
  ambient: '#2a333d',
  pad: '#5d6975',
  padUnassigned: '#4a5056',
  trace: '#6f7d8a',
  bridge: '#9aa6b3',
  weak: '#8d88a6',
  traceOn: '#e4e8ee',
  seed: '#7e94a4',
  mine: '#8e95e0',
  forming: '#7a8391',
  accent: '#9ba3f4',
} as const

type RouteNode = { kind: string; importance: number; radius?: number; dynamicDomain?: boolean; position: number[] }

/** The board every body stands over: one plane per scene, below all of it. */
export interface Floor {
  y: number
  center: XZ
  radius: number
}

/** Same size law ConceptMesh draws with — one source, so pads sit exactly
 *  under the body they belong to. */
export function conceptBodyRadius(importance: number): number {
  return 0.26 + importance * 0.42
}

export function bodyRadius(node: { kind: string; importance: number; radius?: number }): number {
  return node.kind === 'domain' ? (node.radius ?? 3.5) : conceptBodyRadius(node.importance)
}

/** Footprint ring radius on the board. Small forming/dynamic domains get a
 *  relatively wider socket so their ring stays legible from the overview. */
export function footprintRadius(node: { kind: string; importance: number; radius?: number; dynamicDomain?: boolean }): number {
  if (node.kind !== 'domain') return 0
  const r = bodyRadius(node)
  return node.dynamicDomain ? r * 1.3 : r * 0.94
}

export function floorFor(
  nodes: Array<{ position: number[]; kind: string; importance: number; radius?: number }>,
  target: number[],
  cameraDistance: number,
): Floor {
  let lowest = Number.POSITIVE_INFINITY
  for (const n of nodes) lowest = Math.min(lowest, n.position[1] - bodyRadius(n))
  if (!Number.isFinite(lowest)) lowest = target[1] - 2
  const radius = Math.min(30, Math.max(9, cameraDistance * 0.95))
  return { y: lowest - 0.9, center: [target[0], target[2]], radius }
}

/**
 * Where a trace leaves a footprint: on the ring, on the dominant axis toward
 * the other end — the way a real trace exits a pad row, not at an arbitrary
 * radial angle. A pad (r = 0) is its own port.
 */
export function footprintPort(center: XZ, r: number, toward: XZ): XZ {
  if (r <= 0) return center
  const dx = toward[0] - center[0]
  const dz = toward[1] - center[1]
  if (Math.abs(dx) >= Math.abs(dz)) return [center[0] + (Math.sign(dx) || 1) * r, center[1]]
  return [center[0], center[1] + (Math.sign(dz) || 1) * r]
}

/**
 * PCB-style octilinear route on the board: straight, one 45° run, straight.
 * Deterministic and endpoint-exact. Only ever used to *draw* an existing
 * edge — the edge's identity and count are untouched by how it is routed.
 */
export function routeOctilinear(a: XZ, b: XZ, y: number): V3[] {
  const dx = b[0] - a[0]
  const dz = b[1] - a[1]
  const ax = Math.abs(dx)
  const az = Math.abs(dz)
  const eps = 1e-6
  if (ax < eps || az < eps || Math.abs(ax - az) < eps) {
    return [
      [a[0], y, a[1]],
      [b[0], y, b[1]],
    ]
  }
  const sx = Math.sign(dx)
  const sz = Math.sign(dz)
  const diag = Math.min(ax, az)
  const half = (Math.max(ax, az) - diag) / 2
  const p1: XZ = ax > az ? [a[0] + sx * half, a[1]] : [a[0], a[1] + sz * half]
  const p2: XZ = [p1[0] + sx * diag, p1[1] + sz * diag]
  return [
    [a[0], y, a[1]],
    [p1[0], y, p1[1]],
    [p2[0], y, p2[1]],
    [b[0], y, b[1]],
  ]
}

export function polylineMidpoint(points: V3[]): V3 {
  let total = 0
  const lens: number[] = []
  for (let i = 1; i < points.length; i++) {
    const l = Math.hypot(
      points[i][0] - points[i - 1][0],
      points[i][1] - points[i - 1][1],
      points[i][2] - points[i - 1][2],
    )
    lens.push(l)
    total += l
  }
  let walk = total / 2
  for (let i = 1; i < points.length; i++) {
    const l = lens[i - 1]
    if (walk <= l || i === points.length - 1) {
      const t = l > 0 ? Math.min(1, walk / l) : 0
      return [
        points[i - 1][0] + (points[i][0] - points[i - 1][0]) * t,
        points[i - 1][1] + (points[i][1] - points[i - 1][1]) * t,
        points[i - 1][2] + (points[i][2] - points[i - 1][2]) * t,
      ]
    }
    walk -= l
  }
  return points[0]
}

/** A semantic edge's route: port to port on the board, octilinear. */
function portFor(node: RouteNode, toward: XZ): XZ {
  const center: XZ = [node.position[0], node.position[2]]
  // Leave from just outside the pin row, never from inside the socket.
  return footprintPort(center, footprintRadius(node) * 1.12, toward)
}

export function traceRoute(a: RouteNode, b: RouteNode, floor: Floor): V3[] {
  const pa = portFor(a, [b.position[0], b.position[2]])
  const pb = portFor(b, [a.position[0], a.position[2]])
  return routeOctilinear(pa, pb, floor.y + 0.012)
}

// ---- ambient (non-semantic) layer ------------------------------------------

function hashSeed(s: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619) >>> 0
  return h >>> 0
}

/** mulberry32 — tiny, deterministic, identical on every machine. */
function rng(seed: string): () => number {
  let a = hashSeed(seed)
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

// 8 octilinear directions; axis-aligned ones come first and are favoured.
const DIRS: XZ[] = [
  [1, 0], [0, 1], [-1, 0], [0, -1],
  [Math.SQRT1_2, Math.SQRT1_2], [-Math.SQRT1_2, Math.SQRT1_2],
  [-Math.SQRT1_2, -Math.SQRT1_2], [Math.SQRT1_2, -Math.SQRT1_2],
]
const TURN_LEFT = [4, 5, 6, 7, 1, 2, 3, 0] // +45°
const TURN_RIGHT = [7, 4, 5, 6, 0, 1, 2, 3] // -45°

export interface KeepOut {
  x: number
  z: number
  r: number
}

export interface AmbientCircuit {
  /** Flat [x,y,z, x,y,z, ...] pairs for one LineSegments draw. */
  segments: number[]
  /** 0..1 per segment vertex: how far toward the board edge it sits. */
  segmentFade: number[]
  /** Flat [x,y,z, ...] via / pad dots for one Points draw. */
  dots: number[]
  dotFade: number[]
}

/**
 * Deterministic decorative circuitry: short octilinear traces with vias,
 * parallel buses and small pad grids. Depends only on (seed, floor, density)
 * — never on which nodes exist — so adding or removing Knowledge never
 * reshuffles it. `keepOut` only *removes* pieces that would run through a
 * module's socket; it never moves or re-rolls anything else.
 */
export function ambientCircuit(
  seed: string,
  floor: Floor,
  density: number,
  keepOut: KeepOut[] = [],
): AmbientCircuit {
  const rand = rng(seed)
  const R = floor.radius
  const [cx, cz] = floor.center
  const y = floor.y + 0.002
  const segments: number[] = []
  const segmentFade: number[] = []
  const dots: number[] = []
  const dotFade: number[] = []

  const fadeAt = (x: number, z: number) => Math.min(1, Math.hypot(x - cx, z - cz) / R)
  const blocked = (x: number, z: number) =>
    Math.hypot(x - cx, z - cz) > R * 0.96 || keepOut.some((k) => Math.hypot(x - k.x, z - k.z) < k.r * 1.08)
  const pushSeg = (x1: number, z1: number, x2: number, z2: number) => {
    segments.push(x1, y, z1, x2, y, z2)
    segmentFade.push(fadeAt(x1, z1), fadeAt(x2, z2))
  }
  const pushDot = (x: number, z: number) => {
    dots.push(x, y, z)
    dotFade.push(fadeAt(x, z))
  }
  const diskPoint = (scale: number): XZ => {
    const a = rand() * Math.PI * 2
    const d = Math.sqrt(rand()) * R * scale
    return [cx + d * Math.cos(a), cz + d * Math.sin(a)]
  }

  // 1. single traces: 2-4 octilinear segments, via at the end
  const traces = Math.round(70 * density)
  for (let i = 0; i < traces; i++) {
    let [x, z] = diskPoint(0.9)
    let dir = rand() < 0.72 ? Math.floor(rand() * 4) : 4 + Math.floor(rand() * 4)
    const steps = 2 + Math.floor(rand() * 3)
    // Roll the whole trace first, then keep it or drop it whole: the random
    // stream must advance identically either way, or one new module would
    // re-roll every trace after it. Dropping (not clipping) also means no
    // decorative stub ever ends pointing at a module like a relation would.
    const pts: XZ[] = [[x, z]]
    for (let s = 0; s < steps; s++) {
      const len = R * (0.035 + rand() * 0.1)
      x += DIRS[dir][0] * len
      z += DIRS[dir][1] * len
      pts.push([x, z])
      const turn = rand()
      dir = turn < 0.4 ? TURN_LEFT[dir] : turn < 0.8 ? TURN_RIGHT[dir] : dir
    }
    const startVia = rand() < 0.35
    if (pts.some((p) => blocked(...p))) continue
    for (let s = 0; s < steps; s++) pushSeg(pts[s][0], pts[s][1], pts[s + 1][0], pts[s + 1][1])
    pushDot(...pts[steps])
    if (startVia) pushDot(...pts[0])
  }

  // 2. parallel buses: 3-5 lanes that jog 45° together
  const buses = Math.round(7 * density)
  for (let i = 0; i < buses; i++) {
    const [bx, bz] = diskPoint(0.75)
    const axis = Math.floor(rand() * 4)
    const [ux, uz] = DIRS[axis]
    const [px, pz] = [-uz, ux]
    const lanes = 3 + Math.floor(rand() * 3)
    const gap = R * 0.012
    const run1 = R * (0.06 + rand() * 0.08)
    const run2 = R * (0.04 + rand() * 0.06)
    const turn = rand() < 0.5 ? TURN_LEFT[axis] : TURN_RIGHT[axis]
    const [dx, dz] = DIRS[turn]
    for (let l = 0; l < lanes; l++) {
      const x0 = bx + px * gap * l
      const z0 = bz + pz * gap * l
      const x1 = x0 + ux * run1
      const z1 = z0 + uz * run1
      const x2 = x1 + dx * run2
      const z2 = z1 + dz * run2
      if (blocked(x0, z0) || blocked(x1, z1) || blocked(x2, z2)) continue
      pushSeg(x0, z0, x1, z1)
      pushSeg(x1, z1, x2, z2)
      pushDot(x2, z2)
    }
  }

  // 3. pad grids: small BGA-like fields of contacts
  const grids = Math.round(6 * density)
  for (let i = 0; i < grids; i++) {
    const [gx, gz] = diskPoint(0.85)
    const cols = 3 + Math.floor(rand() * 4)
    const rows = 2 + Math.floor(rand() * 3)
    const pitch = R * 0.011
    for (let c = 0; c < cols; c++) {
      for (let r = 0; r < rows; r++) {
        const x = gx + c * pitch
        const z = gz + r * pitch
        if (!blocked(x, z)) pushDot(x, z)
      }
    }
  }

  return { segments, segmentFade, dots, dotFade }
}
