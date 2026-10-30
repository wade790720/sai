import { casesForConcept, claimCertainty, relationsForConcept } from './semantics'
import type {
  BundleBelief,
  BundleClaim,
  BundleContext,
  BundleEvidence,
  BundleSource,
  ClaimDetailView,
  ConceptDetailView,
  EvidenceGroup,
  EvidenceStance,
  KnowledgeExportPayload,
  KnowledgeNavState,
} from './types'

const STANCE_ORDER: EvidenceStance[] = ['SUPPORTS', 'CHALLENGES', 'QUALIFIES', 'NEUTRAL']

export function enterGalaxy(domainId: string): KnowledgeNavState {
  return { level: 'galaxy', domainId, conceptId: null, selectedId: null }
}

export function enterConcept(domainId: string, conceptId: string): KnowledgeNavState {
  return { level: 'concept', domainId, conceptId, selectedId: conceptId }
}

export function enterSelection(nav: KnowledgeNavState): KnowledgeNavState {
  const id = nav.selectedId
  if (!id) return nav
  if (id.startsWith('domain.')) return enterGalaxy(id)
  if (id.startsWith('concept.')) {
    const domainId = nav.domainId
    if (!domainId) return nav
    return enterConcept(domainId, id)
  }
  return nav
}

/** Whether enterSelection would actually move for this id at this level —
 *  the one rule behind the "enter" button and the in-scene hint, so neither
 *  offers an entry that does nothing (runtime Domains / Knowledge have no
 *  interior yet). */
export function canEnterId(nav: KnowledgeNavState, id: string | null | undefined): boolean {
  if (!id) return false
  return (
    (id.startsWith('domain.') && nav.level === 'universe') ||
    (id.startsWith('concept.') && nav.level === 'galaxy')
  )
}

export function goBack(nav: KnowledgeNavState): KnowledgeNavState {
  if (nav.level === 'concept') {
    return { level: 'galaxy', domainId: nav.domainId, conceptId: null, selectedId: null }
  }
  if (nav.level === 'galaxy') {
    return { level: 'universe', domainId: null, conceptId: null, selectedId: null }
  }
  return nav
}

/** Parent selection must not leak into the child scene. */
export function assertCleanEntry(nav: KnowledgeNavState): boolean {
  if (nav.level === 'galaxy') return nav.selectedId === null && nav.conceptId === null
  if (nav.level === 'concept') return nav.selectedId === nav.conceptId && nav.domainId !== null
  return true
}

export function groupEvidenceByStance(
  items: Array<{ evidence: BundleEvidence; source: BundleSource | null }>,
): EvidenceGroup[] {
  const map = new Map<EvidenceStance, EvidenceGroup>()
  for (const stance of STANCE_ORDER) {
    map.set(stance, { stance, items: [] })
  }
  for (const item of items) {
    const raw = String(item.evidence.stance || 'NEUTRAL').toUpperCase()
    const stance = (STANCE_ORDER.includes(raw as EvidenceStance) ? raw : 'NEUTRAL') as EvidenceStance
    map.get(stance)!.items.push(item)
  }
  return STANCE_ORDER.map((s) => map.get(s)!).filter((g) => g.items.length > 0)
}

/** Resolve a bundle ref to a human label; never leaks a raw id if avoidable. */
function refLabel(payload: KnowledgeExportPayload, ref?: string | null): string | null {
  if (!ref) return null
  const concept = payload.bundle.concepts.find((c) => c.id === ref)
  if (concept) return concept.canonical_name
  const claim = payload.bundle.claims.find((c) => c.id === ref)
  if (claim) return claim.statement || claim.id
  return ref
}

/**
 * `may_increase` → `may increase`. The ontology keeps its snake_case; only the
 * display is humanised (K-003.1 TASK 07). Machine ids stay available at
 * inspect depth.
 */
function humanise(token?: string | null): string | null {
  if (!token) return null
  return token.replace(/_/g, ' ').trim() || null
}

/**
 * Subject / predicate / object as readable words.
 *
 * `object_value` is a free-text slot that in practice holds snake_case tokens
 * like `equivalent_gains`, so it goes through the same humanising path as the
 * predicate rather than being printed raw.
 */
function buildTriple(
  payload: KnowledgeExportPayload,
  claim: BundleClaim,
): ClaimDetailView['triple'] {
  const subject = refLabel(payload, claim.subject_ref)
  const predicate = humanise(claim.predicate)
  const object = refLabel(payload, claim.object_ref) || humanise(claim.object_value)
  if (!subject || !predicate) return null
  return { subject, predicate, object }
}

export function buildConceptDetail(
  payload: KnowledgeExportPayload,
  conceptId: string,
): ConceptDetailView | null {
  const concept = payload.bundle.concepts.find((c) => c.id === conceptId)
  if (!concept) return null

  const claimById = new Map(payload.bundle.claims.map((c) => [c.id, c]))
  const evidenceById = new Map(payload.bundle.evidence.map((e) => [e.id, e]))
  const sourceById = new Map(payload.bundle.sources.map((s) => [s.id, s]))
  const contextById = new Map((payload.bundle.contexts || []).map((c) => [c.id, c]))
  const beliefByClaim = new Map(
    (payload.bundle.beliefs || []).map((b) => [b.claim_ref, b] as [string, BundleBelief]),
  )

  const claimIds = new Set<string>(concept.claim_refs || [])
  for (const cl of payload.bundle.claims) {
    if (cl.subject_ref === conceptId || cl.object_ref === conceptId) claimIds.add(cl.id)
  }

  const claims: ConceptDetailView['claims'] = []
  for (const cid of claimIds) {
    const claim = claimById.get(cid)
    if (!claim) continue
    const contexts: BundleContext[] = (claim.context_refs || [])
      .map((id) => contextById.get(id))
      .filter((c): c is BundleContext => Boolean(c))

    const evItems: Array<{ evidence: BundleEvidence; source: BundleSource | null }> = []
    const evRefs = claim.evidence_refs?.length
      ? claim.evidence_refs
      : payload.bundle.evidence.filter((e) => e.claim_ref === cid).map((e) => e.id)

    for (const eid of evRefs) {
      const evidence = evidenceById.get(eid)
      if (!evidence) continue
      evItems.push({
        evidence,
        source: sourceById.get(evidence.source_ref) || null,
      })
    }

    const belief = beliefByClaim.get(cid) || null
    claims.push({
      claim,
      belief,
      contexts,
      evidenceGroups: groupEvidenceByStance(evItems),
      certainty: claimCertainty(belief, claim),
      triple: buildTriple(payload, claim),
    })
  }

  const evidenceCount = claims.reduce(
    (n, c) => n + c.evidenceGroups.reduce((m, g) => m + g.items.length, 0),
    0,
  )

  const { shown: cases, total: caseTotal } = casesForConcept(payload, conceptId)

  return {
    conceptId,
    name: concept.canonical_name,
    description: concept.description || undefined,
    // Rendered only when present; the UI must not invent a synthesis.
    synthesis:
      typeof concept.metadata?.synthesis === 'string' ? concept.metadata.synthesis : null,
    domains: concept.domains || [],
    prototype: Boolean(concept.metadata?.prototype) || concept.status === 'prototype',
    claimCount: claims.length,
    sourceCount: concept.independent_source_count ?? (concept.source_refs?.length || 0),
    evidenceCount,
    claims,
    relations: relationsForConcept(payload, conceptId),
    cases,
    caseTotal,
  }
}

export function claimStatement(claim: BundleClaim): string {
  return claim.statement || claim.id
}
