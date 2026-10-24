import { describe, expect, it } from 'vitest'
import { RuntimeHttpError, type ActivityDay, type DailyPickSource } from '../../../lib/runtimeApi'
import { basisOf, currentStreak, filterSources, itemText, planErrorKey, dayWatcher, dotKind, eveningOfferDue, gridLevel, inferenceMessage, localDate, longestStreak, pythonWeekdayDate, parseLocal, weekColumns } from './model'

// 2026-10-19 is a Monday.
const day = (date: string, o: Partial<ActivityDay> = {}): ActivityDay => ({ date, captures: 0, plan_confirmed: false, reviewed: false, rest: false, ...o })
const on = (date: string, o: Partial<ActivityDay> = {}) => day(date, { plan_confirmed: true, ...o })

describe('currentStreak', () => {
  it('counts weekdays only and skips the weekend', () => {
    const days = [on('2026-10-15'), on('2026-10-16'), day('2026-10-17'), day('2026-10-18'), on('2026-10-19'), on('2026-10-20')]
    expect(currentStreak(days, '2026-10-20')).toBe(4)
  })
  it('does not count weekend check-ins either', () => {
    expect(currentStreak([on('2026-10-16'), on('2026-10-17'), on('2026-10-18'), on('2026-10-19')], '2026-10-19')).toBe(2)
  })
  it('today not yet done does not break it', () => {
    expect(currentStreak([on('2026-10-19'), on('2026-10-20'), day('2026-10-21')], '2026-10-21')).toBe(2)
  })
  it('a REST day never breaks it', () => {
    expect(currentStreak([on('2026-10-19'), day('2026-10-20', { rest: true }), { ...on('2026-10-21'), reviewed: true }], '2026-10-21')).toBe(2)
  })
  it('a missed weekday ends it', () => {
    expect(currentStreak([on('2026-10-19'), day('2026-10-20'), on('2026-10-21')], '2026-10-21')).toBe(1)
    expect(currentStreak([on('2026-10-19'), day('2026-10-20'), day('2026-10-21')], '2026-10-21')).toBe(0)
  })
  it('a review alone is a check-in; highlights alone are not', () => {
    expect(currentStreak([day('2026-10-20', { reviewed: true }), day('2026-10-21', { captures: 4 })], '2026-10-21')).toBe(1)
    expect(currentStreak([day('2026-10-21', { captures: 4 })], '2026-10-22')).toBe(0)
  })
  it('is 0 with no data', () => expect(currentStreak([], '2026-10-21')).toBe(0))
})

describe('longestStreak', () => {
  it('keeps the best run across a break', () => {
    const days = [on('2026-10-12'), on('2026-10-13'), on('2026-10-14'), day('2026-10-15'), on('2026-10-16'), day('2026-10-17'), on('2026-10-19')]
    expect(longestStreak(days, '2026-10-19')).toBe(3)
    expect(currentStreak(days, '2026-10-19')).toBe(2)
  })
})

describe('dotKind', () => {
  it('classifies the island dots', () => {
    expect(dotKind(day('2026-10-19'))).toBe('empty')
    expect(dotKind(on('2026-10-19'))).toBe('half')
    expect(dotKind(day('2026-10-19', { reviewed: true }))).toBe('half')
    expect(dotKind(on('2026-10-19', { reviewed: true }))).toBe('full')
    expect(dotKind(day('2026-10-19', { rest: true }))).toBe('rest')
    expect(dotKind(day('2026-10-18'))).toBe('rest') // Sunday
    expect(dotKind(on('2026-10-18'))).toBe('half') // a weekend check-in still shows
  })
})

describe('gridLevel', () => {
  it('maps highlights + plan + review to five levels', () => {
    expect(gridLevel(day('2026-10-19'))).toBe(0)
    expect(gridLevel(day('2026-10-19', { captures: 1 }))).toBe(1)
    expect(gridLevel(on('2026-10-19', { reviewed: true }))).toBe(2)
    expect(gridLevel(day('2026-10-19', { captures: 3 }))).toBe(2)
    expect(gridLevel(day('2026-10-19', { captures: 5 }))).toBe(3)
    expect(gridLevel(on('2026-10-19', { reviewed: true, captures: 4 }))).toBe(4)
    expect(gridLevel(day('2026-10-19', { rest: true }))).toBe('rest')
    expect(gridLevel(day('2026-10-19', { rest: true, captures: 2 }))).toBe(2)
  })
})

describe('weekColumns', () => {
  it('pads the first week to Sunday', () => {
    const cols = weekColumns([day('2026-10-19'), day('2026-10-20')])
    expect(cols).toHaveLength(1)
    expect(cols[0][0]).toBeNull()
    expect(cols[0][1]?.date).toBe('2026-10-19')
  })
})

describe('eveningOfferDue', () => {
  const at = (h: number, m: number) => new Date(2026, 9, 21, h, m)
  it('offers once after 22:30 when there is no review', () => {
    expect(eveningOfferDue(at(22, 29), false, null)).toBe(false)
    expect(eveningOfferDue(at(22, 30), false, null)).toBe(true)
    expect(eveningOfferDue(at(23, 0), true, null)).toBe(false)
    expect(eveningOfferDue(at(23, 0), false, localDate(at(23, 0)))).toBe(false)
    expect(eveningOfferDue(at(23, 0), false, '2026-10-20')).toBe(true)
  })
})

