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

const topics = [
  { topicId: 't-search', domainLabel: 'Sai' },
  { topicId: 't-other', domainLabel: 'Sai' },
  { topicId: null, domainLabel: 'Sai' },
]

const claim = (over: Partial<StockClaim> & Pick<StockClaim, 'id' | 'status'>): StockClaim => ({
  support_count: 0,
  topic_ids: ['t-search'],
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
    claim({ id: 'evidenced', status: 'confirmed', support_count: 1, topic_ids: ['t-search', 't-other'] }),
    claim({
      id: 'quote',
      status: 'confirmed',
      support_count: 0,
      quote_only_count: 2,
      topic_ids: ['t-search'],
      support: [{ counted: 'quote_only', support_label: 'UNCHECKED', quote_check: { label: 'SUPPORTED' } }],
    }),
    claim({ id: 'cand-support', status: 'candidate', support_count: 4, topic_ids: ['t-other'] }),
    claim({ id: 'rejected', status: 'rejected', support_count: 3, topic_ids: ['t-search'] }),
    claim({ id: 'retired', status: 'retired', support_count: 1, topic_ids: ['t-search'] }),
    claim({ id: 'archived', status: 'archived', support_count: 1, topic_ids: ['t-other'] }),
  ],
  sources: [
    { id: 's1', domain: 'Sai' },
    { id: 's1', domain: 'Sai' },
    { id: 's2', domain: 'Sai' },
    { id: 's3', domain: '未分類' },
    { id: '', domain: 'Sai' },
    { id: 's9', domain: '其他領域' },
  ],
  topics,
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
    const empty = aggregateDomainStock([sai], { concepts: [], claims: [], sources: [], topics: [] })
    expect(empty[0]).toEqual({
      id: 'd',
      confirmedConcepts: 0,
      evidencedClaims: 0,
      confirmedClaims: 0,
      candidateClaims: 0,
      uniqueSources: 0,
      disputedClaims: 0,
      unplacedClaims: 0,
    })
    const missing = aggregateDomainStock([sai], { concepts: null, claims: null, sources: null, topics: null })
    expect(missing[0]).toEqual({
      id: 'd',
      confirmedConcepts: null,
      evidencedClaims: null,
      confirmedClaims: null,
      candidateClaims: null,
      uniqueSources: null,
      disputedClaims: null,
      unplacedClaims: null,
    })
    const conceptsOnly = aggregateDomainStock([sai], baseFeeds({ claims: null, sources: null, topics: null }))
    expect(conceptsOnly[0].confirmedConcepts).toBe(4)
    expect(conceptsOnly[0].evidencedClaims).toBeNull()
    expect(conceptsOnly[0].confirmedClaims).toBeNull()
    expect(conceptsOnly[0].candidateClaims).toBeNull()
    expect(conceptsOnly[0].uniqueSources).toBeNull()
    expect(conceptsOnly[0].disputedClaims).toBeNull()
    expect(conceptsOnly[0].unplacedClaims).toBeNull()
  })

  it('does not turn an unplaceable claim list into a verified zero', () => {
    const noTopicIds = aggregateDomainStock([sai], baseFeeds({
      topics: [{ topicId: null, domainLabel: 'Sai' }],
    }))
    expect(noTopicIds[0].evidencedClaims).toBeNull()
    expect(noTopicIds[0].confirmedClaims).toBeNull()
    expect(noTopicIds[0].candidateClaims).toBeNull()

    const bare = aggregateDomainStock([sai], baseFeeds({
      claims: [{ id: 'x', status: 'confirmed', support_count: 1 }],
    }))
    expect(bare[0].evidencedClaims).toBe(0)
    expect(bare[0].confirmedClaims).toBe(0)
    expect(bare[0].candidateClaims).toBe(0)
    expect(bare[0].unplacedClaims).toBe(1)
  })

  it('keeps a mapped claim when a sibling names no library topic', () => {
    const [row] = aggregateDomainStock([sai], {
      concepts: [{ id: 'c-ok', domainId: 'd', lifecycle: 'CONFIRMED' }],
      claims: [
        claim({ id: 'kept', status: 'confirmed', support_count: 1, topic_ids: ['t-search'] }),
        claim({ id: 'empty', status: 'confirmed', support_count: 9, topic_ids: [] }),
        { id: 'absent', status: 'candidate', support_count: 3 },
      ],
      sources: [{ id: 's1', domain: 'Sai' }],
      topics,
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
        claim({ id: 'kept', status: 'confirmed', support_count: 1, topic_ids: ['t-search'] }),
        { id: '', status: 'confirmed', support_count: 1, topic_ids: ['t-missing'] },
      ],
    }))
    expect(row.evidencedClaims).toBe(1)
    expect(row.confirmedClaims).toBe(1)
    expect(row.candidateClaims).toBe(0)
  })

  it('does not turn claims on a renamed topic into a verified stock of 3', () => {
    const shelf: MapStockDomain = { id: 'd', label: 'Sai', concepts: [] }
    const elsewhere: MapStockDomain = { id: 'o', label: '其他', concepts: [] }
    const [row, other] = aggregateDomainStock([shelf, elsewhere], {
      concepts: [
        { id: 'c1', domainId: 'd', lifecycle: 'CONFIRMED' },
        { id: 'c2', domainId: 'd', lifecycle: 'CONFIRMED' },
        { id: 'c3', domainId: 'd', lifecycle: 'CONFIRMED' },
      ],
      claims: [
        claim({ id: 'a', status: 'confirmed', support_count: 1, topic_ids: ['t-renamed'] }),
        claim({ id: 'b', status: 'confirmed', support_count: 1, topic_ids: ['t-renamed'] }),
        claim({ id: 'c', status: 'confirmed', support_count: 1, topic_ids: ['t-renamed'] }),
      ],
      sources: [],
      topics: [{ topicId: 't-search', domainLabel: 'Sai' }],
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
        claim({ id: 'kept', status: 'confirmed', support_count: 1, topic_ids: ['t-search'] }),
        claim({ id: 'moved', status: 'candidate', support_count: 0, topic_ids: ['t-renamed'] }),
      ],
    }))
    expect(row.evidencedClaims).toBeNull()
    expect(row.confirmedClaims).toBeNull()
    expect(row.candidateClaims).toBeNull()
    expect(row.confirmedConcepts).toBe(4)
  })

  it('counts one claim and one source on the first domain when two share a label', () => {
    const first: MapStockDomain = { id: 'ai-a', label: 'AI', concepts: [] }
    const second: MapStockDomain = { id: 'ai-b', label: 'AI', concepts: [] }
    const [a, b] = aggregateDomainStock([first, second], {
      concepts: [
        { id: 'c1', domainId: 'ai-a', lifecycle: 'CONFIRMED' },
        { id: 'c2', domainId: 'ai-b', lifecycle: 'CONFIRMED' },
      ],
      claims: [claim({ id: 'only', status: 'confirmed', support_count: 1, topic_ids: ['t-ai'] })],
      sources: [{ id: 's1', domain: 'AI' }],
      topics: [{ topicId: 't-ai', domainLabel: 'AI' }],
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
      topics: [],
    })
    expect(byId[0].uniqueSources).toBe(0)
    expect(byId[1].uniqueSources).toBe(1)
  })

  it('counts concepts, claims, and sources on one node when a display name renames the shelf', () => {
    const nodes = mapSkeleton(
      [{ id: 'dom', label: '顯示名', shelfLabel: '定價', count: 1, concepts: [{ id: 'c1', label: '概念', n: 1 }] }],
      { domains: [{ domain: '定價', count: 2, topics: [{ topic: '方案', topic_id: 't-price', count: 2 }] }] },
    )
    expect(nodes.map((d) => d.label)).toEqual(['顯示名'])
    expect(nodes[0].concepts.map((c) => c.kind + ':' + c.label)).toEqual(['topic:方案', 'concept:概念'])
    const [row] = aggregateDomainStock(nodes, {
      concepts: [{ id: 'c1', domainId: 'dom', lifecycle: 'CONFIRMED' }],
      claims: [{ id: 'cl', status: 'confirmed', support_count: 1, topic_ids: ['t-price'] }],
      sources: [{ id: 's1', domain: '定價' }, { id: 's2', domain: '定價' }],
      topics: [{ topicId: 't-price', domainLabel: '定價' }],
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
    const [row] = aggregateDomainStock([sai], baseFeeds({
      claims: [
        // A: confirmed + disputed + support → evidenced and disputed
        claim({ id: 'a', status: 'confirmed', support_count: 1, review: 'disputed', counter_count: 4 }),
        // B: confirmed + disputed + no ENTAILED support → confirmed only
        claim({
          id: 'b',
          status: 'confirmed',
          support_count: 0,
          review: 'disputed',
          quote_only_count: 2,
          support: [{ counted: 'quote_only', support_label: 'UNCHECKED', quote_check: { label: 'SUPPORTED' } }],
        }),
        // C: confirmed + entailed, not disputed
        claim({ id: 'c', status: 'confirmed', support_count: 1, review: 'none', counter_count: 9 }),
        // D: candidate + disputed + support → none of the confirmed tallies
        claim({ id: 'd', status: 'candidate', support_count: 1, review: 'disputed' }),
        // Same claim on a second topic must not double-count
        claim({ id: 'a', status: 'confirmed', support_count: 1, review: 'disputed', topic_ids: ['t-other'] }),
      ],
    }))
    expect(row.confirmedClaims).toBe(3)
    expect(row.evidencedClaims).toBe(2)
    expect(row.candidateClaims).toBe(1)
    expect(row.disputedClaims).toBe(1)
    expect(row.unplacedClaims).toBe(0)
  })

  it('keeps placed counts when other claims have no topic and names those as unplaced', () => {
    const [row, elsewhere] = aggregateDomainStock([sai, other], baseFeeds({
      claims: [
        claim({ id: 'kept', status: 'confirmed', support_count: 1, topic_ids: ['t-search'] }),
        claim({ id: 'loose', status: 'confirmed', support_count: 3, topic_ids: [] }),
        { id: 'missing', status: 'candidate', support_count: 1 },
      ],
    }))
    expect(row.evidencedClaims).toBe(1)
    expect(row.confirmedClaims).toBe(1)
    expect(row.unplacedClaims).toBe(2)
    expect(elsewhere.unplacedClaims).toBe(2)
    expect(elsewhere.evidencedClaims).toBe(0)
  })

  it('counts a confirmed concept the 200-row universe list dropped when the graph still places it', () => {
    const index = [{ id: 'new', domainId: 'd', lifecycle: 'CONFIRMED' }]
    const concepts = conceptsForStock(index, [
      { id: 'new', kind: 'CONCEPT', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'd' }] },
      { id: 'old', kind: 'CONCEPT', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'd' }] },
      { id: 'note', kind: 'EVIDENCE', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'd' }] },
    ], new Set(['d']), true)
    const [row] = aggregateDomainStock([sai], { concepts, claims: [], sources: [], topics: [] })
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
    const [row] = aggregateDomainStock([sai], { concepts, claims: [], sources: [], topics: [] })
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
    const [row] = aggregateDomainStock([sai], { concepts, claims: [], sources: [], topics: [] })
    expect(row.confirmedConcepts).toBeNull()
  })

  it('does not place a graph concept into a domain the map does not have', () => {
    const concepts = conceptsForStock([], [
      { id: 'old', kind: 'CONCEPT', lifecycle: 'CONFIRMED', domain_placements: [{ domain_ref: 'missing' }] },
    ], new Set(['d']), true)
    const [row] = aggregateDomainStock([sai], { concepts, claims: [], sources: [], topics: [] })
    expect(row.confirmedConcepts).toBe(0)
  })
})
