import type { ControlCenter } from '../../../lib/runtimeApi'

export interface ModelChoice {
  provider: string
  model: string
  /** Models the person can switch to on this route; null when the route cannot change here (the demo or mock route). */
  options: string[] | null
  /** Saved from Home without a test, and no real turn has answered on it yet. */
  unverified: boolean
  /** MODEL-CHAIN-001: where the model sits in its provider's chain; absent without a chain. */
  chain?: { position: number; length: number }
}

/**
 * The model in use for the next turn, and what the View strip may offer
 * instead. Only the route's model changes here (POST /v1/providers/{id}/settings
 * with check: false, so nothing is spent); provider and route order stay in Settings.
 */
export function modelChoice(view: ControlCenter, catalog?: string[]): ModelChoice | null {
  const route = view.next_route ?? view.active
  if (!route) return null
  const card = view.providers.find((p) => p.id === route.provider)
  // The runtime refuses settings for the mock slot (the sandbox demo lives there).
  if (!card || card.id === 'mock') return { provider: route.provider, model: route.model, options: null, unverified: false }
  const listed = catalog ?? card.known_models
  const pos = view.next_route?.chain_position
  const len = view.next_route?.chain_length
  return {
    provider: card.id,
    model: route.model,
    options: listed.includes(route.model) ? listed : [route.model, ...listed],
    unverified: card.model === route.model && card.health === 'UNVERIFIED',
    ...(route === view.next_route && pos && len ? { chain: { position: pos, length: len } } : {}),
  }
}
