import { beforeAll, describe, expect, it } from 'vitest'
import i18n from '../../i18n'
import { togetherLabel, togetherSpan } from './together'

const zh = i18n.getFixedT('zh-TW', 'saiKnowledge')
const en = i18n.getFixedT('en', 'saiKnowledge')
const at = (since: string, today: string, conversations = 0) => ({ since, today, conversations })

// English is loaded on demand, not at start.
beforeAll(() => i18n.loadLanguages('en'))

describe('togetherSpan', () => {
  it.each([
    ['2026-11-09', '2026-11-09', { days: 0 }],
    ['2026-11-08', '2026-11-09', { days: 1 }],
    ['2026-10-10', '2026-11-09', { days: 30 }],
    ['2026-10-31', '2026-11-30', { days: 30 }],
    ['2026-01-31', '2026-02-28', { days: 28 }],
    ['2026-10-09', '2026-11-09', { months: 1 }],
    ['2026-09-30', '2026-11-09', { months: 1 }],
    ['2025-11-10', '2026-11-09', { months: 11 }],
    ['2025-11-09', '2026-11-09', { years: 1, months: 0 }],
    ['2024-08-20', '2026-11-09', { years: 2, months: 2 }],
    ['2026-11-12', '2026-11-09', { days: 0 }],
  ])('%s to %s', (since, today, span) => expect(togetherSpan(since, today)).toEqual(span))
})

describe('togetherLabel', () => {
  it('shows nothing without a real start', () => {
    expect(togetherLabel(null, zh)).toBeNull()
    expect(togetherLabel({ since: null, today: '2026-11-09', conversations: 0 }, zh)).toBeNull()
  })

  it.each([
    ['2026-11-09', '我們今天剛認識'],
    ['2026-11-08', '我們一起走了 1 天'],
    ['2026-10-20', '我們一起走了 20 天'],
    ['2026-08-09', '我們一起走了 3 個月'],
    ['2025-11-09', '我們一起走了 1 年'],
    ['2024-08-20', '我們一起走了 2 年 2 個月'],
  ])('zh-TW %s', (since, text) => expect(togetherLabel(at(since, '2026-11-09', 1204), zh)).toEqual({ label: text, title: '1204 則對話' }))

  it('English uses singular and plural', () => {
    expect(togetherLabel(at('2026-11-09', '2026-11-09'), en)?.label).toBe('We just met today')
    expect(togetherLabel(at('2026-11-08', '2026-11-09', 1), en)).toEqual({ label: 'We have been together for 1 day', title: '1 conversation' })
    expect(togetherLabel(at('2026-09-09', '2026-11-09', 2), en)).toEqual({ label: 'We have been together for 2 months', title: '2 conversations' })
    expect(togetherLabel(at('2024-10-09', '2026-11-09'), en)?.label).toBe('We have been together for 2 years and 1 month')
  })
})
