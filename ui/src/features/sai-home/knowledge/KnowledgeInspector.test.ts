import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../../lib/runtimeApi', () => ({
  runtimeKnowledgeMerge: vi.fn(async () => ({ keep: 'cand.b', drop: ['cand.a'], citation_count: 0 })),
  runtimeRenameDomain: vi.fn(),
  runtimeReviseCandidate: vi.fn(),
}))

import { runtimeKnowledgeMerge } from '../../../lib/runtimeApi'
import { commitMerge, sourceTitle } from './KnowledgeInspector'

describe('MergeInto direction', () => {
  beforeEach(() => {
    vi.mocked(runtimeKnowledgeMerge).mockClear()
  })

  it('keeps the concept the person picked and drops the one on screen', async () => {
    const order: string[] = []
    await commitMerge('cand.a', 'cand.b', {
      onChanged: () => order.push('changed'),
      onReveal: (id) => order.push(`reveal:${id}`),
    })
    expect(runtimeKnowledgeMerge).toHaveBeenCalledWith('cand.b', ['cand.a'])
    expect(order).toEqual(['changed', 'reveal:cand.b'])
  })
})

describe('source card title (Owner 2026-10-28)', () => {
  const key = 'collection:col_22c99d5f9c216f33d1f3:.'
  it('uses the library name when only evidence cites the source', () => {
    const ix = {
      evidence: new Map([['ev', { sources: [{ id: key, label: '流量密碼精華與漏斗策略' }] }]]),
      claim: new Map(),
    } as unknown as Parameters<typeof sourceTitle>[0]
    expect(sourceTitle(ix, key)).toBe('流量密碼精華與漏斗策略')
  })
  it('falls back to the ref when no name is known', () => {
    const ix = { evidence: new Map([['ev', { sources: [{ id: key, label: key }] }]]), claim: new Map() } as unknown as Parameters<typeof sourceTitle>[0]
    expect(sourceTitle(ix, key)).toBe(key)
  })
})
