import type { KnowledgeCandidate } from '../../lib/runtimeApi'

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
  const label = text(candidate.display_title) || text(candidate.title)
  return opaqueRef.test(label) || !label ? (english ? 'Knowledge proposal' : '知識提案') : label
}
