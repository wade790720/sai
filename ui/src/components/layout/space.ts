/** Spacing steps that exist as `--sai-space-N` in design/tokens.css. */
export const SPACE_STEPS = [
  1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 18, 20, 22, 24, 26, 28, 32, 34, 36, 40, 48, 60, 72, 84, 90, 96,
] as const

export type Space = (typeof SPACE_STEPS)[number]

/** Radius steps that exist as `--sai-radius-N` (plus pill / round). */
export const RADIUS_STEPS = [
  1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 18, 22, 24, 'pill', 'round',
] as const

export type Radius = (typeof RADIUS_STEPS)[number]

export function spaceVar(step: Space): string {
  return `var(--sai-space-${step})`
}

export function radiusVar(step: Radius): string {
  return `var(--sai-radius-${step})`
}
