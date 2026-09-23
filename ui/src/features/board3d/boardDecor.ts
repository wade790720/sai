/**
 * Render-only detail for the 3D board (MAP-3D-002): where each chip's leads
 * sit, and where the small passive parts (capacitors / resistors) go.
 *
 * Plain numbers in, plain numbers out, so ui/scripts/check-board-engine.mjs
 * can check it in node. None of this is a chip, a trace or a status: the
 * passives are never lit, never selectable, never labelled — they exist so
 * the board reads as a real, dense PCB instead of boxes on a plane.
 */

import type { ChipDef, TraceDef } from './boardModel'

export interface Lead {
  /** Board-plane position of the lead's foot. */
  x: number
  z: number
  /** Unit direction pointing away from the chip body. */
  nx: number
  nz: number
}

/** Gull-wing leads on the two long sides, same count and spacing as before. */
export function leadsFor(c: ChipDef): Lead[] {
  const alongX = c.w >= c.d
  const span = (alongX ? c.w : c.d) - 0.5
  const out: Lead[] = []
  for (const side of [-1, 1]) {
    for (let k = 0; k < c.pins; k++) {
      const t = c.pins === 1 ? 0 : k / (c.pins - 1) - 0.5
      const along = t * span
      const off = ((alongX ? c.d : c.w) / 2 + 0.16) * side
      out.push(
        alongX
          ? { x: c.x + along, z: c.z + off, nx: 0, nz: side }
          : { x: c.x + off, z: c.z + along, nx: side, nz: 0 },
      )
    }
  }
  return out
}

export type PassiveKind = 'cap' | 'res'

export interface Passive {
  x: number
  z: number
  /** 0 = long axis along x, 1 = along z. */
  rot: 0 | 1
  kind: PassiveKind
}

/** Passive footprint (long x short), in board units. */
export const PASSIVE = { l: 0.34, s: 0.17, h: 0.1 }

function hash(s: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619) >>> 0
  return h >>> 0
}

function rng(seed: string): () => number {
  let a = hash(seed)
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function distToSegment(px: number, pz: number, ax: number, az: number, bx: number, bz: number): number {
  const dx = bx - ax
  const dz = bz - az
  const len2 = dx * dx + dz * dz || 1
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (pz - az) * dz) / len2))
  return Math.hypot(px - (ax + dx * t), pz - (az + dz * t))
}

/**
 * Deterministic passives: a few candidates around every chip, kept only if
 * they clear every chip (and its leads), every trace and every passive
 * already kept. Same inputs, same board — nothing moves between reloads.
 */
export function passivesFor(
  chips: ChipDef[],
  traces: TraceDef[],
  board: { w: number; d: number },
): Passive[] {
  const kept: Passive[] = []
  const radius = PASSIVE.l / 2
  const clear = (x: number, z: number): boolean => {
    if (Math.abs(x) > board.w / 2 - 0.9 || Math.abs(z) > board.d / 2 - 0.9) return false
    for (const c of chips) {
      // chip body + gull-wing leads + a little air
      if (Math.abs(x - c.x) < c.w / 2 + 0.45 + radius && Math.abs(z - c.z) < c.d / 2 + 0.45 + radius) return false
    }
    for (const t of traces) {
      for (let i = 1; i < t.points.length; i++) {
        const [ax, az] = t.points[i - 1]
        const [bx, bz] = t.points[i]
        if (distToSegment(x, z, ax, az, bx, bz) < 0.3 + radius) return false
      }
    }
    return kept.every((p) => Math.hypot(p.x - x, p.z - z) > PASSIVE.l + 0.14)
  }

  for (const c of chips) {
    const rand = rng(`passive:${c.id}`)
    const tries = c.kind === 'stage' || c.kind === 'process' ? 7 : 4
    for (let i = 0; i < tries; i++) {
      // Roll every value first so a rejected candidate never shifts the next.
      const side = Math.floor(rand() * 4)
      const along = rand() - 0.5
      const gap = 0.75 + rand() * 0.55
      const kind: PassiveKind = rand() < 0.62 ? 'cap' : 'res'
      const alongX = side < 2
      const x = alongX ? c.x + along * c.w : c.x + (side === 2 ? -1 : 1) * (c.w / 2 + gap)
      const z = alongX ? c.z + (side === 0 ? -1 : 1) * (c.d / 2 + gap) : c.z + along * c.d
      if (clear(x, z)) kept.push({ x, z, rot: alongX ? 0 : 1, kind })
    }
  }
  return kept
}
