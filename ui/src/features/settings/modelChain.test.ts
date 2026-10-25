import { expect, it } from 'vitest'
import type { ChainModel } from '../../lib/runtimeApi'
import { chainModelStatus } from './modelChain'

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
