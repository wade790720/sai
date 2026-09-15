/**
 * State -> rendering parameters for SaiCore (Task 04).
 *
 * SaiCore stays the same entity across states — it never swaps to a
 * different scene/component. Only these semantic parameters change, and
 * SaiCore interpolates toward them smoothly.
 *
 * All five states of the product's state model are defined here so the Core's
 * visual identity is settled in one place. Only `idle` and `reasoning` are
 * wired into Sai Home; the rest carry their appearance ahead of the UI that
 * will eventually drive them.
 *
 * Colour follows the semantic palette: violet = cognition, blue = knowledge,
 * green = confirmed, amber = needs human attention.
 */
export type SaiCoreState =
  | 'idle'
  | 'reasoning'
  | 'using_context'
  | 'outcome'
  | 'needs_approval'

export interface SaiCoreParams {
  /** Overall self-illumination / aliveness, 0..1. */
  energy: number
  /** Amplitude of the haze stirring inside the volume, 0..1. */
  turbulence: number
  /** Vertex displacement scale along the normal, 0..1 (kept small — a presence, not a blob). */
  deformation: number
  /** Multiplier on the ambient breathing cycle speed. */
  breathingSpeed: number
  /** Strength of the Fresnel rim — the Core's primary light, 0..1. */
  rimIntensity: number
  /** Luminosity of the haze suspended in the dark interior, 0..1. */
  innerLight: number
  /** Small glass glint, 0..1. */
  specular: number
  /** Opacity of the halo around the Core, 0..1. */
  haloOpacity: number
  /** Opacity of the restrained orbit/field rings, 0..1 (0 = none). */
  orbitOpacity: number
  /** Deep interior colour. */
  deep: string
  /** Rim / luminosity colour. */
  light: string
}

const IDLE: SaiCoreParams = {
  energy: 0.16,
  turbulence: 0.1,
  deformation: 0.04,
  breathingSpeed: 0.1,
  rimIntensity: 0.52,
  innerLight: 0.3,
  specular: 0.4,
  haloOpacity: 0.34,
  orbitOpacity: 0,
  deep: '#14122a',
  light: '#b9aaff',
}

const REASONING: SaiCoreParams = {
  energy: 0.55,
  turbulence: 0.34,
  deformation: 0.05,
  breathingSpeed: 0.24,
  rimIntensity: 0.92,
  innerLight: 0.52,
  specular: 0.5,
  haloOpacity: 0.62,
  orbitOpacity: 0.85,
  deep: '#1a1440',
  light: '#cbb8ff',
}

const USING_CONTEXT: SaiCoreParams = {
  energy: 0.42,
  turbulence: 0.22,
  deformation: 0.04,
  breathingSpeed: 0.18,
  rimIntensity: 0.8,
  innerLight: 0.44,
  specular: 0.45,
  haloOpacity: 0.52,
  orbitOpacity: 0.45,
  deep: '#101a33',
  light: '#8fb4ff',
}

const OUTCOME: SaiCoreParams = {
  energy: 0.46,
  turbulence: 0.16,
  deformation: 0.035,
  breathingSpeed: 0.16,
  rimIntensity: 0.85,
  innerLight: 0.46,
  specular: 0.45,
  haloOpacity: 0.56,
  orbitOpacity: 0.2,
  deep: '#0d2220',
  light: '#7fe0b4',
}

const NEEDS_APPROVAL: SaiCoreParams = {
  energy: 0.5,
  turbulence: 0.18,
  deformation: 0.035,
  breathingSpeed: 0.2,
  rimIntensity: 0.9,
  innerLight: 0.48,
  specular: 0.48,
  haloOpacity: 0.6,
  orbitOpacity: 0.6,
  deep: '#241a0e',
  light: '#ffc47a',
}

const TABLE: Record<SaiCoreState, SaiCoreParams> = {
  idle: IDLE,
  reasoning: REASONING,
  using_context: USING_CONTEXT,
  outcome: OUTCOME,
  needs_approval: NEEDS_APPROVAL,
}

/** Numeric params only — colours are interpolated separately as THREE.Color. */
export const NUMERIC_PARAM_KEYS = [
  'energy',
  'turbulence',
  'deformation',
  'breathingSpeed',
  'rimIntensity',
  'innerLight',
  'specular',
  'haloOpacity',
  'orbitOpacity',
] as const satisfies readonly (keyof SaiCoreParams)[]

export function getCoreParams(state: SaiCoreState): SaiCoreParams {
  return TABLE[state]
}
