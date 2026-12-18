import { describe, expect, it } from 'vitest'
import type { ConversationThread } from '../../../lib/runtimeApi'
import { filterThreads, groupThreads, threadDate } from './threadGroups'

const th = (id: string, updated: Date | string, title = id): ConversationThread => ({
  id,
  workspace_id: 'w',
  title,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: typeof updated === 'string' ? updated : updated.toISOString(),
  status: 'ACTIVE',
})

const NOW = new Date(2026, 9, 23, 15, 0, 0)
const at = (dayOffset: number, h = 0, m = 0, s = 0, ms = 0) => new Date(2026, 9, 23 - dayOffset, h, m, s, ms)
const keysOf = (groups: ReturnType<typeof groupThreads>) =>
  Object.fromEntries(groups.map((g) => [g.key, g.threads.map((t) => t.id)]))

describe('groupThreads', () => {
  it('splits today and yesterday at local midnight', () => {
    const groups = groupThreads([th('first', at(0)), th('last', at(1, 23, 59, 59, 999))], NOW)
    expect(keysOf(groups)).toEqual({ today: ['first'], yesterday: ['last'] })
  })

  it('puts 2–7 days back in the week group and day 8 in the month group', () => {
    const groups = groupThreads([th('d2', at(2, 12)), th('d7', at(7)), th('d8', at(7, 0, 0, 0, -1))], NOW)
    expect(keysOf(groups)).toEqual({ week: ['d2', 'd7'], month: ['d8'] })
  })

  it('keeps 30 days back in the month group and anything older in older', () => {
    const groups = groupThreads([th('d30', at(30)), th('d31', at(30, 0, 0, 0, -1)), th('bad', 'not a date')], NOW)
    expect(keysOf(groups)).toEqual({ month: ['d30'], older: ['d31', 'bad'] })
  })

  it('orders groups fixed and threads newest first, without empty groups', () => {
    const groups = groupThreads(
      [th('old', at(90)), th('morning', at(0, 9)), th('afternoon', at(0, 14)), th('last-week', at(4))],
      NOW,
    )
    expect(groups.map((g) => g.key)).toEqual(['today', 'week', 'older'])
    expect(groups[0].threads.map((t) => t.id)).toEqual(['afternoon', 'morning'])
  })

  it('returns no groups for no threads', () => {
    expect(groupThreads([], NOW)).toEqual([])
  })
})

describe('filterThreads', () => {
  const list = [th('a', NOW, '本週週報整理'), th('b', NOW, 'Sai roadmap'), th('c', NOW, 'ＳＡＩ 全形'), th('d', NOW, '')]

  it('matches CJK substrings', () => {
    expect(filterThreads(list, '週報').map((t) => t.id)).toEqual(['a'])
  })

  it('ignores case and full-width forms', () => {
    expect(filterThreads(list, 'sai').map((t) => t.id)).toEqual(['b', 'c'])
  })

  it('keeps everything for a blank query and nothing for a miss', () => {
    expect(filterThreads(list, '   ')).toHaveLength(4)
    expect(filterThreads(list, '不存在')).toEqual([])
  })
})

describe('threadDate', () => {
  it('shows the time today, the month and day this year, the full date before', () => {
    expect(threadDate(at(0, 9, 5).toISOString(), 'zh-TW', NOW)).toBe('09:05')
    expect(threadDate(at(1, 23, 59).toISOString(), 'zh-TW', NOW)).toBe('10/22')
    expect(threadDate(new Date(2025, 11, 31, 12).toISOString(), 'zh-TW', NOW)).toBe('2025/12/31')
    expect(threadDate(at(3).toISOString(), 'en', NOW)).toBe('10/20')
  })

  it('leaves the date blank when updated_at does not parse', () => {
    expect(threadDate('not a date', 'zh-TW', NOW)).toBe('')
  })
})
