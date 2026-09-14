/**
 * State -> rendering parameters for SaiCore (Task 04).
 *
 * SaiCore stays the same entity across states — it never swaps to a
 * different scene/component. Only these semantic parameters change, and
 * SaiCore interpolates toward them smoothly. Only `idle` and `reasoning`
 * are implemented this milestone; extend this union + table when a future
 * state (using_context, executing, responding, ...) actually gets a
 * production implementation — do not pre-fill unused states now.
 */
export type SaiCoreState = 'idle' | 'reasoning'

export interface SaiCoreParams {
  /** Overall self-illumination / aliveness, 0..1. */
  energy: number
  /** Amplitude of the internal noise pattern driving surface luminosity, 0..1. */
  turbulence: number
  /** Vertex displacement scale along the normal, 0..1 (kept small — a presence, not a blob). */
  deformation: number
  /** Multiplier on the ambient breathing cycle speed. */
  breathingSpeed: number
  /** Strength of the Fresnel rim highlight, 0..1. */
  rimIntensity: number
  /** Strength of the inner-volume glow, 0..1. */
  innerLight: number
  /** Sharp specular highlight strength — what makes it read as glass, 0..1. */
  specular: number
  /** Opacity of the wide halo behind the core, 0..1. */
  haloOpacity: number
  /** Opacity of the restrained orbit/field rings, 0..1 (0 = none). */
  orbitOpacity: number
  /** 0 = cool neutral, 1 = full cognition violet. */
  hueShift: number
}

const IDLE: SaiCoreParams = {
  energy: 0.18,
  turbulence: 0.12,
  deformation: 0.04,
  breathingSpeed: 0.1,
  rimIntensity: 0.34,
  innerLight: 0.34,
  specular: 0.55,
  haloOpacity: 0.36,
  orbitOpacity: 0,
  hueShift: 0.4,
}

const REASONING: SaiCoreParams = {
  energy: 0.52,
  turbulence: 0.34,
  deformation: 0.05,
  breathingSpeed: 0.24,
  rimIntensity: 0.6,
  innerLight: 0.34,
  specular: 0.7,
  haloOpacity: 0.5,
  orbitOpacity: 0.85,
  hueShift: 0.95,
}

const TABLE: Record<SaiCoreState, SaiCoreParams> = { idle: IDLE, reasoning: REASONING }

export function getCoreParams(state: SaiCoreState): SaiCoreParams {
  return TABLE[state]
}
