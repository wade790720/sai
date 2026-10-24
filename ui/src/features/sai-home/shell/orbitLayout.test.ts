import { expect, it } from 'vitest'
import { fitView, toggleExpanded } from './orbitLayout'

it('fits the collapsed orbit: about 1.0 at 1030px high with the answer card open, smaller on a small window', () => {
  expect(fitView(1920, 1030, true).k).toBeGreaterThan(0.98)
  expect(fitView(1920, 1030, true).k).toBeLessThanOrEqual(1.05)
  expect(fitView(1920, 1030, true).k).toBe(fitView(1920, 1030, false).k) // on a wide window the height limits, not the card
  expect(fitView(1366, 768, true).k).toBeLessThan(fitView(1366, 768, false).k)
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
