import type {
  BundleBelief,
  BundleClaim,
  BundleContext,
  BundleEvidence,
  BundleSource,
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

    claims.push({
      claim,
      belief: beliefByClaim.get(cid) || null,
      contexts,
      evidenceGroups: groupEvidenceByStance(evItems),
    })
  }

  const evidenceCount = claims.reduce(
    (n, c) => n + c.evidenceGroups.reduce((m, g) => m + g.items.length, 0),
    0,
  )

  return {
    conceptId,
    name: concept.canonical_name,
    description: concept.description || undefined,
    domains: concept.domains || [],
    prototype: Boolean(concept.metadata?.prototype) || concept.status === 'prototype',
    claimCount: claims.length,
    sourceCount: concept.source_refs?.length || 0,
    evidenceCount,
    claims,
  }
}

export function claimStatement(claim: BundleClaim): string {
  return claim.statement || claim.id
}
