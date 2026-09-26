/**
 * The 3D board's static layout: which chips exist, where they sit, and which
 * copper runs between them.
 *
 * This is the LIVE runtime, not the docs architecture. The docs scene
 * (Perception / Memory / Universes …) is the planned design; the stages here
 * are the ones `SaiCore` actually emits events for. Drawing runtime events
 * onto the planned nodes would invent a mapping that does not exist, so the
 * two are separate layers (see BoardCanvas).
 *
 * Units are board units on the x/z plane, y up. Left → right is the order of a
 * request: connector, pipeline, engines, response.
 */

export type ChipKind = 'stage' | 'provider' | 'store' | 'process' | 'io'

export interface ChipDef {
  id: string
  kind: ChipKind
  x: number
  z: number
  w: number
  d: number
  h: number
  pins: number
}

export type Pt = [number, number]

export interface TraceDef {
  id: string
  from: string
  to: string
  /** Board-plane polyline, x/z, from the source chip's edge to the target's. */
  points: Pt[]
  kind: 'flow' | 'bus' | 'power'
}

export const BOARD = { w: 31, d: 17, thick: 0.3 }
/** Top surface of the plate: everything sits on this. */
export const PLATE_TOP = 0.16

/** Fallback order the router walks, top to bottom on the board. */
export const PROVIDER_IDS = [
  'anthropic',
  'openai',
  'kimi',
  'groq',
  'qwen',
  'local_openai_compatible',
  'mock',
] as const

export const STORE_IDS = ['conversations', 'memory', 'personal', 'knowledge', 'candidates'] as const

const providerZ = (i: number) => (i - (PROVIDER_IDS.length - 1) / 2) * 1.85

const stage = (id: string, x: number, z = 0): ChipDef => ({
  id,
  kind: 'stage',
  x,
  z,
  w: 2.6,
  d: 1.6,
  h: 0.5,
  pins: 6,
})

export const CHIPS: ChipDef[] = [
  { id: 'in', kind: 'io', x: -14, z: 0, w: 1.1, d: 2.2, h: 0.35, pins: 5 },
  stage('request', -10.6),
  stage('context', -6.6),
  stage('capability', -2.6),
  stage('router', 1.4),
  ...PROVIDER_IDS.map(
    (p, i): ChipDef => ({
      id: `provider:${p}`,
      kind: 'provider',
      x: 6.4,
      z: providerZ(i),
      w: 2.4,
      d: 1.2,
      h: 0.35,
      pins: 5,
    }),
  ),
  stage('response', 10.8),
  { id: 'out', kind: 'io', x: 14, z: 0, w: 1.1, d: 2.2, h: 0.35, pins: 5 },
  stage('growth', 10.8, 3.9),
  // WORLD-UI-003: the rest of the post-answer cognition job, so the board
  // (the STRUCTURE view) shows every part the Home runtime circuit can light.
  { id: 'world', kind: 'stage', x: 10.8, z: 6.0, w: 2.4, d: 1.3, h: 0.45, pins: 5 },
  { id: 'domain', kind: 'stage', x: 13.7, z: 6.0, w: 2.1, d: 1.3, h: 0.45, pins: 4 },
  { id: 'events', kind: 'store', x: 10.8, z: -3.9, w: 2.1, d: 1.1, h: 0.3, pins: 4 },
  ...STORE_IDS.map(
    (s, i): ChipDef => ({
      id: `store:${s}`,
      kind: 'store',
      x: -11.5 + i * 2.5,
      z: -5.9,
      w: 2.1,
      d: 1.1,
      h: 0.3,
      pins: 4,
    }),
  ),
  // RUNTIME-CHAT-002: Read-Now feeds what it read into context assembly.
  { id: 'read', kind: 'stage', x: -8.6, z: 3.0, w: 2.1, d: 1.1, h: 0.4, pins: 4 },
  // LIVING-004D: research coordinator and the external search it may use.
  { id: 'research', kind: 'stage', x: -5.0, z: 3.0, w: 2.3, d: 1.1, h: 0.4, pins: 4 },
  { id: 'search', kind: 'stage', x: -1.6, z: 3.0, w: 2.1, d: 1.1, h: 0.4, pins: 4 },
  { id: 'runtime', kind: 'process', x: -10.6, z: 5.7, w: 2.6, d: 1.4, h: 0.45, pins: 6 },
  { id: 'loop', kind: 'process', x: -6.6, z: 5.7, w: 2.6, d: 1.4, h: 0.45, pins: 6 },
]

const at = (id: string) => {
  const c = CHIPS.find((chip) => chip.id === id)
  if (!c) throw new Error(`unknown chip ${id}`)
  return c
}
const east = (c: ChipDef): number => c.x + c.w / 2
const west = (c: ChipDef): number => c.x - c.w / 2

const flow = (from: string, to: string): TraceDef => {
  const a = at(from)
  const b = at(to)
  return {
    id: `${from}>${to}`,
    from,
    to,
    kind: 'flow',
    points: [
      [east(a), a.z],
      [west(b), b.z],
    ],
  }
}

const BUS_ROUTER_X = 3.9
const BUS_RESP_X = 8.6
const BUS_STORE_Z = -3.4

