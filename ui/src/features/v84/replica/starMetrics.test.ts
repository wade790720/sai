/**
 * @vitest-environment happy-dom
 */
import { beforeEach, describe, expect, it } from 'vitest'
import {
  ORBIT_CAPACITY,
  ORBIT_RADII,
  assignOrbits,
  computeDomainMetrics,
  depthScore,
  knowledgeMaturity,
  knowledgeStock,
  loadDepthEvents,
  recordDepthEvent,
  saveDepthEvents,
} from './starMetrics'

beforeEach(() => { localStorage.clear() })

describe('knowledgeStock', () => {
  it('sums confirmed concepts, evidenced claims and unique sources', () => {
    expect(knowledgeStock({ id: 'a', confirmedConcepts: 2, evidencedClaims: 3, uniqueSources: 4 })).toBe(9)
  })
})

describe('depth and orbits', () => {
  it('weights openDistrict at 10% and decays with age', () => {
    const now = Date.parse('2026-11-11T00:00:00Z')
    const events = [
      { domainId: 'd1', kind: 'openDistrict' as const, at: '2026-11-11T00:00:00Z' },
      { domainId: 'd1', kind: 'cite' as const, at: '2026-11-11T00:00:00Z' },
    ]
    expect(depthScore('d1', events, now)).toBeCloseTo(0.5, 5)
    expect(depthScore('missing', events, now)).toBe(0)
  })

  it('puts higher depth nearer Sai and spills when a ring is full', () => {
    const many = Array.from({ length: ORBIT_CAPACITY + 2 }, (_, i) => ({ id: `d${i}`, depth: 10 - i }))
    const map = assignOrbits(many)
    expect(map.get('d0')?.orb).toBe(ORBIT_RADII[0])
    expect(map.get(`d${ORBIT_CAPACITY}`)?.orb).toBe(ORBIT_RADII[1])
    expect(assignOrbits([{ id: 'z', depth: 0 }]).get('z')?.orb).toBe(ORBIT_RADII[2])
  })

  it('computeDomainMetrics sets radius from stock and glow from activity', () => {
    saveDepthEvents([{ domainId: 'a', kind: 'confirm', at: new Date().toISOString() }])
    const [m] = computeDomainMetrics([
      { id: 'a', confirmedConcepts: 4, evidencedClaims: 1, uniqueSources: 2 },
      { id: 'b', confirmedConcepts: 0, evidencedClaims: 0, uniqueSources: 0 },
    ], loadDepthEvents())
    expect(m.stock).toBe(7)
    expect(m.radius).toBeGreaterThan(16)
    expect(m.glow).toBeGreaterThan(0.25)
    expect(m.orb).toBe(ORBIT_RADII[1]) // confirm weight 0.3 → mid ring until depth ≥ 0.4
    const [far] = computeDomainMetrics([{ id: 'b', confirmedConcepts: 0, evidencedClaims: 0, uniqueSources: 0 }], [])
    expect(far.orb).toBe(ORBIT_RADII[2])
  })
})

describe('maturity small-sample', () => {
  it('marks insufficient when the sample is tiny even if the ratio is 100%', () => {
    const one = knowledgeMaturity(1, 1, 0)
    expect(one.maturity).toBe(1)
    expect(one.insufficient).toBe(true)
    const enough = knowledgeMaturity(3, 3, 1)
    expect(enough.maturity).toBe(0.75)
    expect(enough.insufficient).toBe(false)
  })

  it('returns insufficient when the denominator is zero', () => {
    expect(knowledgeMaturity(0, 0, 0)).toEqual({ maturity: null, insufficient: true })
  })
})

describe('persistence', () => {
  it('records openDistrict events in localStorage for 365 days', () => {
    recordDepthEvent('dom-1', 'openDistrict', '2026-11-11T12:00:00Z')
    expect(loadDepthEvents()).toEqual([{ domainId: 'dom-1', kind: 'openDistrict', at: '2026-11-11T12:00:00Z' }])
  })
})
