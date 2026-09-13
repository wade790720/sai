/** Camera presentation helpers — not epistemic truth. */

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
