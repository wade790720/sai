import { describe, expect, it } from 'vitest'
import type { KnowledgeCandidate, PersonalWorldGraph } from '../../../lib/runtimeApi'
import { buildKnowledgeIndex, UNPLACED } from '../../sai-home/knowledge/model'
import { conceptLinks, regionConcepts } from './conceptLinks'

const cand = (id: string, kind: string, extra: Partial<KnowledgeCandidate> = {}): KnowledgeCandidate =>
  ({ id, kind, status: 'CANDIDATE', title: id, created_at: '2026-10-01T00:00:00Z', payload: {}, ...extra })
const relation = (id: string, from: string, to: string, extra: Partial<KnowledgeCandidate> = {}) =>
  cand(id, 'RELATION', { payload: { source_ref: from, target_ref: to, relation_type: 'SUPPORTS', status: 'HYPOTHESIZED', notes: '兩者都在說怕輸' }, ...extra })
const domain = (id: string) => ({ id, label: id, lifecycle: 'CANDIDATE', observation_count: 1, explicit_user_named: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const placement = (knowledge_ref: string, domain_ref: string) =>
  ({ id: `p.${knowledge_ref}.${domain_ref}`, knowledge_ref, domain_ref, lifecycle: 'CANDIDATE', observation_count: 1, explicit: false, formation_reason: '', origin_mix: {}, independence_groups: [] })

const ix = buildKnowledgeIndex({
  universe: { candidates: [
    cand('a', 'CONCEPT'), cand('b', 'CONCEPT'), cand('c', 'CONCEPT'), cand('loose', 'CONCEPT'),
    relation('r-same', 'a', 'c', { status: 'CONFIRMED' }),
    relation('r-cross', 'a', 'b'),
    relation('r-loose', 'b', 'loose'),
    relation('r-shared', 'c', 'b'),
    relation('r-gone', 'a', 'b', { status: 'REJECTED' }),
  ] } as never,
  graph: { domains: [domain('dom_1'), domain('dom_2')], placements: [placement('a', 'dom_1'), placement('b', 'dom_2'), placement('c', 'dom_1'), placement('c', 'dom_2')] } as unknown as Pick<PersonalWorldGraph, 'domains' | 'placements'>,
  highlights: [],
  unplacedLabel: '未歸屬',
})

describe('concept links on the star map', () => {
  it('lists a concept in every region it is placed in', () => {
    const regions = regionConcepts(ix)
    expect(regions.get('dom_1')?.map((c) => c.id)).toEqual(['a', 'c'])
    expect(regions.get('dom_2')?.map((c) => c.id).sort()).toEqual(['b', 'c'])
    expect(regions.get(UNPLACED)?.map((c) => c.id)).toEqual(['loose'])
  })

  it('makes one link per live relation, cross-region first, with status and basis', () => {
    const links = conceptLinks(ix, new Set())
    expect(links.map((l) => [l.id, l.cross, l.confirmed])).toEqual([['r-cross', true, false], ['r-same', false, true], ['r-loose', false, false], ['r-shared', false, false]])
    expect(links[0]).toMatchObject({ fromRegion: 'dom_1', toRegion: 'dom_2', type: 'SUPPORTS', status: 'HYPOTHESIZED', notes: '兩者都在說怕輸' })
  })

  it('draws a link inside a region both ends share, and an end in 未歸屬 makes no cross-region link', () => {
    const links = conceptLinks(ix, new Set())
    expect(links.find((l) => l.id === 'r-shared')).toMatchObject({ fromRegion: 'dom_2', toRegion: 'dom_2', cross: false })
    expect(links.find((l) => l.id === 'r-loose')).toMatchObject({ fromRegion: 'dom_2', toRegion: UNPLACED, cross: false })
  })

  it('leaves out a link the person rejected here', () => {
    expect(conceptLinks(ix, new Set(['r-cross'])).map((l) => l.id)).toEqual(['r-same', 'r-loose', 'r-shared'])
  })
})

describe('a concept with no placement of its own (SAI-554)', () => {
  const derived = buildKnowledgeIndex({
    universe: { candidates: [cand('d', 'CONCEPT'), cand('e', 'CONCEPT'), cand('own', 'CONCEPT'), relation('r-de', 'd', 'e')] } as never,
    graph: {
      domains: [domain('dom_1'), domain('dom_2')], placements: [placement('own', 'dom_2')],
      knowledge_nodes: [{ id: 'd', derived_region_ids: ['dom_1', 'dom_2'] }, { id: 'e', derived_region_ids: ['dom_2'] }, { id: 'own', derived_region_ids: [] }],
    } as unknown as Pick<PersonalWorldGraph, 'domains' | 'placements' | 'knowledge_nodes'>,
    highlights: [],
    unplacedLabel: '未歸屬',
  })

  it('shows in every region its sources sit in, with no placement to detach', () => {
    const regions = regionConcepts(derived)
    expect(regions.get('dom_1')?.map((c) => c.id)).toEqual(['d'])
    expect(regions.get('dom_2')?.map((c) => c.id).sort()).toEqual(['d', 'e', 'own'])
    expect(regions.has(UNPLACED)).toBe(false)
    expect(derived.concept.get('d')).toMatchObject({ domainId: 'dom_1', regions: ['dom_1', 'dom_2'], placements: [] })
  })

  it('draws a link inside a region the two ends share through their sources', () => {
    expect(conceptLinks(derived, new Set()).find((l) => l.id === 'r-de')).toMatchObject({ fromRegion: 'dom_2', toRegion: 'dom_2', cross: false })
  })
})
