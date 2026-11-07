import { describe, expect, it } from 'vitest'
import {
  catalogLevels,
  importedDay,
  jobActive,
  jobNeedsNewRun,
  jobPhase,
  jobReasonKey,
  jobRetryable,
  providerErrorKey,
  proposalChanges,
  quoteLocator,
  reasonKey,
  withCode,
  withoutDecided,
  sourceListNote,
  type LibraryProposal,
  sameTopicOthers,
  searchQuery,
  shelfMove,
  shelfTopics,
  stepsToSource,
  toggleCollapsed,
  UNCLASSIFIED,
  type LibrarySource,
  type LibraryTree,
} from './model'

const tree: LibraryTree = {
  domains: [
    {
      domain: UNCLASSIFIED,
      count: 3,
      topics: [
        { topic: 'a/b/c', count: 1 },
        { topic: 'Books', count: 1 },
        { topic: 'Course', count: 1 },
      ],
    },
  ],
}

const source = (id: string, domain: string, topic: string): LibrarySource => ({
  id, title: id, source_kind: 'ARTICLE', imported_at: '2026-10-26T08:00:00Z',
  active: false, citation_count: 0, domain, topic,
})

describe('library catalog', () => {
  it('is two levels, and a slash stays inside the topic', () => {
    expect(catalogLevels(tree)).toEqual([
      { domain: UNCLASSIFIED, topic: 'a/b/c' },
      { domain: UNCLASSIFIED, topic: 'Books' },
      { domain: UNCLASSIFIED, topic: 'Course' },
    ])
    expect(shelfTopics(tree, UNCLASSIFIED)).toEqual(['a/b/c', 'Books', 'Course'])
  })

  it('reaches a source in three steps: domain, topic, source', () => {
    expect(stepsToSource(tree, { domain: UNCLASSIFIED, topic: 'a/b/c', id: 'source.ingest.1' })).toEqual([
      UNCLASSIFIED, 'a/b/c', 'source.ingest.1',
    ])
    expect(stepsToSource(tree, { domain: 'missing', topic: 'Course', id: 'x' })).toBeNull()
  })

  it('collapses a domain and opens it again', () => {
    const once = toggleCollapsed(new Set(), UNCLASSIFIED)
    expect(once.has(UNCLASSIFIED)).toBe(true)
    expect(toggleCollapsed(once, UNCLASSIFIED).has(UNCLASSIFIED)).toBe(false)
  })

  it('moves only to a different shelf with both labels', () => {
    const here = { domain: UNCLASSIFIED, topic: 'Course' }
    expect(shelfMove(here, { domain: UNCLASSIFIED, topic: 'Books' })).toEqual({ domain: UNCLASSIFIED, topic: 'Books' })
    expect(shelfMove(here, { domain: '  ', topic: 'Books' })).toBeNull()
    expect(shelfMove(here, { domain: UNCLASSIFIED, topic: 'Course' })).toBeNull()
    expect(shelfMove(here, { domain: 'Media', topic: '' })).toEqual({ domain: 'Media', topic: '' })
    expect(shelfMove({ domain: 'Media', topic: null }, { domain: 'Media', topic: '' })).toBeNull()
  })

  it('lists the other sources on the same topic', () => {
    const rows = [
      source('a', UNCLASSIFIED, 'Course'),
      source('b', UNCLASSIFIED, 'Course'),
      source('c', UNCLASSIFIED, 'Books'),
    ]
    expect(sameTopicOthers(rows, { id: 'a', domain: UNCLASSIFIED, topic: 'Course' }).map((row) => row.id)).toEqual(['b'])
  })

  it('trims a search and reads an import day', () => {
    expect(searchQuery('  pricing  ')).toBe('pricing')
    expect(importedDay('2026-10-26T16:36:37+08:00')).toBe('2026-10-26')
    expect(importedDay(null)).toBe('')
    expect(importedDay('yesterday')).toBe('')
  })
})

describe('reorganize proposals (LIBRARY-REORG-001)', () => {
  const proposal = (id: string, from: [string, string, string], to: [string, string, string]): LibraryProposal => ({
    id,
    source_id: `source.ingest.${id}`,
    from: { domain: from[0], topic: from[1], title: from[2] },
    to: { domain: to[0], topic: to[1], title: to[2] },
    reason: '',
    status: 'PENDING',
  })

  it('names only what changes', () => {
    expect(proposalChanges(proposal('a', ['未分類', '檔案', 'note'], ['醫學', '護理', 'note']))).toEqual({ shelf: true, title: false })
    expect(proposalChanges(proposal('b', ['醫學', '護理', 'note'], ['醫學', '護理', '護理筆記']))).toEqual({ shelf: false, title: true })
  })

  it('drops decided rows and keeps the rest in order', () => {
    const list = [proposal('a', ['x', 'y', 'z'], ['p', 'q', 'r']), proposal('b', ['x', 'y', 'z'], ['p', 'q', 'r'])]
    expect(withoutDecided(list, new Set(['a'])).map((item) => item.id)).toEqual(['b'])
  })

  it('shows a code only when there is one', () => {
    expect(withCode(21, '護理')).toBe('21 · 護理')
    expect(withCode('21.03', 'note')).toBe('21.03 · note')
    expect(withCode(null, '未分類')).toBe('未分類')
    expect(withCode(undefined, 'x')).toBe('x')
  })
})

