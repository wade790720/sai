import type { KnowledgeCandidate } from '../../lib/runtimeApi'
import { isKnowledge } from '../sai-home/shell/useHomeLive'

const str = (v: unknown) => (typeof v === 'string' ? v : '')

/**
 * The route each undecided proposal opens, by candidate id: a concept's own page, or a link selected on the star map.
 * The quick search lists exactly these. A decided one, or one no screen shows (a link whose ends are not both concepts,
 * another kind), gets no route and is left out.
 */
export function proposalRoutes(candidates: readonly KnowledgeCandidate[]): Map<string, string> {
  const live = candidates.filter(isKnowledge)
  const concepts = new Set(live.filter((c) => c.kind === 'CONCEPT').flatMap((c) => [c.id, str(c.payload?.id)]).filter(Boolean))
  const out = new Map<string, string>()
  for (const c of live) {
    if (c.status !== 'CANDIDATE') continue
    if (c.kind === 'CONCEPT') out.set(c.id, `concept:${c.id}`)
    else if (c.kind === 'RELATION' && concepts.has(str(c.payload?.source_ref)) && concepts.has(str(c.payload?.target_ref))) out.set(c.id, `link:${c.id}`)
  }
  return out
}
