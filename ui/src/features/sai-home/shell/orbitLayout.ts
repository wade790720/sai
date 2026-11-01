/** Geometry shared by the orbit and its tests (HOME-MAP-FIT). */
export const R1 = 190, R2 = 305, R3 = 520
export const COLS = 5, DOT = 7.5, MAX_DOTS = 40
export const WIDE = 1100
/** The Home answer card's width (sai-home-next.css .sn-answer). */
const PANEL_W = 465
/** From this width the orb shifts left beside the card instead of shrinking. */
export const SHIFT_W = 1400
/** Below this width the page uses its phone layout (sai-home-next.css @media max-width 640px). */
export const PHONE_W = 640
/** Below SHIFT_W: the card reserved on both sides, so the centered orb clears it. */
const CARD_W = 2 * PANEL_W
/** The smallest the orb gets beside the card; the card may cover its right edge instead. */
export const CARD_MIN_K = 0.55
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

/**
 * An open answer card moves the orb left by half the card and keeps its scale.
 * Below SHIFT_W there is no room for that: the orb stays centered and shrinks
 * instead, but not under CARD_MIN_K; past that the card covers the orb's right edge.
 */
export function fitView(w: number, h: number, sideCard: boolean) {
  // H-3: on a phone the orbit fits its item ring, not the labels past it (they show on tap), so nodes stay tappable.
  if (w < PHONE_W) return { x: 0, y: -26, k: Math.min(1.05, Math.max(0.3, Math.min(w - 24, h - 150) / (2 * (R2 + 20)))) }
  const shift = sideCard && w >= SHIFT_W
  const squeezed = sideCard && !shift && w >= WIDE
  // Under WIDE the left dock (70px) is beside the orbit: leave it room and move the orbit right by half of it.
  const tablet = w < WIDE && !squeezed
  const free = Math.min(w - (squeezed ? CARD_W : 0) - (tablet ? 200 : 120), h - 150)
  return { x: shift ? -PANEL_W / 2 : tablet ? 27 : 0, y: -26, k: Math.min(1.05, Math.max(squeezed ? CARD_MIN_K : 0.3, free / (2 * FIT_R))) }
}

/** One open item per cluster: opening another item closes it; opening the open one closes it. */
export function toggleExpanded(open: ReadonlyMap<string, string>, cluster: string, item: string): Map<string, string> {
  const next = new Map(open)
  if (next.get(cluster) === item) next.delete(cluster)
  else next.set(cluster, item)
  return next
}
