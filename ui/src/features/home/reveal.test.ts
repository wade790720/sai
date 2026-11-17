/**
 * @vitest-environment happy-dom
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { REVEAL_CHARS_PER_SEC, REVEAL_MAX_MS, REVEAL_TICK_MS, createReveal, revealDuration } from './reveal'

let clock = 0
const now = () => clock
const advance = (ms: number) => { clock += ms; vi.advanceTimersByTime(ms) }

beforeEach(() => { vi.useFakeTimers(); clock = 0 })
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); document.body.className = ''; document.body.innerHTML = '' })

describe('answer reveal', () => {
  it('starts with one character shown, grows, and ends by itself when the last character shows', () => {
    const r = createReveal(now)
    const ends: boolean[] = []
    r.subscribe(() => ends.push(r.active()))
    r.start('a1', 60)
    expect(r.active()).toBe(true)
    expect(r.shown('a1')).toBe(1)
    advance(500)
    expect(r.shown('a1')).toBeGreaterThan(20)
    expect(r.shown('a1')).toBeLessThan(60)
    advance(1000 + REVEAL_TICK_MS)
    expect(r.active()).toBe(false)
    expect(r.shown('a1')).toBeNull()
    expect(ends.at(-1)).toBe(false)
  })

  it('caps a long answer', () => {
    expect(revealDuration(REVEAL_CHARS_PER_SEC)).toBe(1000)
    expect(revealDuration(100_000)).toBe(REVEAL_MAX_MS)
    const r = createReveal(now)
    r.start('long', 100_000)
    advance(REVEAL_MAX_MS + REVEAL_TICK_MS)
    expect(r.active()).toBe(false)
  })

  it('a skip shows the whole answer at once and ends the answer state', () => {
    const r = createReveal(now)
    r.start('a1', 120)
    advance(100)
    r.finish()
    expect(r.active()).toBe(false)
    expect(r.shown('a1')).toBeNull()
    advance(5000)
    expect(r.active()).toBe(false)
  })

  it('reduced motion: no reveal, full text at once', () => {
    vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('reduce') }))
    const r = createReveal(now)
    r.start('a1', 120)
    expect(r.active()).toBe(false)
    expect(r.shown('a1')).toBeNull()
  })

  it("the app's own 減少動態 switch counts as reduced motion", () => {
    document.body.innerHTML = '<div class="v84r rm"></div>'
    const r = createReveal(now)
    r.start('a1', 120)
    expect(r.active()).toBe(false)
  })

  it('a new answer replaces the one revealing; the old one shows in full', () => {
    const r = createReveal(now)
    r.start('a1', 120)
    advance(200)
    r.start('a2', 120)
    expect(r.shown('a1')).toBeNull()
    expect(r.shown('a2')).toBe(1)
    advance(2000 + REVEAL_TICK_MS)
    expect(r.active()).toBe(false)
  })

  it('an empty answer does not reveal', () => {
    const r = createReveal(now)
    r.start('a1', 0)
    expect(r.active()).toBe(false)
  })
})
