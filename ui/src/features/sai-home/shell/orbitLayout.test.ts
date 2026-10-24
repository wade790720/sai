import { expect, it } from 'vitest'
import { fitView, litDots, MAX_DOTS, toggleExpanded } from './orbitLayout'

it('fits the collapsed orbit: about 1.0 at 1030px high with the answer card open, smaller on a small window', () => {
  expect(fitView(1920, 1030, true).k).toBeGreaterThan(0.98)
  expect(fitView(1920, 1030, true).k).toBeLessThanOrEqual(1.05)
  expect(fitView(1366, 768, true).k).toBeLessThan(fitView(1366, 768, false).k) // under 1400px the card shrinks the orb
  expect(fitView(1366, 768, true).x).toBe(0)
})

it('under 1400px with the card open, never shrinks the orb below 0.55', () => {
  expect(fitView(1300, 850, true).k).toBe(0.55) // the card covers the orb's right edge instead
  expect(fitView(1366, 768, true).k).toBeGreaterThanOrEqual(0.55)
  expect(fitView(1300, 850, false).k).toBeGreaterThan(0.55)
  expect(fitView(300, 300, false).k).toBe(0.3) // without the card, the old floor
})

it('keeps the scale and moves the orb left by half the card from 1400px wide', () => {
  for (const [w, h] of [[1400, 900], [1600, 950], [1920, 1030]]) {
    expect(fitView(w, h, true).k).toBe(fitView(w, h, false).k)
    expect(fitView(w, h, true).x).toBe(-465 / 2)
  }
  expect(fitView(1920, 1030, false).x).toBe(0)
  expect(fitView(800, 600, false).k).toBeLessThan(0.6)
  expect(fitView(300, 300, false).k).toBe(0.3)
})

it('expands one item per cluster', () => {
  let open = new Map<string, string>()
  open = toggleExpanded(open, 'knowledge', 'k-CONCEPT')
  open = toggleExpanded(open, 'memory', 'm-GOAL')
  expect([...open]).toEqual([['knowledge', 'k-CONCEPT'], ['memory', 'm-GOAL']])
  open = toggleExpanded(open, 'knowledge', 'k-CLAIM')
  expect(open.get('knowledge')).toBe('k-CLAIM')
  open = toggleExpanded(open, 'knowledge', 'k-CLAIM')
  expect(open.has('knowledge')).toBe(false)
  expect(open.get('memory')).toBe('m-GOAL')
})

it('lights a dot for each record touched in the last 60 days, lit first; undated records are dim', () => {
  const now = Date.parse('2026-10-24T12:00:00Z')
  expect(litDots(['2026-06-01T00:00:00Z', '2026-10-20T00:00:00Z', undefined, '2026-08-25T12:00:00Z'], now)).toEqual([true, true, false, false])
  expect(litDots([], now)).toEqual([])
  expect(litDots(Array(50).fill('2026-10-01T00:00:00Z'), now)).toHaveLength(MAX_DOTS)
})
