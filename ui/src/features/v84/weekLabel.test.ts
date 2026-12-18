import { describe, expect, it } from 'vitest'
import { mondayOf, weekPlace, weekRange } from './weekLabel'

describe('week place', () => {
  it('on a Monday the day itself is this week and the previous Monday is last week', () => {
    expect(mondayOf('2026-12-14')).toBe('2026-12-14')
    expect(weekPlace('2026-12-14', '2026-12-14')).toBe('this')
    expect(weekPlace('2026-12-14', '2026-12-07')).toBe('last')
    expect(weekPlace('2026-12-14', '2026-11-30')).toBe('other')
  })

  it('on a Sunday the week still starts the previous Monday', () => {
    expect(mondayOf('2026-12-13')).toBe('2026-12-07')
    expect(weekPlace('2026-12-13', '2026-12-07')).toBe('this')
    expect(weekPlace('2026-12-13', '2026-11-30')).toBe('last')
    expect(weekPlace('2026-12-13', '2026-12-14')).toBe('other')
  })

  it('a week that crosses the year stays one week', () => {
    expect(mondayOf('2026-01-01')).toBe('2025-12-29')
    expect(mondayOf('2025-12-31')).toBe('2025-12-29')
    expect(mondayOf('2026-01-04')).toBe('2025-12-29')
    expect(weekPlace('2026-01-04', '2025-12-29')).toBe('this')
    expect(weekPlace('2026-01-01', '2025-12-22')).toBe('last')
    expect(weekPlace('2026-01-04', '2026-01-05')).toBe('other')
    expect(weekRange('2025-12-29', '2026-01-04')).toBe('2025/12/29–2026/1/4')
    expect(weekRange('2026-12-07', '2026-12-13')).toBe('12/7–12/13')
  })
})
