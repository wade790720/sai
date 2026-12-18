import { describe, expect, it } from 'vitest'
import type { KnowledgeCandidate } from '../../lib/runtimeApi'
import { proposalRoutes } from './proposalRoute'

const cand = (id: string, kind: string, over: Partial<KnowledgeCandidate> = {}): KnowledgeCandidate =>
  ({ id, kind, status: 'CANDIDATE', title: id, created_at: '2026-12-01T00:00:00Z', ...over })
const concept = (id: string, over: Partial<KnowledgeCandidate> = {}) => cand(id, 'CONCEPT', { payload: { canonical_name: id, id: `concept.${id}` }, ...over })
const relation = (id: string, source: string, target: string, over: Partial<KnowledgeCandidate> = {}) =>
  cand(id, 'RELATION', { payload: { source_ref: source, target_ref: target, relation_type: 'SUPPORTS' }, ...over })

describe('proposalRoutes', () => {
  it('opens a concept on its own page and a link selected on the star map', () => {
    const routes = proposalRoutes([concept('c1'), concept('c2'), relation('r1', 'c1', 'concept.c2')])
    expect(routes.get('c1')).toBe('concept:c1')
    expect(routes.get('r1')).toBe('link:r1')
  })

  it('leaves out a confirmed concept or link, and keeps a link to a confirmed concept', () => {
    const routes = proposalRoutes([concept('c1', { status: 'CONFIRMED' }), concept('c2'), relation('r1', 'c1', 'c2', { status: 'CONFIRMED' }), relation('r2', 'c1', 'c2')])
    expect([...routes]).toEqual([['c2', 'concept:c2'], ['r2', 'link:r2']])
  })

  it('leaves out what no screen shows', () => {
    const routes = proposalRoutes([
      concept('c1'),
      concept('gone', { status: 'REJECTED' }),
      concept('merged', { status: 'MERGED' }),
      concept('folded', { metadata: { merged_into: 'c1' } }),
      concept('event', { governable: false }),
      relation('r_gone', 'c1', 'gone'),
      relation('r_missing', 'c1', 'concept.nowhere'),
      relation('r_rejected', 'c1', 'c1', { status: 'REJECTED' }),
      cand('claim', 'CLAIM'),
      cand('ev', 'EVIDENCE', { payload: { target_ref: 'c1', summary: 's' } }),
    ])
    expect([...routes.keys()]).toEqual(['c1'])
  })
})
