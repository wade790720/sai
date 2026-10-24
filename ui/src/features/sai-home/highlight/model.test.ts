import { describe, expect, it } from 'vitest'
import { RuntimeHttpError } from '../../../lib/runtimeApi'
import { pickerRows, saveErrorKey, type ConceptOption } from './model'

const c = (id: string, label: string, confirmed = true, domainId?: string): ConceptOption => ({ id, label, confirmed, domainId })
const domains = [{ id: 'w', label: 'Work' }, { id: 'p', label: 'Play' }]

describe('pickerRows', () => {
  const concepts = [
    c('1', 'Product strategy', true, 'w'), c('2', 'Strategy games', false, 'p'),
    c('3', 'Go-to-market strategy', true, 'w'), c('4', '定價策略', false), c('5', 'Pricing', true, 'gone'),
    ...Array.from({ length: 20 }, (_, i) => c(`s${i}`, `Some strategy ${i}`, false)),
  ]

  it('without a query: Unfiled, Sai suggestion, then every domain with its concepts and a "+ New concept" row; no domain last', () => {
    const rows = pickerRows({ concepts: concepts.slice(0, 5), domains, suggestion: c('5', 'Pricing'), query: '' })
    expect(rows.map((r) => `${r.kind}:${r.id ?? r.domainId ?? '-'}`)).toEqual([
      'unfiled:-', 'sai:5',
      'match:2', 'new:p',
      'match:3', 'match:1', 'new:w',
      'match:4', 'match:5', 'new:-',
    ])
    expect(rows.filter((r) => r.kind === 'new').map((r) => r.group)).toEqual(['Play', 'Work', undefined])
  })

  it('with a query: at most 8 matches, best match and confirmed first, only the domains that matched', () => {
    const rows = pickerRows({ concepts, domains, suggestion: null, query: '  STRAT ' })
    expect(rows[0].kind).toBe('unfiled')
    const matches = rows.filter((r) => r.kind === 'match')
    expect(matches).toHaveLength(8)
    // "Strategy games" starts with the query; the word-start matches follow, confirmed first.
    expect(matches.map((r) => r.id).slice(0, 3)).toEqual(['2', '1', '3'])
    expect(rows.filter((r) => r.kind === 'new').map((r) => r.domainId)).toEqual(['p', 'w', undefined])
  })

  it('matches CJK labels by substring; with no match every domain still offers "+ New concept"', () => {
    expect(pickerRows({ concepts, domains, suggestion: null, query: '策略' }).map((r) => r.id)).toEqual([null, '4', null])
    const none = pickerRows({ concepts, domains, suggestion: null, query: 'zzz' })
    expect(none.map((r) => `${r.kind}:${r.domainId ?? '-'}`)).toEqual(['unfiled:-', 'new:p', 'new:w', 'new:-'])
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
