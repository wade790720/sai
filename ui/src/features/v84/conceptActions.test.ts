import { describe, expect, it } from 'vitest'
import type { Excerpt, KnowledgeCandidate, PersonalWorldGraph } from '../../lib/runtimeApi'
import { buildKnowledgeIndex } from '../sai-home/knowledge/model'
import { attachTargets, conceptRegions, conceptRoute, highlightsFor, mergeTargets } from './conceptActions'

const concept = (id: string, title = id): KnowledgeCandidate =>
  ({ id, kind: 'CONCEPT', status: 'CANDIDATE', title, created_at: '2026-10-01T00:00:00Z', payload: { id: `concept.${id}` } })
const domain = (id: string, label: string) =>
  ({ id, label, lifecycle: 'CANDIDATE', observation_count: 1, explicit_user_named: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const placement = (knowledge_ref: string, domain_ref: string, lifecycle = 'CANDIDATE') =>
  ({ id: `p.${knowledge_ref}.${domain_ref}`, knowledge_ref, domain_ref, lifecycle, observation_count: 1, explicit: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const hl = (id: string, concept_ref: string | null) => ({ id, filing: { concept_ref, status: null, origin: null } }) as unknown as Excerpt

const ix = buildKnowledgeIndex({
  universe: { candidates: [concept('a', '定價'), concept('b', '招募'), concept('loose', '雜項')] },
  graph: { domains: [domain('d1', '商業'), domain('d2', '人'), domain('d3', '營運')], placements: [placement('a', 'd1'), placement('a', 'd2'), placement('a', 'd3', 'REJECTED'), placement('b', 'd2')] } as unknown as Pick<PersonalWorldGraph, 'domains' | 'placements'>,
  highlights: [], unplacedLabel: '未歸屬',
})

describe('the concept panel on the star map', () => {
  it('lists every 區域 a concept is in, and a detached one is gone', () => {
    expect(conceptRegions(ix, 'a').map((r) => [r.domainId, r.placementIds])).toEqual([['d1', ['p.a.d1']], ['d2', ['p.a.d2']]])
    expect(conceptRegions(ix, 'loose')).toEqual([])
  })

  it('keeps both rows when one 區域 places a concept by its store id and by its payload id, so 移出 detaches both', () => {
    const twice = buildKnowledgeIndex({
      universe: { candidates: [concept('a', '定價')] },
      graph: { domains: [domain('d1', '商業')], placements: [placement('a', 'd1'), placement('concept.a', 'd1')] } as unknown as Pick<PersonalWorldGraph, 'domains' | 'placements'>,
      highlights: [], unplacedLabel: '未歸屬',
    })
    expect(conceptRegions(twice, 'a')).toEqual([{ domainId: 'd1', label: '商業', placementIds: ['p.a.d1', 'p.concept.a.d1'] }])
  })

  it('offers only the 區域 the concept is not in', () => {
    expect(attachTargets(ix, 'a').map((d) => d.id)).toEqual(['d3'])
    expect(attachTargets(ix, 'loose').map((d) => d.id).sort()).toEqual(['d1', 'd2', 'd3'])
  })

  it('offers nothing to add when the only 區域 already holds the concept', () => {
    const one = buildKnowledgeIndex({
      universe: { candidates: [concept('a')] },
      graph: { domains: [domain('d1', '商業')], placements: [placement('a', 'd1')] } as unknown as Pick<PersonalWorldGraph, 'domains' | 'placements'>,
      highlights: [], unplacedLabel: '未歸屬',
    })
    expect(attachTargets(one, 'a')).toEqual([])
    expect(mergeTargets(one, 'a')).toEqual([])
  })

  it('merges into any other concept, by name', () => {
    expect(mergeTargets(ix, 'a').map((c) => c.label)).toEqual(['招募', '雜項'].sort((x, y) => x.localeCompare(y)))
  })

  it('finds highlights filed by store id or by payload id', () => {
    const canon = new Map([['a', 'a'], ['concept.a', 'a'], ['b', 'b'], ['concept.b', 'b']])
    const items = [hl('h1', 'a'), hl('h2', 'concept.a'), hl('h3', 'concept.b'), hl('h4', null)]
    expect(highlightsFor(items, canon, 'a').map((h) => h.id)).toEqual(['h1', 'h2'])
    expect(highlightsFor(items, canon, 'loose')).toEqual([])
  })

  it('routes to the concept page when drawn, else to its 區域, else to the map', () => {
    expect(conceptRoute(ix, new Set(['a']), 'a')).toBe('topic:rc_a')
    expect(conceptRoute(ix, new Set(), 'a')).toBe('district:d1')
    expect(conceptRoute(ix, new Set(), 'loose')).toBe('city')
    expect(conceptRoute(null, new Set(), 'gone')).toBe('city')
  })
})
