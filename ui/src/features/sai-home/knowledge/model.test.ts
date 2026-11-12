import { describe, expect, it } from 'vitest'
import type { Excerpt, KnowledgeCandidate, PersonalWorldGraph } from '../../../lib/runtimeApi'
import { buildKnowledgeIndex, HIGHLIGHT_LIMIT, isEmptyKnowledge, movePlan, moveTargets, sourceNames, UNIVERSE_LIMIT, UNPLACED, type KnowledgeInput } from './model'
import { CAP, moreId, relatedConcepts, sceneConcept, sceneDomain, sceneUniverse, MORE_DOMAINS } from './scenes'

const cand = (id: string, kind: string, extra: Partial<KnowledgeCandidate> = {}): KnowledgeCandidate =>
  ({ id, kind, status: 'CANDIDATE', title: id, created_at: '2026-10-01T00:00:00Z', payload: {}, ...extra })
const concept = (id: string, extra: Partial<KnowledgeCandidate> = {}) => cand(id, 'CONCEPT', { payload: { id: `concept.${id}` }, ...extra })
const hl = (id: string, concept_ref: string | null): Excerpt => ({
  id, quote: `quote ${id}`, note: '', intent: 'INSIGHT', anchor: { kind: 'CHAT', thread_id: 't', message_id: 'm', start: 0, end: 1 } as unknown as Excerpt['anchor'],
  quote_origin: 'SAI_REPLY', source_state: 'AVAILABLE', filing: { concept_ref, status: null, origin: null }, links: [],
  created_at: '2026-10-02T00:00:00Z', updated_at: '2026-10-02T00:00:00Z', revision: 1, status: 'ACTIVE',
})
const domain = (id: string, label: string, lifecycle = 'CANDIDATE') =>
  ({ id, label, lifecycle, observation_count: 1, explicit_user_named: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const placement = (knowledge_ref: string, domain_ref: string, lifecycle = 'CANDIDATE') =>
  ({ id: `p.${knowledge_ref}.${domain_ref}`, knowledge_ref, domain_ref, lifecycle, observation_count: 1, explicit: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const graph = (domains: ReturnType<typeof domain>[], placements: ReturnType<typeof placement>[]) =>
  ({ domains, placements } as unknown as Pick<PersonalWorldGraph, 'domains' | 'placements'>)
const build = (p: Partial<KnowledgeInput>) => buildKnowledgeIndex({ universe: null, graph: null, highlights: [], unplacedLabel: 'Unplaced', ...p })
const more = (n: number) => `+${n}`

describe('buildKnowledgeIndex', () => {
  it('is honestly empty with no data, and draws no domain', () => {
    const ix = build({ universe: { candidates: [] }, graph: graph([], []) })
    expect(isEmptyKnowledge(ix)).toBe(true)
    expect(ix.domains).toEqual([])
    expect(sceneUniverse(ix, more).nodes.filter((n) => n.kind !== 'core')).toEqual([])
  })

  it('keeps highlights when there is no Knowledge: all of them are unfiled', () => {
    const ix = build({ highlights: [hl('h1', null), hl('h2', 'concept.gone')] })
    expect(isEmptyKnowledge(ix)).toBe(true)
    expect(ix.totals.highlights).toBe(2)
    expect(ix.unfiled.map((h) => h.id)).toEqual(['h1', 'h2'])
  })

  it('puts concepts without a domain in one Unplaced group, last', () => {
    const ix = build({
      universe: { candidates: [concept('a', { metadata: { revision: 2 } }), concept('b'), concept('c', { status: 'CONFIRMED', lifecycle: 'CONFIRMED' })] },
      graph: graph([domain('d1', 'Pricing')], [placement('a', 'd1')]),
    })
    expect(ix.domains.map((d) => d.id)).toEqual(['d1', UNPLACED])
    expect([ix.concept.get('a')!.revision, ix.concept.get('b')!.revision]).toEqual([2, 0])
    expect(ix.domain.get(UNPLACED)!.concepts.map((c) => c.id).sort()).toEqual(['b', 'c'])
    expect(ix.concept.get('c')!.lifecycle).toBe('CONFIRMED')
    expect(ix.concept.get('b')!.lifecycle).toBe('CANDIDATE')
    expect(ix.totals).toMatchObject({ concepts: 3, confirmed: 1, domains: 1 })
  })

  it('drops a concept after it is merged into another', () => {
    const ix = build({
      universe: {
        candidates: [
          concept('keep', { title: '定價' }),
          concept('drop', { title: '定价', metadata: { merged_into: 'keep' } }),
        ],
      },
      graph: graph([], []),
    })
    expect([...ix.concept.keys()]).toEqual(['keep'])
    expect(ix.totals.concepts).toBe(1)
  })

  it('excludes REJECTED candidates, rejected placements and growth-event records', () => {
    const ix = build({
      universe: {
        candidates: [
          concept('a'), concept('x', { status: 'REJECTED' }),
          cand('r1', 'RELATION', { status: 'REJECTED', payload: { source_ref: 'a', target_ref: 'a' } }),
          cand('re', 'REINFORCEMENT', { payload: { target_ref: 'a' } }),
          cand('ev-ch', 'EVIDENCE', { payload: { target_ref: 'a', stance: 'CHALLENGES', summary: 's' } }),
        ],
      },
      graph: graph([domain('d1', 'One'), domain('d2', 'Gone', 'REJECTED')], [placement('a', 'd2'), placement('a', 'd1', 'REJECTED')]),
    })
    expect([...ix.concept.keys()]).toEqual(['a'])
    expect(ix.relations).toEqual([])
    expect(ix.evidence.size).toBe(0)
    expect(ix.domainOf.get('a')).toBe(UNPLACED)
    expect(ix.domain.has('d2')).toBe(false)
  })

  it('resolves refs by payload id and ignores a universe CLAIM row', () => {
    const ix = build({
      universe: {
        candidates: [
          concept('a'), concept('b'),
          cand('rel', 'RELATION', { payload: { source_ref: 'concept.a', target_ref: 'b', relation_type: 'SUPPORTS' } }),
          cand('cl', 'CLAIM', { payload: { statement: 'A claim', sources: [{ cite_id: 'c1', host: 'example.org', url: 'https://example.org/x' }] } }),
          cand('tie', 'RELATION', { payload: { source_ref: 'cl', target_ref: 'concept.a' } }),
          cand('ev', 'EVIDENCE', { payload: { target_ref: 'cl', stance: 'SUPPORTS', summary: 'seen' }, source_refs: ['thread:1'] }),
          cand('ev2', 'EVIDENCE', { payload: { target_ref: 'concept.b', stance: 'QUALIFIES', summary: 'direct' } }),
          cand('loose', 'CLAIM', { payload: { statement: 'Loose', sources: [] } }),
        ],
      },
    })
    expect(ix.relationsOf.get('a')!.map((r) => r.id)).toEqual(['rel'])
    expect(ix.claim.size).toBe(0)
    expect(ix.claimsOf.size).toBe(0)
    expect(ix.looseClaims).toEqual([])
    expect(ix.evidenceOf.has('cl')).toBe(false)
    expect(ix.evidenceOf.get('b')!.map((e) => e.id)).toEqual(['ev2'])
    expect(ix.counts(UNPLACED)).toMatchObject({ concepts: 2, claims: 0, evidence: 1 })
    const l2 = sceneConcept(ix, 'a', more)
    expect(l2.nodes.filter((n) => n.kind === 'claim')).toEqual([])
    expect(l2.nodes.map((n) => n.id)).toEqual(expect.arrayContaining(['b']))
    expect(l2.nodes.map((n) => n.id)).not.toContain('cl')
    expect(l2.nodes.map((n) => n.id)).not.toContain('ev')
  })

  it('counts highlights per concept and per domain, and the rest as unfiled', () => {
    const ix = build({
      universe: { candidates: [concept('a'), concept('b'), concept('c')] },
      graph: graph([domain('d1', 'One')], [placement('a', 'd1'), placement('b', 'd1')]),
      highlights: [hl('h1', 'a'), hl('h2', 'concept.a'), hl('h3', 'b'), hl('h4', 'c'), hl('h5', null), hl('h6', 'not-on-map')],
    })
    expect(ix.highlightsOf.get('a')!.length).toBe(2)
    expect(ix.counts('d1').highlights).toBe(3)
    expect(ix.counts(UNPLACED).highlights).toBe(1)
    expect(ix.unfiled.map((h) => h.id)).toEqual(['h5', 'h6'])
    // Every highlight is in exactly one place.
    const placed = [...ix.highlightsOf.values()].reduce((n, l) => n + l.length, 0)
    expect(placed + ix.unfiled.length).toBe(ix.totals.highlights)
  })

  it('says a galaxy is confirmed only when it is ACTIVE, and skips PROPOSED galaxies', () => {
    const gal = (id: string, status: string) => ({ id, label: id, status })
    const assigned = (id: string, galaxy_id: string) => concept(id, { placement: { galaxy_id, method: 'assigned' } })
    const ix = build({
      universe: { candidates: [assigned('a', 'g.active'), assigned('b', 'g.seed'), assigned('c', 'g.proposed')], universe: { galaxies: [gal('g.active', 'ACTIVE'), gal('g.seed', 'SEED'), gal('g.proposed', 'PROPOSED')] } },
    })
    expect(ix.domain.get('g.active')!.lifecycle).toBe('CONFIRMED')
    expect(ix.domain.get('g.seed')!.lifecycle).toBe('CANDIDATE')
    expect(ix.domain.has('g.proposed')).toBe(false)
    expect(ix.domainOf.get('c')).toBe(UNPLACED)
  })

  it('resolves a placement made with the payload id', () => {
    const ix = build({ universe: { candidates: [concept('a')] }, graph: graph([domain('d1', 'One')], [placement('concept.a', 'd1')]) })
    expect(ix.domainOf.get('a')).toBe('d1')
  })

  it('does not count relations or evidence whose target is not in the list', () => {
    const ix = build({
      universe: {
        candidates: [
          concept('a'),
          cand('r-gone', 'RELATION', { payload: { source_ref: 'a', target_ref: 'concept.past-the-limit' } }),
          cand('e-gone', 'EVIDENCE', { payload: { target_ref: 'missing', stance: 'SUPPORTS', summary: 's' } }),
        ],
      },
    })
    expect(ix.totals).toMatchObject({ relations: 0, evidence: 0 })
  })

  it('flags the runtime limits', () => {
    const full = build({ universe: { candidates: Array.from({ length: UNIVERSE_LIMIT }, (_, i) => concept(`c${i}`)) }, highlights: Array.from({ length: HIGHLIGHT_LIMIT }, (_, i) => hl(`h${i}`, null)) })
    expect(full.capped).toEqual({ knowledge: true, highlights: true })
    expect(build({ universe: { candidates: [concept('a')] } }).capped).toEqual({ knowledge: false, highlights: false })
  })

  it('lists each related concept once and skips self-relations', () => {
    const ix = build({
      universe: {
        candidates: [
          concept('a'), concept('b'),
          cand('r1', 'RELATION', { payload: { source_ref: 'a', target_ref: 'b', relation_type: 'SUPPORTS' } }),
          cand('r2', 'RELATION', { payload: { source_ref: 'b', target_ref: 'a', relation_type: 'RELATED_TO' } }),
          cand('r3', 'RELATION', { payload: { source_ref: 'a', target_ref: 'concept.a' } }),
        ],
      },
    })
    expect(relatedConcepts(ix, 'a').map((r) => r.other)).toEqual(['b'])
    expect(sceneConcept(ix, 'a', more).nodes.filter((n) => n.id === 'b').length).toBe(1)
  })
})

describe('aggregation at scale', () => {
  const many = (n: number, prefix: string) => Array.from({ length: n }, (_, i) => concept(`${prefix}${i}`))

  it('caps drawn concepts at L1 and summarises the rest in one node', () => {
    const ix = build({ universe: { candidates: many(1000, 'c') }, highlights: Array.from({ length: 1000 }, (_, i) => hl(`h${i}`, `c${i % 1000}`)) })
    const l1 = sceneDomain(ix, UNPLACED, more)
    const concepts = l1.nodes.filter((n) => n.kind === 'concept')
    expect(concepts.length).toBe(CAP.concepts - 1)
    const rest = l1.nodes.find((n) => n.id === moreId(UNPLACED))!
    expect(rest.label).toBe(`+${1000 - CAP.concepts + 1}`)
    expect(ix.counts(UNPLACED)).toMatchObject({ concepts: 1000, highlights: 1000 })
  })

  it('caps drawn domains at L0', () => {
    const cs = many(60, 'k')
    const ds = cs.map((_, i) => domain(`d${i}`, `Domain ${i}`))
    const ix = build({ universe: { candidates: cs }, graph: graph(ds, cs.map((c, i) => placement(c.id, `d${i}`))) })
    const l0 = sceneUniverse(ix, more)
    expect(l0.nodes.filter((n) => n.kind === 'domain').length).toBe(CAP.domains - 1)
    expect(l0.nodes.find((n) => n.id === MORE_DOMAINS)!.label).toBe(`+${60 - CAP.domains + 1}`)
  })

  it('caps evidence and sources at L2, and a universe CLAIM row adds no claim', () => {
    const claims = Array.from({ length: 30 }, (_, i) => cand(`cl${i}`, 'CLAIM', { payload: { statement: `claim ${i}`, sources: [{ cite_id: `s${i}`, url: `https://s${i}.org` }] } }))
    const evs = Array.from({ length: 20 }, (_, i) => cand(`e${i}`, 'EVIDENCE', {
      payload: { target_ref: 'a', stance: 'SUPPORTS', summary: `e${i}` }, source_refs: [`src:${i}a`, `src:${i}b`],
    }))
    const ix = build({ universe: { candidates: [concept('a'), ...claims, ...evs] } })
    expect(ix.totals.claims).toBe(0)
    const l2 = sceneConcept(ix, 'a', more)
    expect(l2.nodes.filter((n) => n.kind === 'claim')).toEqual([])
    expect(l2.nodes.filter((n) => n.kind === 'evidence').length).toBe(CAP.evidence)
    expect(l2.nodes.filter((n) => n.kind === 'source').length).toBe(CAP.sources - 1)
    expect(l2.nodes.filter((n) => n.kind === 'more').length).toBe(2)
  })
})

describe('moving a concept to another domain (KNOWLEDGE-NODE-EDIT)', () => {
  const ix = build({
    universe: { candidates: [concept('a'), concept('b'), concept('g', { placement: { method: 'assigned', galaxy_id: 'gal' } } as Partial<KnowledgeCandidate>)], universe: { galaxies: [{ id: 'gal', label: 'Seed', status: 'ACTIVE' }] } } as unknown as KnowledgeInput['universe'],
    graph: graph([domain('d1', 'Pricing'), domain('d2', 'Hiring'), domain('d3', 'Ops')], [placement('a', 'd1'), placement('concept.a', 'd3', 'REJECTED'), placement('a', 'd2')]),
  })

  it('offers only graph domains the concept is not drawn in', () => {
    expect(ix.domainOf.get('a')).toBe('d1')
    expect(moveTargets(ix, 'a').map((d) => d.id).sort()).toEqual(['d2', 'd3'])
    expect(moveTargets(ix, 'b').map((d) => d.id).sort()).toEqual(['d1', 'd2', 'd3'])
    expect(moveTargets(ix, 'g').map((d) => d.id)).not.toContain('gal')
  })

  it('attaches to the new domain, then detaches every active placement elsewhere', () => {
    expect(movePlan(ix, 'a', 'd3')).toEqual({ attach: { knowledgeRef: 'a', domainRef: 'd3' }, detach: ['p.a.d1', 'p.a.d2'] })
    expect(movePlan(ix, 'a', 'd2').detach).toEqual(['p.a.d1'])
    expect(movePlan(ix, 'b', 'd1')).toEqual({ attach: { knowledgeRef: 'b', domainRef: 'd1' }, detach: [] })
  })
})

describe('source names (Owner 2026-10-28)', () => {
  it('shows the library title instead of the key, and +N for a folder with several files', () => {
    const names = sourceNames([
      { title: '流量密碼', refs: ['source.ingest.a', 'collection:col_1:.'] },
      { title: '腳本拆解', refs: ['source.ingest.b', 'collection:col_1:.'] },
      { title: '八角框架', refs: ['source.ingest.c', 'collection:col_2:書'] },
    ])
    expect(names.get('collection:col_2:書')).toBe('八角框架')
    expect(names.get('collection:col_1:.')).toBe('流量密碼 +1')
    expect(names.get('source.ingest.b')).toBe('腳本拆解')
    const concept = { id: 'k1', kind: 'CONCEPT', title: 'c', source_refs: ['collection:col_2:書', 'unknown:key'], payload: {} } as unknown as KnowledgeCandidate
    const ix = buildKnowledgeIndex({ universe: { candidates: [concept] }, graph: null, highlights: [], unplacedLabel: 'U', sourceNames: names })
    expect(ix.concept.get('k1')?.sources.map((s) => s.label)).toEqual(['八角框架', 'unknown:key'])
  })
})
