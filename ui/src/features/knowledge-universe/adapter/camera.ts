/** Camera presentation helpers — not epistemic truth. */

/** Canvas FOV every scene is framed against. One constant so buildScene's
 *  static framing and the runtime merge's re-framing can never drift. */
export const SCENE_FOV = 42

export const CAMERA_TWEEN_MS = 650
export const CAMERA_REDUCED_MS = 0

export function prefersReducedMotion(
  media: { matches: boolean } | null | undefined = typeof window !== 'undefined'
    ? window.matchMedia('(prefers-reduced-motion: reduce)')
    : null,
): boolean {
  return Boolean(media?.matches)
}

/** Duration for semantic camera transitions. Reduced-motion → immediate. */
export function cameraTransitionMs(reduced: boolean): number {
  return reduced ? CAMERA_REDUCED_MS : CAMERA_TWEEN_MS
}

/** Smoothstep ease — calm, no overshoot. */
export function easeInOut(t: number): number {
  const x = Math.min(1, Math.max(0, t))
  return x * x * (3 - 2 * x)
}

export function lerp3(a: number[], b: number[], t: number): [number, number, number] {
  return [
    a[0] + (b[0] - a[0]) * t,
    a[1] + (b[1] - a[1]) * t,
    a[2] + (b[2] - a[2]) * t,
  ]
}

/**
 * Frame every node in a scene (K-003 AC-01).
 *
 * The curated layout supplies the viewing *direction*; the distance is
 * derived so the whole domain set actually fits. A hardcoded camera framed
 * the seed data at one aspect ratio and let the outer domains bleed off
 * screen at others, which is what made the Universe read as an uncontrolled
 * graph rather than a calm overview.
 *
 * Assumes a square viewport so the fit also holds on portrait stages, and
 * keeps a margin so nothing touches the edge.
 */
export function fitCameraDistance(
  nodes: Array<{ position: number[]; radius?: number }>,
  target: number[],
  fovDeg: number,
  margin = 1.16,
): number | null {
  if (nodes.length === 0) return null
  let bounding = 0
  for (const n of nodes) {
    const dx = n.position[0] - target[0]
    const dy = n.position[1] - target[1]
    const dz = n.position[2] - target[2]
    const reach = Math.sqrt(dx * dx + dy * dy + dz * dz) + (n.radius ?? 0)
    if (reach > bounding) bounding = reach
  }
  if (bounding <= 0) return null
  const halfFov = (fovDeg / 2) * (Math.PI / 180)
  return (bounding / Math.tan(halfFov)) * margin
}

/**
 * Keep the curated direction and only push the camera further out.
 *
 * The curated cameras are deliberate framing choices, so the fit is a safety
 * net, not a replacement: it corrects a view that clips its own content
 * (the Universe) and leaves a well-framed one alone (a tight galaxy, where
 * fitting to a small cluster would shove the camera uncomfortably close).
 */
export function fitCameraPosition(
  position: number[],
  target: number[],
  distance: number | null,
): number[] {
  if (distance === null) return position
  const dx = position[0] - target[0]
  const dy = position[1] - target[1]
  const dz = position[2] - target[2]
  const len = Math.sqrt(dx * dx + dy * dy + dz * dz)
  if (len === 0 || distance <= len) return position
  const k = distance / len
  return [target[0] + dx * k, target[1] + dy * k, target[2] + dz * k]
}