describe('dayWatcher', () => {
  it('notices midnight once, with an injected clock', () => {
    let clock = new Date(2026, 9, 23, 23, 59, 30)
    const seen: string[] = []
    const w = dayWatcher(() => clock, (d) => seen.push(d))
    expect(w.today()).toBe('2026-10-23')
    expect(w.check()).toBe(false)
    clock = new Date(2026, 9, 24, 0, 0, 30)
    expect(w.check()).toBe(true)
    expect(w.check()).toBe(false)
    expect(w.today()).toBe('2026-10-24')
    expect(seen).toEqual(['2026-10-24'])
    // The evening offer follows the new day: yesterday's "offered" mark does not block tonight.
    clock = new Date(2026, 9, 24, 22, 45)
    expect(eveningOfferDue(clock, false, '2026-10-23')).toBe(true)
  })
})

describe('inferenceMessage', () => {
  const meta = (inference_key: string, counts: Record<string, unknown>) => ({ metadata: { inference_key, counts } })
  it('reads both observation kinds from their counts', () => {
    expect(inferenceMessage(meta('daily.plan_follow_through', { days: 4, planned: 10, finished: 7 }))?.key).toBe('daily.plan_follow_through')
    const e = inferenceMessage(meta('daily.energy_by_weekday', { weekday: 1, reviews_on_weekday: 2, average_energy: 4.5, reviews_total: 5, overall_average_energy: 3.2 }))
    expect(e?.counts.weekday).toBe(1)
  })
  it('falls back to the stored text for unknown keys, bad counts and edited items', () => {
    expect(inferenceMessage(meta('daily.other', { days: 1 }))).toBeNull()
    expect(inferenceMessage(meta('daily.plan_follow_through', { days: '4', planned: 1, finished: 1 }))).toBeNull()
    expect(inferenceMessage(meta('daily.energy_by_weekday', { weekday: 9, reviews_on_weekday: 1, average_energy: 1, reviews_total: 1, overall_average_energy: 1 }))).toBeNull()
    expect(inferenceMessage({ supersedes: 'ctx_1', ...meta('daily.plan_follow_through', { days: 4, planned: 10, finished: 7 }) })).toBeNull()
  })
  it('maps the Python weekday (0 = Monday) to a date on that weekday', () => {
    expect(parseLocal(pythonWeekdayDate(0)).getDay()).toBe(1)
    expect(parseLocal(pythonWeekdayDate(6)).getDay()).toBe(0)
  })
})

describe('plan editing', () => {
  it('itemText trims and refuses empty or over 200 characters', () => {
    expect(itemText('  ship it  ')).toBe('ship it')
    expect(itemText('   ')).toBeNull()
    expect(itemText('x'.repeat(200))).toBe('x'.repeat(200))
    expect(itemText('x'.repeat(201))).toBeNull()
  })
  it('filterSources matches label or note and groups by kind', () => {
    const src: DailyPickSource[] = [
      { kind: 'PROJECT', ref: 'ctx_1', label: 'Studio launch' },
      { kind: 'EXCERPT', ref: 'exc_1', label: 'keep six months of runway', note: 'check before hiring' },
      { kind: 'EXCERPT', ref: 'exc_2', label: 'ship small' },
    ]
    expect(filterSources(src, '')).toEqual({ projects: [src[0]], highlights: [src[1], src[2]] })
    expect(filterSources(src, 'HIRING')).toEqual({ projects: [], highlights: [src[1]] })
    expect(filterSources(src, 'launch').projects).toEqual([src[0]])
  })
  it('planErrorKey says why a save failed', () => {
    expect(planErrorKey(new RuntimeHttpError(400, 'source_not_found'))).toBe('error.code.source_not_found')
    expect(planErrorKey(new RuntimeHttpError(400, 'text_too_long'))).toBe('error.code.text_too_long')
    expect(planErrorKey(new RuntimeHttpError(400, 'text_must_be_text'))).toBe('error.code.text_must_be_text')
    expect(planErrorKey(new RuntimeHttpError(409, 'revision_conflict'))).toBe('error.conflict')
    expect(planErrorKey(new RuntimeHttpError(400, 'invalid_date'))).toBe('error.save')
    expect(planErrorKey(new Error('offline'))).toBe('error.save')
  })
})

describe('basisOf', () => {
  const projects = new Map([['ctx_1', 'Studio launch']])
  const highlights = [{ id: 'exc_1', quote: 'keep six months of runway before hiring' }]
  it('names the project unless the item already is the project', () => {
    expect(basisOf({ kind: 'PROJECT', ref: 'ctx_1' }, 'Ship the pricing page', projects, highlights)).toEqual({ kind: 'PROJECT', name: 'Studio launch' })
    expect(basisOf({ kind: 'PROJECT', ref: 'ctx_1' }, '  studio launch ', projects, highlights)).toBeNull()
    expect(basisOf({ kind: 'PROJECT', ref: 'ctx_gone' }, 'x', projects, highlights)).toEqual({ kind: 'unknown' })
  })
  it('carries the full quote of a highlight for the tooltip, and says when it is gone', () => {
    expect(basisOf({ kind: 'EXCERPT', ref: 'exc_1' }, 'Check runway', projects, highlights)).toEqual({ kind: 'EXCERPT', id: 'exc_1', quote: 'keep six months of runway before hiring' })
    expect(basisOf({ kind: 'EXCERPT', ref: 'exc_9' }, 'x', projects, highlights)).toEqual({ kind: 'unknown' })
  })
})
