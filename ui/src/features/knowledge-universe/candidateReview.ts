import type { KnowledgeCandidate } from '../../lib/runtimeApi'

export type ReviewGroup = { key: string; candidates: KnowledgeCandidate[]; label: string; needsContext: boolean }

const opaqueRef = /^(?:[a-f0-9]{8,}|cand[_ .][a-f0-9]{8,}|(?:concept|relation|evidence)\.[a-f0-9]{8,})$/i

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

export function candidateNames(candidates: KnowledgeCandidate[]): Map<string, string> {
  const names = new Map<string, string>()
  for (const candidate of candidates) {
    if (candidate.kind !== 'CONCEPT') continue
    const name = text(candidate.payload?.canonical_name) || text(candidate.display_title)
    const ref = text(candidate.payload?.id)
    if (name && ref) names.set(ref, name)
    if (name) names.set(candidate.id, name)
  }
  return names
}

function endpoint(ref: string, names: Map<string, string>, english: boolean): string {
  const known = names.get(ref)
  if (known) return known
  const plain = ref.replace(/^concept\./, '')
  return !plain || opaqueRef.test(ref) || opaqueRef.test(plain)
    ? (english ? 'Unnamed concept' : '未命名概念')
    : plain.replaceAll('_', ' ')
}

export function candidateLabel(candidate: KnowledgeCandidate, names: Map<string, string>, english: boolean): string {
  const payload = candidate.payload || {}
  if (candidate.kind === 'RELATION') {
    const sourceRef = text(payload.source_ref)
    const targetRef = text(payload.target_ref)
    const source = endpoint(sourceRef, names, english)
    const target = endpoint(targetRef, names, english)
    if (sourceRef && sourceRef === targetRef) return english ? `${source}: self-link proposal` : `${source}：指向自身的關聯提案`
    return english ? `${source} is related to ${target}` : `${source}與${target}的關聯`
  }
  if (candidate.kind === 'CONCEPT') return text(payload.canonical_name) || text(candidate.display_title) || (english ? 'Unnamed concept' : '未命名概念')
  if (candidate.kind === 'EVIDENCE') return text(payload.summary) || (english ? 'Evidence proposal' : '證據提案')
  if (candidate.kind === 'CLAIM') return text(payload.statement) || (english ? 'Research claim' : '研究主張')
  const label = text(candidate.display_title) || text(candidate.title)
  return opaqueRef.test(label) || !label ? (english ? 'Knowledge proposal' : '知識提案') : label
}

export function needsReviewContext(candidate: KnowledgeCandidate, names: Map<string, string>): boolean {
  const origin = text(candidate.provenance?.origin).toUpperCase()
  if (!['USER_STATEMENT', 'PERSONAL_OBSERVATION', 'SOURCE_GROUNDED', 'SOURCE'].includes(origin)) return true
  if (candidate.kind !== 'RELATION') return false
  const payload = candidate.payload || {}
  const refs = [text(payload.source_ref), text(payload.target_ref)]
  return refs[0] === refs[1] || refs.some((ref) => !ref || (!names.has(ref) && opaqueRef.test(ref)))
}

function reviewKey(candidate: KnowledgeCandidate, names: Map<string, string>): string {
  const payload = candidate.payload || {}
  if (candidate.kind === 'CONCEPT') return `concept:${text(payload.canonical_name).toLocaleLowerCase()}`
  if (candidate.kind === 'RELATION') {
    const source = text(payload.source_ref)
    const target = text(payload.target_ref)
    // Opaque targets may be distinct relations; group their *rows* by
    // source/type to reduce noise, never their records or decisions.
    return opaqueRef.test(target) && !names.has(target) ? `relation:unresolved:${source}:${text(payload.relation_type)}` : `relation:${source}:${text(payload.relation_type)}:${target}`
  }
  if (candidate.kind === 'EVIDENCE') return `evidence:${text(payload.target_ref)}:${text(payload.summary).toLocaleLowerCase()}`
  if (candidate.kind === 'CLAIM') return `claim:${text(payload.statement).toLocaleLowerCase()}`
  return `${candidate.kind}:${text(candidate.display_title || candidate.title).toLocaleLowerCase()}`
}

/** Presentation-only grouping. Each record keeps its own id and decision. */
export function groupReviewCandidates(candidates: KnowledgeCandidate[], english: boolean, names = candidateNames(candidates)): ReviewGroup[] {
  const groups = new Map<string, ReviewGroup>()
  for (const candidate of candidates) {
    const key = reviewKey(candidate, names)
    const current = groups.get(key)
    if (current) {
      current.candidates.push(candidate)
    } else {
      groups.set(key, {
        key,
        candidates: [candidate],
        label: candidateLabel(candidate, names, english),
        needsContext: needsReviewContext(candidate, names),
      })
    }
  }
  return [...groups.values()]
}
