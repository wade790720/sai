import { describe, expect, it } from 'vitest'
import { mapSkeleton } from '../library/model'
import { aggregateDomainStock, conceptsForStock, type MapStockDomain, type StockClaim, type StockFeeds } from './domainStock'
import { knowledgeStock } from './starMetrics'

const sai: MapStockDomain = {
  id: 'd',
  label: 'Sai',
  concepts: [
    { kind: 'topic', id: 'topic-search', label: '檢索', n: 3 },
    { kind: 'topic', id: 'topic-other', label: '其他', n: 2 },
    { kind: 'concept', id: 'c-cand', label: '候選', n: 4 },
    { kind: 'concept', id: 'c-ok', label: '已確認', n: 1 },
    { kind: 'concept', id: 'c-same', label: '檢索', n: 4 },
  ],
}

const other: MapStockDomain = {
  id: 'o',
  label: '其他領域',
  concepts: [{ kind: 'concept', id: 'c-other', label: '別的', n: 8 }],
}

const claim = (over: Partial<StockClaim> & Pick<StockClaim, 'id' | 'status'>): StockClaim => ({
  support_count: 0,
  region_ids: ['d'],
  ...over,
})

const baseFeeds = (over: Partial<StockFeeds> = {}): StockFeeds => ({
  concepts: [
    { id: 'c-cand', domainId: 'd', lifecycle: 'CANDIDATE' },
    { id: 'c-ok', domainId: 'd', lifecycle: 'CONFIRMED' },
    { id: 'c-same', domainId: 'd', lifecycle: 'CONFIRMED' },
    { id: 'c-offmap', domainId: 'd', lifecycle: 'CONFIRMED' },
    { id: 'c-other', domainId: 'o', lifecycle: 'CANDIDATE' },
    { id: 'c-dup', domainId: 'd', lifecycle: 'CONFIRMED' },
    { id: 'c-dup', domainId: 'd', lifecycle: 'CONFIRMED' },
  ],
  claims: [
    claim({ id: 'evidenced', status: 'confirmed', support_count: 1, region_ids: ['d', 'd'] }),
    claim({
      id: 'quote',
      status: 'confirmed',
      support_count: 0,
      quote_only_count: 2,
      support: [{ counted: 'quote_only', support_label: 'UNCHECKED', quote_check: { label: 'SUPPORTED' } }],
    }),
    claim({ id: 'cand-support', status: 'candidate', support_count: 4 }),
    claim({ id: 'rejected', status: 'rejected', support_count: 3 }),
    claim({ id: 'retired', status: 'retired', support_count: 1 }),
    claim({ id: 'archived', status: 'archived', support_count: 1, region_ids: ['o'] }),
  ],
  sources: [
    { id: 's1', domain: 'Sai' },
    { id: 's1', domain: 'Sai' },
    { id: 's2', domain: 'Sai' },
    { id: 's3', domain: '未分類' },
    { id: '', domain: 'Sai' },
    { id: 's9', domain: '其他領域' },
  ],
  ...over,
})

