/** @vitest-environment happy-dom */
import { describe, expect, it } from 'vitest'
import type { DailyLetter } from '../../lib/runtimeApi'
import { markSeen, orbLine, orbState, readSeen, unseenOf, writeSeen, type Seen } from './orbState'

const none = { letter: false, pending: 0 }
const letter = (status: DailyLetter['status'], date = '2026-11-16') => ({ status, date }) as DailyLetter
const fresh: Seen = { v: 1, letter: '', pending: [] }

describe('orb state from real events', () => {
  it('is idle when nothing happens', () => {
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, none)).toBe('idle')
  })

  it('thinks from the send until the runtime reports the answer', () => {
    for (const phase of [-1, 0, 1, 2, 3]) expect(orbState({ revealing: false, reasoning: true, phase }, none)).toBe('think')
  })

  it('answers while the runtime is writing the answer', () => {
    expect(orbState({ revealing: false, reasoning: true, phase: 4 }, none)).toBe('answer')
  })

  it('answers while the chat reveals the answer, over something new, until the reveal ends', () => {
    expect(orbState({ revealing: true, reasoning: false, phase: -1 }, { letter: true, pending: 2 })).toBe('answer')
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, { letter: true, pending: 0 })).toBe('new')
  })

  it('goes back to idle when the turn ends or fails', () => {
    expect(orbState({ revealing: false, reasoning: true, phase: -2 }, none)).toBe('idle')
    expect(orbState({ revealing: false, reasoning: false, phase: 4 }, none)).toBe('idle')
  })

  it('a running turn wins over something new', () => {
    expect(orbState({ revealing: false, reasoning: true, phase: 0 }, { letter: true, pending: 2 })).toBe('think')
  })

  it('shows new for an unread written letter, not for a failed or empty one', () => {
    expect(unseenOf(letter('written'), null, fresh).letter).toBe(true)
    expect(unseenOf(letter('failed'), null, fresh).letter).toBe(false)
    expect(unseenOf(letter('empty'), null, fresh).letter).toBe(false)
    expect(unseenOf('loading', null, fresh).letter).toBe(false)
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, unseenOf(letter('written'), null, fresh))).toBe('new')
  })

  it('counts pending knowledge the person has not seen listed', () => {
    expect(unseenOf('error', [{ id: 'a' }, { id: 'b' }], { v: 1, letter: '', pending: ['a'] }).pending).toBe(1)
    expect(unseenOf('error', null, fresh).pending).toBe(0)
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, { letter: false, pending: 1 })).toBe('new')
  })

  it('goes back to idle once seen', () => {
    const pending = [{ id: 'a' }]
    const seen = markSeen(fresh, { letter: letter('written'), pending })
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, unseenOf(letter('written'), pending, seen))).toBe('idle')
    // A letter written on another day is new again.
    expect(unseenOf(letter('written', '2026-11-17'), pending, seen).letter).toBe(true)
  })

  it('the review panel sees pending knowledge but not the letter', () => {
    const seen = markSeen(fresh, { pending: [{ id: 'a' }] })
    expect(unseenOf(letter('written'), [{ id: 'a' }], seen)).toEqual({ letter: true, pending: 0 })
  })

  it('names what is new in the sidebar line', () => {
    expect(orbLine('new', { letter: true, pending: 3 })).toEqual(['newLetter'])
    expect(orbLine('new', { letter: false, pending: 3 })).toEqual(['newPending', { count: 3 }])
    expect(orbLine('think', none)).toEqual(['think'])
  })

  it('stores what was seen with a version and ignores what it cannot read', () => {
    localStorage.setItem('sai-orb-seen', 'not json')
    expect(readSeen()).toEqual(fresh)
    writeSeen({ v: 1, letter: '2026-11-16', pending: ['a'] })
    expect(readSeen()).toEqual({ v: 1, letter: '2026-11-16', pending: ['a'] })
    localStorage.removeItem('sai-orb-seen')
  })
})
