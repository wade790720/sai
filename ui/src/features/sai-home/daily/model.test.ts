import { expect, it } from 'vitest'
import { localDate } from './model'

it('localDate is YYYY-MM-DD in local time, zero-padded', () => {
  expect(localDate(new Date(2026, 0, 5, 23, 59))).toBe('2026-01-05')
  expect(localDate(new Date(2026, 10, 16, 0, 0))).toBe('2026-11-16')
})
