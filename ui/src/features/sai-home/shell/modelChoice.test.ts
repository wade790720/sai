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

it('says where the model sits in its chain (MODEL-CHAIN-001)', () => {
  const next = { provider: 'qwen', model: 'deepseek-v4-pro', chain_position: 2, chain_length: 4 }
  const v = view(next, [card('qwen', ['qwen3.8-max'], { model: 'qwen3.8-max', health: 'BLOCKED' })])
  expect(modelChoice(v)).toMatchObject({ model: 'deepseek-v4-pro', chain: { position: 2, length: 4 }, unverified: false })
  expect(modelChoice(v)?.options).toEqual(['deepseek-v4-pro', 'qwen3.8-max'])
  expect(modelChoice(view(null, [], { provider: 'qwen', model: 'q', latency_ms: null, at: '' }))?.chain).toBeUndefined()
})