export const TRACES: TraceDef[] = [
  flow('in', 'request'),
  flow('request', 'context'),
  (() => {
    const r = at('read')
    const c = at('context')
    return {
      id: 'read>context',
      from: 'read',
      to: 'context',
      kind: 'flow' as const,
      points: [
        [east(r), r.z],
        [c.x, r.z],
        [c.x, c.z + c.d / 2],
      ] as [number, number][],
    }
  })(),
  (() => {
    const r = at('research')
    const c = at('context')
    return {
      id: 'research>context',
      from: 'research',
      to: 'context',
      kind: 'flow' as const,
      points: [
        [west(r), r.z],
        [c.x, r.z],
        [c.x, c.z + c.d / 2],
      ] as [number, number][],
    }
  })(),
  (() => {
    const s = at('search')
    const r = at('research')
    return {
      id: 'search>research',
      from: 'search',
      to: 'research',
      kind: 'flow' as const,
      points: [
        [west(s), s.z],
        [east(r), r.z],
      ] as [number, number][],
    }
  })(),
  flow('context', 'capability'),
  flow('capability', 'router'),

  // Router fans out to every engine over one shared bus, and every engine
  // rejoins on a second bus. Each engine still gets its own trace id so a
  // pulse travels only to the engine that was actually chosen.
  ...PROVIDER_IDS.map((p, i): TraceDef => {
    const r = at('router')
    const c = at(`provider:${p}`)
    return {
      id: `router>provider:${p}`,
      from: 'router',
      to: `provider:${p}`,
      kind: 'bus',
      points: [
        [east(r), r.z],
        [BUS_ROUTER_X, r.z],
        [BUS_ROUTER_X, providerZ(i)],
        [west(c), providerZ(i)],
      ],
    }
  }),
  ...PROVIDER_IDS.map((p, i): TraceDef => {
    const c = at(`provider:${p}`)
    const r = at('response')
    return {
      id: `provider:${p}>response`,
      from: `provider:${p}`,
      to: 'response',
      kind: 'bus',
      points: [
        [east(c), providerZ(i)],
        [BUS_RESP_X, providerZ(i)],
        [BUS_RESP_X, r.z],
        [west(r), r.z],
      ],
    }
  }),

  flow('response', 'out'),
  {
    id: 'response>growth',
    from: 'response',
    to: 'growth',
    kind: 'flow',
    points: [
      [10.8, at('response').d / 2],
      [10.8, at('growth').z - at('growth').d / 2],
    ],
  },
  {
    id: 'growth>world',
    from: 'growth',
    to: 'world',
    kind: 'flow',
    points: [
      [10.8, at('growth').z + at('growth').d / 2],
      [10.8, at('world').z - at('world').d / 2],
    ],
  },
  {
    id: 'world>domain',
    from: 'world',
    to: 'domain',
    kind: 'flow',
    points: [
      [east(at('world')), at('world').z],
      [west(at('domain')), at('domain').z],
    ],
  },
  {
    id: 'response>events',
    from: 'response',
    to: 'events',
    kind: 'flow',
    points: [
      [10.8, -at('response').d / 2],
      [10.8, at('events').z + at('events').d / 2],
    ],
  },

  // What the context assembler reads. Pulsed when context is assembled.
  ...STORE_IDS.map((s): TraceDef => {
    const c = at(`store:${s}`)
    const ctx = at('context')
    return {
      id: `store:${s}>context`,
      from: `store:${s}`,
      to: 'context',
      kind: 'bus',
      points: [
        [c.x, c.z + c.d / 2],
        [c.x, BUS_STORE_Z],
        [ctx.x, BUS_STORE_Z],
        [ctx.x, ctx.z - ctx.d / 2],
      ],
    }
  }),

  {
    id: 'runtime>request',
    from: 'runtime',
    to: 'request',
    kind: 'power',
    points: [
      [at('runtime').x, at('runtime').z - at('runtime').d / 2],
      [at('request').x, at('request').z + at('request').d / 2],
    ],
  },
]

export const chipById = new Map(CHIPS.map((c) => [c.id, c]))
export const traceById = new Map(TRACES.map((t) => [t.id, t]))

/** Cumulative arc lengths, so a packet can be placed at `u` in 0..1. */
export interface TracePath {
  pts: Pt[]
  cum: number[]
  length: number
}

const pathCache = new Map<string, TracePath>()

export function tracePath(id: string): TracePath | null {
  const cached = pathCache.get(id)
  if (cached) return cached
  const t = traceById.get(id)
  if (!t) return null
  const cum = [0]
  for (let i = 1; i < t.points.length; i++) {
    const [ax, az] = t.points[i - 1]
    const [bx, bz] = t.points[i]
    cum.push(cum[i - 1] + Math.hypot(bx - ax, bz - az))
  }
  const path = { pts: t.points, cum, length: cum[cum.length - 1] }
  pathCache.set(id, path)
  return path
}

export function pointOnPath(path: TracePath, u: number): Pt {
  const target = Math.max(0, Math.min(1, u)) * path.length
  for (let i = 1; i < path.cum.length; i++) {
    if (target <= path.cum[i]) {
      const span = path.cum[i] - path.cum[i - 1] || 1
      const k = (target - path.cum[i - 1]) / span
      const [ax, az] = path.pts[i - 1]
      const [bx, bz] = path.pts[i]
      return [ax + (bx - ax) * k, az + (bz - az) * k]
    }
  }
  return path.pts[path.pts.length - 1]
}
