import type { KnowledgeCandidate } from '../../../lib/runtimeApi'

export type PartId = 'knowledge' | 'sources' | 'memory' | 'experience' | 'projects' | 'skills'

/** Growth-event records are not Knowledge (same rule as PersonalUniversePanel). A claim is a ClaimStore row, never a universe candidate. */
export function isKnowledge(c: KnowledgeCandidate): boolean {
  if (c.kind === 'CLAIM') return false
  if (c.governable === false || c.status === 'REJECTED' || c.status === 'MERGED') return false
  if (c.metadata && c.metadata.merged_into) return false
  if (c.kind === 'REINFORCEMENT' || c.kind === 'GALAXY_PROMOTION') return false
  if (c.kind === 'EVIDENCE' && String((c.payload || {}).stance || '').toUpperCase() === 'CHALLENGES') return false
  const title = (c.display_title || c.title || '').toLowerCase()
  return !title.startsWith('reinforced:') && !title.startsWith('challenged:')
}
