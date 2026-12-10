import { runtimeProviderChain, type ControlCenter, type ProviderCard } from '../../lib/runtimeApi'

/** Save a whole chain: the order of `cards`, and which may stand in as fallback. */
export function saveChain(cards: ProviderCard[]): Promise<ControlCenter> {
  return runtimeProviderChain({
    order: cards.map((c) => c.id),
    fallback: Object.fromEntries(cards.map((c) => [c.id, c.fallback !== false])),
  })
}

/** `cards` with the row at `from` moved to `to`; null when the move goes nowhere. */
export function moved(cards: ProviderCard[], from: number, to: number): ProviderCard[] | null {
  if (from === to || to < 0 || to >= cards.length) return null
  const next = [...cards]
  const [row] = next.splice(from, 1)
  next.splice(to, 0, row)
  return next
}
