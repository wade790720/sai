/**
 * @vitest-environment happy-dom
 *
 * Terrain peak height uses maturity with a small-sample cap (Owner Q6 / SAI-336).
 */
import { describe, expect, it } from 'vitest'
import { knowledgeStock, terrainPeakHeight, MATURITY_MIN_SAMPLE } from './starMetrics'

describe('terrain metrics from shared starMetrics', () => {
  it('uses stock for mountain area inputs', () => {
    expect(knowledgeStock({ id: 'a', confirmedConcepts: 2, evidencedClaims: 1, uniqueSources: 3 })).toBe(6)
  })

  it('empty domain stays a low foothill and marks 資料不足', () => {
    const empty = terrainPeakHeight(0, 0, 0)
    expect(empty.maturity).toBeNull()
    expect(empty.insufficient).toBe(true)
    expect(empty.peak).toBe(0.12)
  })

  it('caps a 100% mature one-claim domain so it cannot look like a tall peak', () => {
    const one = terrainPeakHeight(1, 1, 0)
    expect(one.maturity).toBe(1)
    expect(one.insufficient).toBe(true)
    expect(one.peak).toBeLessThan(0.5)
  })

  it('sparse (1–3 domains worth of claims) still draws a readable foothill', () => {
    const sparse = terrainPeakHeight(2, 2, 0)
    expect(sparse.insufficient).toBe(true)
    expect(sparse.peak).toBeGreaterThanOrEqual(0.12)
    expect(sparse.peak).toBeLessThan(0.8)
  })

  it('allows a tall peak only when the sample clears the small-sample gate', () => {
    expect(MATURITY_MIN_SAMPLE).toBe(3)
    const ok = terrainPeakHeight(4, 4, 1)
    expect(ok.insufficient).toBe(false)
    expect(ok.maturity).toBeCloseTo(0.8)
    expect(ok.peak).toBeCloseTo(0.8)
  })

  it('heavy sample with many candidates lowers the peak without the small-sample cap', () => {
    const heavy = terrainPeakHeight(6, 6, 14)
    expect(heavy.insufficient).toBe(false)
    expect(heavy.peak).toBeCloseTo(0.3)
  })
})