describe('evidence reasons (LIBRARY-EVIDENCE-001)', () => {
  it('shows a quote locator as page and paragraph (LIB-IDEAL-002)', () => {
    const t = (key: string, options?: Record<string, unknown>) => `${key}:${JSON.stringify(options)}`
    expect(quoteLocator({ segment_id: 'segment.0003', page: 2 }, t))
      .toBe('library.locator.page:{"page":2} · library.locator.segment:{"segment":3}')
    expect(quoteLocator({ segment_id: 'segment.0001', page: null }, t)).toBe('library.locator.segment:{"segment":1}')
    expect(quoteLocator({}, t)).toBe('')
  })

  it('maps every grounding reason to a translated key', () => {
    expect(reasonKey('no supporting quote given')).toBe('noQuote')
    expect(reasonKey('no usable supporting quote')).toBe('tooShort')
    expect(reasonKey('the quote is not in source.a')).toBe('notInSource')
    expect(reasonKey('figures not in the quote: 9')).toBe('figures')
    expect(reasonKey('the quote is framed in the source as a claim, myth, question or condition')).toBe('framed')
    expect(reasonKey('names no acquired source (x)')).toBe('other')
    expect(reasonKey(null)).toBe('other')
  })
})

describe('library jobs (LIBRARY-JOBS-001)', () => {
  const phases = (done: number) => Object.fromEntries(['catalogue', 'provider_call', 'write_proposals']
    .map((name, i) => [name, { status: i < done ? 'SUCCEEDED' : 'PENDING', attempts: 0, error: null }]))

  it('polls only a moving job', () => {
    expect(jobActive({ state: 'PENDING' })).toBe(true)
    expect(jobActive({ state: 'RUNNING' })).toBe(true)
    expect(jobActive({ state: 'PARTIAL' })).toBe(false)
    expect(jobActive(null)).toBe(false)
  })

  it('names the phase that is not done yet', () => {
    expect(jobPhase({ phases: phases(0) })).toBe('catalogue')
    expect(jobPhase({ phases: phases(1) })).toBe('provider_call')
    expect(jobPhase({ phases: phases(3) })).toBe('write_proposals')
  })

  it('says an unanswered request may have been charged', () => {
    expect(jobReasonKey({ reason: 'request_sent_no_answer: x', provider_call: { status: 'ambiguous', provider: 'p', model: 'm' } })).toBe('ambiguous')
    expect(jobReasonKey({ reason: 'token_budget: needs about 9, 1 left', provider_call: { status: 'not_sent', provider: 'p', model: 'm' } })).toBe('token_budget')
    expect(jobReasonKey({ reason: 'grant_revoked', provider_call: { status: 'not_sent', provider: 'p', model: 'm' } })).toBe('grant_revoked')
    expect(jobReasonKey({ reason: 'something new', provider_call: { status: 'not_sent', provider: 'p', model: 'm' } })).toBe('other')
  })

  it('offers retry only where the Owner can act', () => {
    expect(jobRetryable({ state: 'PARTIAL' })).toBe(true)
    expect(jobRetryable({ state: 'FAILED' })).toBe(true)
    expect(jobRetryable({ state: 'SUCCEEDED' })).toBe(false)
    expect(jobRetryable({ state: 'CANCELLED' })).toBe(false)
  })

  it('offers a new run, not a dead retry, when the sources changed after consent (acceptance 2026-10-29)', () => {
    const stopped = { state: 'WAITING_APPROVAL' as const, reason: 'sources_changed' }
    expect(jobRetryable(stopped)).toBe(false)
    expect(jobNeedsNewRun(stopped)).toBe(true)
    expect(jobRetryable({ state: 'WAITING_APPROVAL', reason: 'calls_used_up' })).toBe(true)
    expect(jobNeedsNewRun({ state: 'FAILED', reason: 'provider_error' })).toBe(false)
  })
})

describe('provider errors (Owner 2026-10-28)', () => {
  it('names a known provider error and falls back for the rest', () => {
    expect(providerErrorKey('BILLING_REQUIRED')).toBe('BILLING_REQUIRED')
    expect(providerErrorKey('AUTH_FAILED')).toBe('AUTH_FAILED')
    expect(providerErrorKey('SOMETHING_NEW')).toBe('UNKNOWN')
    expect(providerErrorKey(null)).toBe('UNKNOWN')
  })
})

describe('relation candidates (Owner 2026-10-28)', () => {
  it('reads as words, not as concept ids', async () => {
    const { grownLabel } = await import('./model')
    const t = (key: string, o?: Record<string, unknown>) =>
      key === 'library.relation.RELATED_TO' ? `${o?.from} 與 ${o?.to} 有關` : String(o?.defaultValue ?? key)
    const rel = { id: 'r', title: 'concept.a RELATED_TO concept.b', kind: 'RELATION', status: 'PENDING', relation: { from: '三步驟週期', to: '漏斗', type: 'RELATED_TO' } }
    expect(grownLabel(rel, t)).toBe('三步驟週期 與 漏斗 有關')
    expect(grownLabel({ ...rel, relation: { ...rel.relation, type: 'NEW_KIND' } }, t)).toBe('三步驟週期 與 漏斗 有關')
    expect(grownLabel({ id: 'e', title: '一則證據', kind: 'EVIDENCE', status: 'PENDING' }, t)).toBe('一則證據')
  })
})

describe('source list note', () => {
  it('says the shelf is empty once: the tree note carries it, the list stays quiet', () => {
    expect(sourceListNote('', true)).toBeNull()
  })
  it('says nothing matches for a search with no hits, even on an empty shelf', () => {
    expect(sourceListNote('rust', true)).toBe('library.noMatch')
    expect(sourceListNote('rust', false)).toBe('library.noMatch')
  })
  it('says the list is empty when the shelf has sources but this domain has none', () => {
    expect(sourceListNote('', false)).toBe('library.empty')
  })
})
