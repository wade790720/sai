import { expect, it } from 'vitest'
import type { ControlCenter, ProviderCard } from '../../../lib/runtimeApi'
import { modelChoice } from './modelChoice'

const card = (id: string, known: string[], extra: Partial<ProviderCard> = {}) => ({ id, known_models: known, ...extra }) as unknown as ProviderCard
const view = (next: ControlCenter['next_route'], providers: ProviderCard[], active: ControlCenter['active'] = null) =>
  ({ active, next_route: next, fallback_order: [], unavailable_routes: 0, providers }) as ControlCenter

it('offers the models of the route in use, with the current one first when the list lacks it', () => {
  const v = view({ provider: 'groq', model: 'llama-a' }, [card('groq', ['llama-a', 'llama-b'])])
  expect(modelChoice(v)).toEqual({ provider: 'groq', model: 'llama-a', options: ['llama-a', 'llama-b'], unverified: false })
  expect(modelChoice(v, ['llama-b'])?.options).toEqual(['llama-a', 'llama-b']) // the live catalog wins over known_models
})

it('shows the model read-only when the route cannot change here, and nothing without a route', () => {
  expect(modelChoice(view({ provider: 'mock', model: 'sandbox-demo-v1' }, []))).toEqual({ provider: 'mock', model: 'sandbox-demo-v1', options: null, unverified: false })
  expect(modelChoice(view({ provider: 'mock', model: 'm' }, [card('mock', ['m'])]))?.options).toBeNull()
  expect(modelChoice(view(null, [], { provider: 'qwen', model: 'q', latency_ms: null, at: '' }))?.model).toBe('q')
  expect(modelChoice(view(null, []))).toBeNull()
})

it('marks the route unverified until the runtime reports it answered', () => {
  const saved = card('groq', ['llama-b'], { model: 'llama-b', health: 'UNVERIFIED' })
  expect(modelChoice(view({ provider: 'groq', model: 'llama-b' }, [saved]))?.unverified).toBe(true)
  const answered = card('groq', ['llama-b'], { model: 'llama-b', health: 'AVAILABLE' })
  expect(modelChoice(view({ provider: 'groq', model: 'llama-b' }, [answered]))?.unverified).toBe(false)
})
