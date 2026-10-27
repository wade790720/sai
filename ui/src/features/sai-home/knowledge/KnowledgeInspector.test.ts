import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../../lib/runtimeApi', () => ({
  runtimeKnowledgeMerge: vi.fn(async () => ({ keep: 'cand.b', drop: ['cand.a'], citation_count: 0 })),
  runtimeRenameDomain: vi.fn(),
  runtimeReviseCandidate: vi.fn(),
}))

import { runtimeKnowledgeMerge } from '../../../lib/runtimeApi'
import { commitMerge } from './KnowledgeInspector'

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
