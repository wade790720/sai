/** Geometry shared by the orbit and its tests (HOME-MAP-FIT). */
export const R1 = 190, R2 = 305, R3 = 520
export const COLS = 5, DOT = 7.5, MAX_DOTS = 40
export const WIDE = 1100
/** The Home answer card (465px) reserved on both sides when it is open on a wide window: the orb stays centered. */
const CARD_W = 930
/** A label past the deepest dot grid, so item names are not cut at the edge. */
const LABEL_W = 60

/** RELATION-GRID-FIX: a record touched in the last 60 days lights its dot (the V4 mock's 60-day capture ring). */
export const LIT_DAYS = 60

/** One dot per dated record (at most MAX_DOTS), lit ones first; a record with no readable time is dim. */
export function litDots(stamps: (string | undefined)[], now: number): boolean[] {
  const cutoff = now - LIT_DAYS * 86_400_000
  return stamps.map((s) => Date.parse(s ?? '') >= cutoff).sort((a, b) => Number(b) - Number(a)).slice(0, MAX_DOTS)
}

/** Radial depth of an item's dot grid under the R2 ring. */
export const depth = (n: number) => 14 + Math.ceil(Math.min(n, MAX_DOTS) / COLS) * DOT

/**
 * The collapsed orbit's outer radius: the item ring, its deepest dot grid and a
 * label. Leaves (R3) open one at a time on demand, so they do not shrink the
 * whole map. At 1030px high this fits at k ≈ 1.0.
 */
export const FIT_R = R2 + depth(MAX_DOTS) + LABEL_W

/** The orb stays on the window's center line; an open answer card makes it smaller, not shifted. */
export function fitView(w: number, h: number, sideCard: boolean) {
  const free = Math.min(w - (sideCard && w >= WIDE ? CARD_W : 0) - 120, h - 150)
  return { x: 0, y: -26, k: Math.min(1.05, Math.max(0.3, free / (2 * FIT_R))) }
}

/** One open item per cluster: opening another item closes it; opening the open one closes it. */
export function toggleExpanded(open: ReadonlyMap<string, string>, cluster: string, item: string): Map<string, string> {
  const next = new Map(open)
  if (next.get(cluster) === item) next.delete(cluster)
  else next.set(cluster, item)
  return next
}
