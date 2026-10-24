import type { ControlCenter } from '../../../lib/runtimeApi'

export interface ModelChoice {
  provider: string
  model: string
  /** Models the person can switch to on this route; null when the route cannot change here (the demo or mock route). */
  options: string[] | null
}

/**
 * The model in use for the next turn, and what the View strip may offer
 * instead. Only the route's model changes here (POST /v1/providers/{id}/settings,
 * as in Settings); the route order is not changed from Home.
 */
export function modelChoice(view: ControlCenter, catalog?: string[]): ModelChoice | null {
  const route = view.next_route ?? view.active
  if (!route) return null
  const card = view.providers.find((p) => p.id === route.provider)
  // The runtime refuses settings for the mock slot (the sandbox demo lives there).
  if (!card || card.id === 'mock') return { provider: route.provider, model: route.model, options: null }
  const listed = catalog ?? card.known_models
  return { provider: card.id, model: route.model, options: listed.includes(route.model) ? listed : [route.model, ...listed] }
}
