import { expect, it } from 'vitest'
import type { ChainModel, ProviderCard } from '../../lib/runtimeApi'
import { chainModelStatus, expiringSoon, localToday } from './modelChain'

const row = (extra: Partial<ChainModel>): ChainModel => ({
  model: 'm', first: false, health: 'AVAILABLE', cooldown_until: null, last_error_code: null,
  quota_state: null, percent_remaining: null, expiration: null, ...extra,
})

it('names the baseline state before the route health', () => {
  expect(chainModelStatus(row({ quota_state: 'EXPIRED', health: 'BLOCKED' }))).toEqual({ text: '已到期', tone: 'warn' })
  expect(chainModelStatus(row({ quota_state: 'NEARLY_USED' }))).toEqual({ text: '額度將盡', tone: 'warn' })
})

it('falls back to the route health words the rest of Settings uses', () => {
  expect(chainModelStatus(row({})).tone).toBe('ok')
  const spent = chainModelStatus(row({ health: 'BLOCKED', last_error_code: 'QUOTA_EXHAUSTED' }))
  expect(spent.tone).toBe('warn')
  expect(spent.text).not.toBe(chainModelStatus(row({ health: 'UNKNOWN' })).text)
})

it('lists baselines that end within 7 days, soonest first', () => {
  const card = { label: 'Qwen', usage_tracked_models: {
    a: { expiration: '2026-12-14' }, b: { expiration: '2026-12-08' }, c: { expiration: '2026-12-15' },
    d: { expiration: '2026-12-07' }, e: { expiration: null },
  } } as unknown as ProviderCard
  expect(expiringSoon([card], '2026-12-08').map((r) => r.model)).toEqual(['b', 'a', 'c'])
  expect(expiringSoon([card], '2026-12-16')).toEqual([])
  expect(localToday(new Date(2026, 9, 5))).toBe('2026-10-05')
})