describe('aggregateDomainStock', () => {
  it('counts confirmed concepts only, including ones the map does not list', () => {
    const [row, elsewhere] = aggregateDomainStock([sai, other], baseFeeds())
    expect(row).toMatchObject({
      id: 'd',
      confirmedConcepts: 4,
      evidencedClaims: 1,
      confirmedClaims: 2,
      candidateClaims: 1,
      uniqueSources: 2,
    })
    expect(elsewhere).toMatchObject({
      id: 'o',
      confirmedConcepts: 0,
      evidencedClaims: 0,
      confirmedClaims: 0,
      candidateClaims: 0,
      uniqueSources: 1,
    })
  })

  it('does not count a same-name topic as a second concept', () => {
    const sameName: MapStockDomain = {
      id: 'd',
      label: 'Sai',
      concepts: [
        { kind: 'topic', id: 'topic-search', label: '檢索', n: 3 },
        { kind: 'concept', id: 'c-same', label: '檢索', n: 4 },
      ],
    }
    const candidate = aggregateDomainStock([sameName], baseFeeds({
      concepts: [{ id: 'c-same', domainId: 'd', lifecycle: 'CANDIDATE' }],
      claims: [],
      sources: [],
    }))
    const confirmed = aggregateDomainStock([sameName], baseFeeds({
      concepts: [{ id: 'c-same', domainId: 'd', lifecycle: 'CONFIRMED' }],
      claims: [],
      sources: [],
    }))
    expect(candidate[0].confirmedConcepts).toBe(0)
    expect(confirmed[0].confirmedConcepts).toBe(1)
  })

  it('keeps an empty answer at zero and a missing feed unset', () => {
    const empty = aggregateDomainStock([sai], { concepts: [], claims: [], sources: [] })
    expect(empty[0]).toEqual({
      id: 'd',
      confirmedConcepts: 0,
      evidencedClaims: 0,
      confirmedClaims: 0,
      candidateClaims: 0,
      uniqueSources: 0,
      disputedClaims: 0,
      unplacedClaims: 0,
      totalClaims: 0,
    })
    const missing = aggregateDomainStock([sai], { concepts: null, claims: null, sources: null })
    expect(missing[0]).toEqual({
      id: 'd',
      confirmedConcepts: null,
      evidencedClaims: null,
      confirmedClaims: null,
      candidateClaims: null,
      uniqueSources: null,
      disputedClaims: null,
      unplacedClaims: null,
      totalClaims: null,
    })
    const conceptsOnly = aggregateDomainStock([sai], baseFeeds({ claims: null, sources: null }))
    expect(conceptsOnly[0].confirmedConcepts).toBe(4)
    expect(conceptsOnly[0].evidencedClaims).toBeNull()
    expect(conceptsOnly[0].confirmedClaims).toBeNull()
    expect(conceptsOnly[0].candidateClaims).toBeNull()
    expect(conceptsOnly[0].uniqueSources).toBeNull()
    expect(conceptsOnly[0].disputedClaims).toBeNull()
    expect(conceptsOnly[0].unplacedClaims).toBeNull()
  })

  it('counts a claim with no region as unplaced, not as a verified zero elsewhere', () => {
    const bare = aggregateDomainStock([sai], baseFeeds({
      claims: [{ id: 'x', status: 'confirmed', support_count: 1 }],
    }))
    expect(bare[0].evidencedClaims).toBe(0)
    expect(bare[0].confirmedClaims).toBe(0)
    expect(bare[0].candidateClaims).toBe(0)
    expect(bare[0].unplacedClaims).toBe(1)
  })

  it('keeps a mapped claim when a sibling names no region', () => {
    const [row] = aggregateDomainStock([sai], {
      concepts: [{ id: 'c-ok', domainId: 'd', lifecycle: 'CONFIRMED' }],
      claims: [
        claim({ id: 'kept', status: 'confirmed', support_count: 1 }),
        claim({ id: 'empty', status: 'confirmed', support_count: 9, region_ids: [] }),
        { id: 'absent', status: 'candidate', support_count: 3 },
      ],
      sources: [{ id: 's1', domain: 'Sai' }],
    })
    expect(row.evidencedClaims).toBe(1)
    expect(row.confirmedClaims).toBe(1)
    expect(row.candidateClaims).toBe(0)
    expect(row.confirmedConcepts).toBe(1)
    expect(row.uniqueSources).toBe(1)
    expect(row.unplacedClaims).toBe(2)
    expect(knowledgeStock({
      id: row.id,
      confirmedConcepts: 1,
      evidencedClaims: 1,
      uniqueSources: 1,
    })).toBe(3)
  })

  it('keeps a mapped claim when a sibling row cannot be read', () => {
    const [row] = aggregateDomainStock([sai], baseFeeds({
      claims: [
        claim({ id: 'kept', status: 'confirmed', support_count: 1 }),
        { id: '', status: 'confirmed', support_count: 1, region_ids: ['dom-missing'] },
      ],
    }))
    expect(row.evidencedClaims).toBe(1)
    expect(row.confirmedClaims).toBe(1)
    expect(row.candidateClaims).toBe(0)
  })

  it('does not turn claims in a region off the map into a verified stock of 3', () => {
    const shelf: MapStockDomain = { id: 'd', label: 'Sai', concepts: [] }
    const elsewhere: MapStockDomain = { id: 'o', label: '其他', concepts: [] }
    const [row, other] = aggregateDomainStock([shelf, elsewhere], {
      concepts: [
        { id: 'c1', domainId: 'd', lifecycle: 'CONFIRMED' },
        { id: 'c2', domainId: 'd', lifecycle: 'CONFIRMED' },
        { id: 'c3', domainId: 'd', lifecycle: 'CONFIRMED' },
      ],
      claims: [
        claim({ id: 'a', status: 'confirmed', support_count: 1, region_ids: ['dom-gone'] }),
        claim({ id: 'b', status: 'confirmed', support_count: 1, region_ids: ['dom-gone'] }),
        claim({ id: 'c', status: 'confirmed', support_count: 1, region_ids: ['dom-gone'] }),
      ],
      sources: [],
    })
    expect(row.confirmedConcepts).toBe(3)
    expect(row.uniqueSources).toBe(0)
    expect(row.evidencedClaims).toBeNull()
    expect(row.confirmedClaims).toBeNull()
    expect(row.candidateClaims).toBeNull()
    expect(other.evidencedClaims).toBeNull()
    expect(other.confirmedClaims).toBeNull()
    expect(other.candidateClaims).toBeNull()
  })

  it('clears every domain when one confirmed claim cannot be placed', () => {
    const [row] = aggregateDomainStock([sai], baseFeeds({
      claims: [
        claim({ id: 'kept', status: 'confirmed', support_count: 1 }),
        claim({ id: 'moved', status: 'candidate', support_count: 0, region_ids: ['dom-gone'] }),
      ],
    }))
    expect(row.evidencedClaims).toBeNull()
    expect(row.confirmedClaims).toBeNull()
    expect(row.candidateClaims).toBeNull()
    expect(row.confirmedConcepts).toBe(4)
  })

  it('counts a claim by region id, and one source on the first domain when two share a label', () => {
    const first: MapStockDomain = { id: 'ai-a', label: 'AI', concepts: [] }
    const second: MapStockDomain = { id: 'ai-b', label: 'AI', concepts: [] }
    const [a, b] = aggregateDomainStock([first, second], {
      concepts: [
        { id: 'c1', domainId: 'ai-a', lifecycle: 'CONFIRMED' },
        { id: 'c2', domainId: 'ai-b', lifecycle: 'CONFIRMED' },
      ],
      claims: [claim({ id: 'only', status: 'confirmed', support_count: 1, region_ids: ['ai-a'] })],
      sources: [{ id: 's1', domain: 'AI' }],
    })
    expect(a).toMatchObject({
      confirmedConcepts: 1,
      evidencedClaims: 1,
      confirmedClaims: 1,
      candidateClaims: 0,
      uniqueSources: 1,
    })
    expect(b).toMatchObject({
      confirmedConcepts: 1,
      evidencedClaims: 0,
      confirmedClaims: 0,
      candidateClaims: 0,
      uniqueSources: 0,
    })
    const byId = aggregateDomainStock([first, second], {
      concepts: [],
      claims: [],
      sources: [{ id: 's-b', domain: 'ai-b' }],
    })
    expect(byId[0].uniqueSources).toBe(0)
    expect(byId[1].uniqueSources).toBe(1)
  })

  it('counts concepts, claims, and sources on one node joined by region id', () => {
    const nodes = mapSkeleton(
      [{ id: 'dom', label: '顯示名', count: 1, concepts: [{ id: 'c1', label: '概念', n: 1 }] }],
      { regions: [{ region: { id: 'dom', name: '定價' }, count: 2, sourceIds: ['s1', 's2'], refined: { done: 0, total: 2 } }], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } },
    )
    expect(nodes.map((d) => d.label)).toEqual(['顯示名'])
    expect(nodes[0].concepts.map((c) => c.kind + ':' + c.label)).toEqual(['concept:概念'])
    const [row] = aggregateDomainStock(nodes, {
      concepts: [{ id: 'c1', domainId: 'dom', lifecycle: 'CONFIRMED' }],
      claims: [{ id: 'cl', status: 'confirmed', support_count: 1, region_ids: ['dom'] }],
      sources: [{ id: 's1', domain: 'dom' }, { id: 's2', domain: 'dom' }],
    })
    expect(row).toMatchObject({
      id: 'dom',
      confirmedConcepts: 1,
      evidencedClaims: 1,
      confirmedClaims: 1,
      candidateClaims: 0,
      uniqueSources: 2,
    })
    expect(knowledgeStock({ id: 'dom', confirmedConcepts: 1, evidencedClaims: 1, uniqueSources: 2 })).toBe(4)
  })

  it('counts disputed only when confirmed, entailed, and review disputed', () => {
    const disputedEntailed = claim({
      id: 'a',
      status: 'confirmed',
      support_count: 1,
      review: 'disputed',
      counter_count: 4,
    })
    const [row] = aggregateDomainStock([sai], baseFeeds({
      claims: [
        disputedEntailed,
        claim({
          id: 'b',
          status: 'confirmed',
          support_count: 0,
          review: 'disputed',
          quote_only_count: 2,
          support: [{ counted: 'quote_only', support_label: 'UNCHECKED', quote_check: { label: 'SUPPORTED' } }],
        }),
        claim({ id: 'c', status: 'confirmed', support_count: 1, review: 'none', counter_count: 9 }),
        claim({ id: 'd', status: 'candidate', support_count: 1, review: 'disputed' }),
        { ...disputedEntailed, region_ids: ['o'] },
      ],
    }))
    expect(row.confirmedClaims).toBe(3)
    expect(row.evidencedClaims).toBe(2)
    expect(row.candidateClaims).toBe(1)
    expect(row.disputedClaims).toBe(1)
    expect(row.unplacedClaims).toBe(0)
  })

  it('keeps placed counts when other claims have no region and names those as unplaced', () => {
    const [row, elsewhere] = aggregateDomainStock([sai, other], baseFeeds({
      claims: [
        claim({ id: 'kept', status: 'confirmed', support_count: 1 }),
        claim({ id: 'loose', status: 'confirmed', support_count: 3, region_ids: [] }),
        { id: 'missing', status: 'candidate', support_count: 1 },
      ],
    }))
    expect(row.evidencedClaims).toBe(1)
    expect(row.confirmedClaims).toBe(1)
    expect(row.unplacedClaims).toBe(2)
    expect(elsewhere.unplacedClaims).toBe(2)
    expect(elsewhere.evidencedClaims).toBe(0)
    expect(row.totalClaims).toBe(3)
  })

  it('counts a claim with evidence in two regions in both rows and once in the total', () => {
    const rows = aggregateDomainStock([sai, other], baseFeeds({
      claims: [
        claim({ id: 'both', status: 'confirmed', support_count: 1, region_ids: ['d', 'o'] }),
        claim({ id: 'one', status: 'candidate', support_count: 0, region_ids: ['o'] }),
      ],
    }))
    expect(rows.map((r) => [r.confirmedClaims, r.candidateClaims, r.evidencedClaims])).toEqual([[1, 0, 1], [1, 1, 1]])
    expect(rows.map((r) => r.totalClaims)).toEqual([2, 2])
  })

  it('moves a claim with its source and keeps the total', () => {
    const before = aggregateDomainStock([sai, other], baseFeeds({
      claims: [claim({ id: 'moving', status: 'confirmed', support_count: 1, region_ids: ['d'] })],
    }))
    const after = aggregateDomainStock([sai, other], baseFeeds({
      claims: [claim({ id: 'moving', status: 'confirmed', support_count: 1, region_ids: ['o'] })],
    }))
    expect(before.map((r) => r.confirmedClaims)).toEqual([1, 0])
    expect(after.map((r) => r.confirmedClaims)).toEqual([0, 1])
    expect(after[0].totalClaims).toBe(before[0].totalClaims)
  })

  it('counts a confirmed concept the 200-row universe list dropped when the graph still places it', () => {
    const index = [{ id: 'new', domainId: 'd', lifecycle: 'CONFIRMED' }]
    const concepts = conceptsForStock(index, [
      { id: 'new', kind: 'CONCEPT', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'd' }] },
      { id: 'old', kind: 'CONCEPT', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'd' }] },
      { id: 'note', kind: 'EVIDENCE', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'd' }] },
    ], new Set(['d']), true)
    const [row] = aggregateDomainStock([sai], { concepts, claims: [], sources: [] })
    expect(row.confirmedConcepts).toBe(2)
  })

  it('does not treat a capped universe list as a complete concept count when the wider read is missing', () => {
    const concepts = conceptsForStock(
      [{ id: 'new', domainId: 'd', lifecycle: 'CONFIRMED' }],
      null,
      new Set(['d']),
      true,
    )
    expect(concepts).toBeNull()
    const [row] = aggregateDomainStock([sai], { concepts, claims: [], sources: [] })
    expect(row.confirmedConcepts).toBeNull()
  })

  it('keeps concepts unknown when the universe read failed even if the world graph answered', () => {
    const concepts = conceptsForStock(
      null,
      [{ id: 'c1', kind: 'CONCEPT', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'domain.other' }] }],
      new Set(['d']),
      false,
    )
    expect(concepts).toBeNull()
    const [row] = aggregateDomainStock([sai], { concepts, claims: [], sources: [] })
    expect(row.confirmedConcepts).toBeNull()
  })

  it('does not place a graph concept into a domain the map does not have', () => {
    const concepts = conceptsForStock([], [
      { id: 'old', kind: 'CONCEPT', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'missing' }] },
    ], new Set(['d']), true)
    const [row] = aggregateDomainStock([sai], { concepts, claims: [], sources: [] })
    expect(row.confirmedConcepts).toBe(0)
  })
})
