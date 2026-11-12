import { describe, expect, it } from 'vitest'
import {
  jobActive,
  jobNeedsNewRun,
  jobPhase,
  jobReasonKey,
  jobRetryable,
  parseLibraryTree,
  providerErrorKey,
  proposalChanges,
  quoteLocator,
  reasonKey,
  type LibraryProposal,
  searchQuery,
  withPlace,
} from './model'

describe('library tree (one classification)', () => {
  it('reads region groups and the 未歸屬 group by region id, not by name', () => {
    const tree = parseLibraryTree({
      ok: true,
      groups: [
        { region_id: 'dom_a', name: '定價', count: 2, sources: [{ id: 's1', title: 'a' }, { id: 's2', title: 'b' }], refined: { done: 1, total: 2 } },
        { region_id: 'dom_b', name: '定價', count: 0, sources: [] },
        { region_id: null, name: '未歸屬', count: 1, sources: [{ id: 's3', title: 'c' }], refined: { done: 0, total: 1 } },
      ],
    })
    expect(tree.regions.map((g) => [g.region.id, g.region.name, g.count, g.sourceIds])).toEqual([
      ['dom_a', '定價', 2, ['s1', 's2']],
      ['dom_b', '定價', 0, []],
    ])
    expect(tree.regions[1].refined).toEqual({ done: 0, total: 0 })
    expect(tree.unplaced).toEqual({ count: 1, sourceIds: ['s3'], refined: { done: 0, total: 1 } })
  })

  it('gives an empty 未歸屬 group when the runtime sends none', () => {
    expect(parseLibraryTree({ groups: [] })).toEqual({ regions: [], unplaced: { count: 0, sourceIds: [], refined: { done: 0, total: 0 } } })
  })

  it('refuses a shape the screens cannot trust', () => {
    expect(() => parseLibraryTree({ domains: [] })).toThrow()
    expect(() => parseLibraryTree({ groups: [{ region_id: 7, sources: [] }] })).toThrow()
    expect(() => parseLibraryTree({ groups: [{ region_id: 'dom_a' }] })).toThrow()
  })

  it('fills a source place: no region is 未歸屬, no folder is empty', () => {
    expect(withPlace({ id: 's' })).toEqual({ id: 's', primary_region: null, also_in: [], source_folder: '' })
    expect(withPlace({ id: 's', primary_region: { id: 'dom_a', name: 'A' }, also_in: [{ id: 'dom_b', name: 'B' }, { name: 'x' }], source_folder: 'notes/2026' }))
      .toEqual({ id: 's', primary_region: { id: 'dom_a', name: 'A' }, also_in: [{ id: 'dom_b', name: 'B' }], source_folder: 'notes/2026' })
  })

  it('trims a search', () => {
    expect(searchQuery('  pricing  ')).toBe('pricing')
  })
})

describe('placement suggestions (ADR-126)', () => {
  const spot = (region_id: string | null, title: string, new_region: string | null = null) =>
    ({ region_id, region_name: region_id ? `name ${region_id}` : null, new_region, title })
  const proposal = (id: string, from: ReturnType<typeof spot>, to: ReturnType<typeof spot>): LibraryProposal => ({
    id, source_id: `source.ingest.${id}`, from, to, reason: '', status: 'PENDING',
  })

  it('names only what changes', () => {
    expect(proposalChanges(proposal('a', spot(null, 'note'), spot('dom_1', 'note')))).toEqual({ region: true, title: false })
    expect(proposalChanges(proposal('b', spot(null, 'note'), spot(null, 'note', '醫學')))).toEqual({ region: true, title: false })
    expect(proposalChanges(proposal('c', spot('dom_1', 'note'), spot('dom_1', '護理筆記')))).toEqual({ region: false, title: true })
    expect(proposalChanges(proposal('d', spot(null, 'note'), spot(null, 'note')))).toEqual({ region: false, title: false })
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
