/**
 * Epistemic + provenance semantics for the Knowledge Observatory (K-003).
 *
 * Everything here is DERIVED FROM REAL BUNDLE FIELDS. Nothing invents a
 * domain fact: when the data has no explanation, no confidence, or no
 * provenance, the adapter says so explicitly rather than filling the gap.
 */

import type {
  BundleCase,
  BundleClaim,
  BundleRelation,
  BundleSource,
  CertaintyTier,
  KnowledgeExportPayload,
  ProvenanceClass,
  RelationExplanation,
} from './types'

/* ------------------------------------------------------------------ *
 * Certainty
 *
 * Four visual tiers, not a badge per object type. Tier drives weight and
 * line style; the human-readable reason stays in text so nothing is
 * encoded by colour alone.
 * ------------------------------------------------------------------ */

/** Relation status/strength → visual tier. Real fields only. */
export function relationCertainty(relation: BundleRelation): CertaintyTier {
  const status = String(relation.status || '').toUpperCase()
  const weight = relation.strength ?? relation.confidence ?? null

  if (status === 'VERIFIED') return 'established'
  if (status === 'HYPOTHESIZED') return 'hypothesis'
  if (status === 'WEAK') return 'weak'
  if (weight !== null && weight < 0.4) return 'weak'
  if (String(relation.relation_type || '').toUpperCase() === 'ANALOGOUS_TO') return 'weak'
  if (status === 'SUPPORTED') return 'supported'
  return 'supported'
}

/** Belief judgement + confidence → visual tier, for a claim. */
export function claimCertainty(
  belief: { judgment?: string | null; confidence?: number | null } | null,
  claim: BundleClaim,
): CertaintyTier {
  const judgment = String(belief?.judgment || '').toUpperCase()
  if (judgment === 'ESTABLISHED' || judgment === 'VERIFIED') return 'established'
  if (judgment === 'CONTEXT_DEPENDENT') return 'contextual'
  if (judgment === 'REJECTED' || judgment === 'DISPUTED') return 'weak'
  if (judgment === 'HYPOTHESIS' || judgment === 'HYPOTHESIZED') return 'hypothesis'
  const confidence = belief?.confidence
  if (typeof confidence === 'number') {
    if (confidence >= 0.8) return 'established'
    if (confidence < 0.4) return 'weak'
  }
  if (String(claim.status || '').toLowerCase() === 'active') return 'supported'
  return 'hypothesis'
}

/** Line style per tier — kept to four so the view never becomes a key. */
export const TIER_LINE: Record<CertaintyTier, 'solid' | 'dashed' | 'dotted'> = {
  established: 'solid',
  supported: 'solid',
  contextual: 'solid',
  hypothesis: 'dashed',
  weak: 'dotted',
}

/* ------------------------------------------------------------------ *
 * Provenance
 *
 * A personal observation must not read like a peer-reviewed paper. These
 * classes only appear at inspect depth — the Universe stays monochrome.
 * ------------------------------------------------------------------ */

export function sourceProvenance(source: BundleSource | null): ProvenanceClass {
  if (!source) return 'unknown'
  const kind = String(source.source_kind || '').toUpperCase()
  if (kind === 'PAPER' || kind === 'BOOK') return 'research'
  if (kind === 'ARTICLE') return 'secondary'
  if (kind === 'PERSONAL_OBSERVATION') return 'personal'
  if (kind === 'CASE') return 'case'
  if (!kind) return 'unknown'
  return 'other'
}

/* ------------------------------------------------------------------ *
 * Relation explanation — "Why are these connected?"
 * ------------------------------------------------------------------ */

function endpointLabel(payload: KnowledgeExportPayload, ref: string): string {
  const concept = payload.bundle.concepts.find((c) => c.id === ref)
  if (concept) return concept.canonical_name
  const claim = payload.bundle.claims.find((c) => c.id === ref)
  if (claim) return claim.statement || claim.id
  const source = payload.bundle.sources.find((s) => s.id === ref)
  if (source) return source.title || source.id
  const hypothesis = (payload.bundle.hypotheses || []).find((h) => h.id === ref)
  if (hypothesis) return hypothesis.statement || hypothesis.id
  const domain = (payload.synthetic_domains || []).find((d) => d.id === ref)
  if (domain) return domain.canonical_name
  return ref
}

/**
 * Assemble everything the UI needs to answer "why are these connected?".
 *
 * `explanation` is the relation's own recorded note and is null when the
 * bundle has none — the UI renders an explicit "no recorded explanation"
 * state rather than generating prose about a domain it cannot verify.
 */
export function explainRelation(
  payload: KnowledgeExportPayload,
  relationId: string,
): RelationExplanation | null {
  const relation = payload.bundle.relations.find((r) => r.id === relationId)
  if (!relation) return null

  // Claims that talk about both endpoints are the recorded reasoning behind
  // the link; anything else would be a guess.
  const supportingClaims = payload.bundle.claims.filter((claim) => {
    const ends = [claim.subject_ref, claim.object_ref].filter(Boolean)
    return ends.includes(relation.source_ref) && ends.includes(relation.target_ref)
  })

  const evidenceCount = payload.bundle.evidence.filter((e) =>
    supportingClaims.some((c) => c.id === e.claim_ref),
  ).length

  return {
    relation,
    sourceLabel: endpointLabel(payload, relation.source_ref),
    targetLabel: endpointLabel(payload, relation.target_ref),
    relationType: relation.relation_type,
    certainty: relationCertainty(relation),
    strength: relation.strength ?? null,
    confidence: relation.confidence ?? null,
    explanation: relation.notes?.trim() || null,
    supportingClaims,
    evidenceCount,
  }
}

/** Relations with at least one endpoint on this concept. */
export function relationsForConcept(
  payload: KnowledgeExportPayload,
  conceptId: string,
): RelationExplanation[] {
  return payload.bundle.relations
    .filter((r) => r.source_ref === conceptId || r.target_ref === conceptId)
    .map((r) => explainRelation(payload, r.id))
    .filter((r): r is RelationExplanation => Boolean(r))
    // Strongest, most certain links first — the rest stay available but quiet.
    .sort((a, b) => (b.strength ?? 0) - (a.strength ?? 0))
}

/* ------------------------------------------------------------------ *
 * Cases
 * ------------------------------------------------------------------ */

/**
 * Representative cases for a concept, capped (K-003 TASK 10). A concept page
 * is not a case dump; the remainder stays reachable through the count.
 */
export const CASE_DISPLAY_LIMIT = 6

export function casesForConcept(
  payload: KnowledgeExportPayload,
  conceptId: string,
): { shown: BundleCase[]; total: number } {
  const all = (payload.bundle.cases || []).filter((c) =>
    (c.concept_refs || []).includes(conceptId),
  )
  // A case that says why it is representative earns its place first.
  const ranked = [...all].sort(
    (a, b) => Number(Boolean(b.why_representative)) - Number(Boolean(a.why_representative)),
  )
  return { shown: ranked.slice(0, CASE_DISPLAY_LIMIT), total: all.length }
}
