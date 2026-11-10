/** Spacing steps that exist as `--sai-space-N` in design/tokens.css. */
export const SPACE_STEPS = [
  1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 24, 25, 26, 28, 29, 30, 32, 34, 36, 40, 44, 48, 50, 52, 56, 60, 64, 66, 72, 76, 84, 88, 90, 96, 120, 140, 170, 180, 200, 230, 452, 520,
] as const

export type Space = (typeof SPACE_STEPS)[number]

/** Radius steps that exist as `--sai-radius-N` (plus pill / round). */
export const RADIUS_STEPS = [
  1, '1-5', 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 18, 22, 24, 'pill', 'round',
] as const

export type Radius = (typeof RADIUS_STEPS)[number]

export function spaceVar(step: Space): string {
  return `var(--sai-space-${step})`
}

export function radiusVar(step: Radius): string {
  return `var(--sai-radius-${step})`
}
