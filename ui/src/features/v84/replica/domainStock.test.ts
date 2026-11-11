import { describe, expect, it } from 'vitest'
import { aggregateDomainStock, type MapStockDomain, type StockClaim, type StockFeeds } from './domainStock'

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
    })
    const missing = aggregateDomainStock([sai], { concepts: null, claims: null, sources: null, topics: null })
    expect(missing[0]).toEqual({
      id: 'd',
      confirmedConcepts: null,
      evidencedClaims: null,
      confirmedClaims: null,
      candidateClaims: null,
      uniqueSources: null,
    })
    const conceptsOnly = aggregateDomainStock([sai], baseFeeds({ claims: null, sources: null, topics: null }))
    expect(conceptsOnly[0].confirmedConcepts).toBe(4)
    expect(conceptsOnly[0].evidencedClaims).toBeNull()
    expect(conceptsOnly[0].confirmedClaims).toBeNull()
    expect(conceptsOnly[0].candidateClaims).toBeNull()
    expect(conceptsOnly[0].uniqueSources).toBeNull()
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
    expect(bare[0].evidencedClaims).toBeNull()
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
})
