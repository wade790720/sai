import { describe, expect, it } from 'vitest'
import { RuntimeHttpError, type Excerpt } from '../../../lib/runtimeApi'
import { pickerRows, recentConcepts, saveErrorKey, type ConceptOption } from './model'

const c = (id: string, label: string, confirmed = true, domain?: string): ConceptOption => ({ id, label, confirmed, domain })
const ex = (id: string, at: string, ref: string | null, label = ''): Excerpt =>
  ({ id, created_at: at, filing: { concept_ref: ref, label, status: null, origin: null } }) as unknown as Excerpt

describe('recentConcepts', () => {
  it('lists the newest highlights first, each concept once, at most 5', () => {
    const items = [
      ex('a', '2026-01-01', 'k1'), ex('b', '2026-01-05', 'k2'), ex('c', '2026-01-04', 'k1'),
      ex('d', '2026-01-03', null), ex('e', '2026-01-02', 'k3'), ex('f', '2026-01-06', 'k4'),
      ex('g', '2026-01-07', 'k5'), ex('h', '2026-01-08', 'k6', 'Gone'),
    ]
    const out = recentConcepts(items, [c('k1', 'One'), c('k2', 'Two', false)])
    expect(out.map((x) => x.id)).toEqual(['k6', 'k5', 'k4', 'k2', 'k1'])
    expect(out[0]).toEqual({ id: 'k6', label: 'Gone', confirmed: true })
    expect(out[3].confirmed).toBe(false)
  })
})

describe('pickerRows', () => {
  const concepts = [
    c('1', 'Product strategy', true, 'Work'), c('2', 'Strategy games', false, 'Play'),
    c('3', 'Go-to-market strategy', true, 'Work'), c('4', '定價策略', false), c('5', 'Pricing'),
    ...Array.from({ length: 20 }, (_, i) => c(`s${i}`, `Some strategy ${i}`, false)),
  ]

  it('without a query: Unfiled, Sai suggestion, then recent without the suggestion', () => {
    const rows = pickerRows({ concepts, suggestion: c('5', 'Pricing'), recent: [c('5', 'Pricing'), c('1', 'Product strategy')], query: '' })
    expect(rows.map((r) => `${r.kind}:${r.id}`)).toEqual(['unfiled:null', 'sai:5', 'recent:1'])
  })

  it('with a query: Unfiled first, at most 8 matches, best match and confirmed first, grouped by domain', () => {
    const rows = pickerRows({ concepts, suggestion: null, recent: [], query: '  STRAT ' })
    expect(rows[0].kind).toBe('unfiled')
    const matches = rows.slice(1)
    expect(matches).toHaveLength(8)
    // "Strategy games" starts with the query; the word-start matches follow, confirmed first.
    expect(matches.map((r) => r.id).slice(0, 3)).toEqual(['2', '1', '3'])
    expect(matches.map((r) => r.group).slice(0, 3)).toEqual(['Play', 'Work', 'Work'])
    expect(matches.slice(3).every((r) => r.group === undefined)).toBe(true)
  })

  it('matches CJK labels by substring and returns only Unfiled when nothing matches', () => {
    expect(pickerRows({ concepts, suggestion: null, recent: [], query: '策略' }).map((r) => r.id)).toEqual([null, '4'])
    expect(pickerRows({ concepts, suggestion: null, recent: [], query: 'zzz' })).toHaveLength(1)
  })
})

describe('saveErrorKey', () => {
  it('maps each failure to its own sentence', () => {
    expect(saveErrorKey(new TypeError('Failed to fetch'))).toBe('error.unreachable')
    expect(saveErrorKey(new RuntimeHttpError(404, 'not_found'))).toBe('error.updateSai')
    expect(saveErrorKey(new RuntimeHttpError(404, null))).toBe('error.updateSai')
    expect(saveErrorKey(new RuntimeHttpError(404, 'message_not_found'))).toBe('error.sourceGone')
    expect(saveErrorKey(new RuntimeHttpError(400, 'quote_not_in_message'))).toBe('error.refused')
    expect(saveErrorKey(new RuntimeHttpError(400, 'unknown_concept'))).toBe('error.code.unknown_concept')
    expect(saveErrorKey(new RuntimeHttpError(400, 'invalid_anchor_range'))).toBe('error.invalid')
    expect(saveErrorKey(new RuntimeHttpError(409, 'revision_conflict'))).toBe('error.conflict')
    expect(saveErrorKey(new RuntimeHttpError(500, 'disk full'))).toBe('error.save')
  })
})
