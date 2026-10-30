/** Presentation view-model types for Knowledge Lens (not epistemic truth). */

export type VisualKind = 'domain' | 'concept' | 'claim' | 'principle' | 'hypothesis'

export type NavLevel = 'universe' | 'galaxy' | 'concept'

export type EvidenceStance = 'SUPPORTS' | 'CHALLENGES' | 'QUALIFIES' | 'NEUTRAL'

export interface KnowledgeNavState {
  level: NavLevel
  domainId: string | null
  conceptId: string | null
  selectedId: string | null
}

/** What the runtime Personal Universe adds to a node's identity
 *  (LIVING-003-LIVE-002B). Present only on a node sourced from
 *  `/v1/universe` rather than the static bundle — carries exactly what the
 *  runtime inspector (LIVING-003-LIVE-002) already shows, so selecting one
 *  in 3D never dead-ends into a second, poorer inspector. */
export interface RuntimeNodeInfo {
  candidateId: string
  status: string
  lifecycle: 'PROVISIONAL' | 'CONFIRMED'
  origin?: string
  rationale?: string
  placement: { galaxyId: string | null; method: 'assigned' | 'unassigned' }
  growthHistory: Array<{ kind: string; mark: string; created_at?: string; note?: string | null }>
  confirmedAt?: string
  confirmedBy?: string
}

export interface KnowledgeVisualNode {
  id: string
  knowledgeRef: string
  kind: VisualKind
  label: string
  description?: string
  position: number[]
  importance: number
  cluster?: string
  domains: string[]
  relationCount: number
  claimCount: number
  sourceCount: number
  evidenceCount: number
  prototype?: boolean
  radius?: number
  runtime?: RuntimeNodeInfo
  /** WORLD-001C: true only for a runtime DomainCandidate node (kind:
   *  'domain', but NOT a static/governed seed Galaxy). Drives a visibly
   *  lesser/forming treatment so it can never be mistaken for a mature
   *  Galaxy — see DomainMesh's own `provisional` handling. Absent (not
   *  false) on every static-bundle and confirmed-Knowledge node. */
  provisional?: boolean
  /** WORLD-UI-001: true for any runtime DomainCandidate (forming OR
   *  confirmed) — lets the renderer tell a user's own confirmed Domain apart
   *  from a static seed Galaxy without inferring it from `provisional`. */
  dynamicDomain?: boolean
}

export interface KnowledgeVisualEdge {
  id: string
  knowledgeRef: string
  sourceVisualId: string
  targetVisualId: string
  relationType: string
  crossDomain: boolean
  weak: boolean
  strength: number
  label: string
  aggregated?: boolean
  memberCount?: number
}

export interface KnowledgeSceneViewModel {
  level: NavLevel
  title: string
  nodes: KnowledgeVisualNode[]
  edges: KnowledgeVisualEdge[]
  camera: { position: number[]; target: number[] }
  placementMethod: string
}

export interface BundleSource {
  id: string
  title?: string
  source_kind?: string
  citation?: string | null
  notes?: string | null
  authors?: string[] | null
  published_at?: string | null
  uri?: string | null
  /** Recorded source metadata; presentation never upgrades its authority. */
  metadata?: Record<string, unknown>
}

/** Four visual tiers, deliberately fewer than the ontology has statuses. */
export type CertaintyTier = 'established' | 'supported' | 'contextual' | 'hypothesis' | 'weak'

export type ProvenanceClass = 'research' | 'secondary' | 'personal' | 'case' | 'other' | 'unknown'

export interface BundleRelation {
  id: string
  source_ref: string
  target_ref: string
  relation_type: string
  status?: string | null
  strength?: number | null
  confidence?: number | null
  notes?: string | null
  provenance_refs?: string[]
  context_refs?: string[]
}

export interface BundleCase {
  id: string
  title?: string
  summary?: string | null
  concept_refs?: string[]
  claim_refs?: string[]
  source_refs?: string[]
  context_refs?: string[]
  why_representative?: string | null
}

export interface BundlePattern {
  id: string
  name?: string
  description?: string | null
  observed_in_refs?: string[]
  confidence?: number | null
  status?: string | null
}

/** Everything the UI needs to answer "why are these connected?". */
export interface RelationExplanation {
  relation: BundleRelation
  sourceLabel: string
  targetLabel: string
  relationType: string
  certainty: CertaintyTier
  strength: number | null
  confidence: number | null
  /** The relation's own recorded note; null when the bundle has none. */
  explanation: string | null
  supportingClaims: BundleClaim[]
  evidenceCount: number
}

export interface BundleContext {
  id: string
  label?: string | null
  domain?: string | null
  conditions?: string[]
}

export interface BundleEvidence {
  id: string
  claim_ref: string
  source_ref: string
  stance: EvidenceStance | string
  summary?: string
  evidence_type?: string
  context_refs?: string[]
  observed_at?: string | null
  independence_group?: string | null
  notes?: string | null
}

export interface BundleClaim {
  id: string
  statement?: string
  subject_ref?: string | null
  predicate?: string | null
  object_ref?: string | null
  object_value?: string | null
  context_refs?: string[]
  evidence_refs?: string[]
  status?: string | null
}

export interface BundleBelief {
  id: string
  claim_ref: string
  judgment?: string | null
  confidence?: number | null
  reason_summary?: string | null
  uncertainty_flags?: string[]
  supporting_evidence_refs?: string[]
  challenging_evidence_refs?: string[]
  assessed_at?: string | null
}

export interface EvidenceGroup {
  stance: EvidenceStance
  items: Array<{
    evidence: BundleEvidence
    source: BundleSource | null
  }>
}

export interface ClaimDetailView {
  claim: BundleClaim
  belief: BundleBelief | null
  contexts: BundleContext[]
  evidenceGroups: EvidenceGroup[]
  certainty: CertaintyTier
  /** Readable subject/predicate/object — names and words, never raw ids. */
  triple: { subject: string; predicate: string; object: string | null } | null
}

export interface ConceptDetailView {
  conceptId: string
  name: string
  description?: string
  /** Sai's own synthesis, when the bundle carries one. Never generated. */
  synthesis?: string | null
  domains: string[]
  prototype: boolean
  claimCount: number
  sourceCount: number
  evidenceCount: number
  claims: ClaimDetailView[]
  relations: RelationExplanation[]
  cases: BundleCase[]
  caseTotal: number
}

export interface KnowledgeExportPayload {
  placement_method?: string
  bundle: {
    id: string
    scope?: {
      kind: 'workspace' | 'knowledge_pack' | 'staging' | string
      id: string
    }
    concepts: Array<{
      id: string
      canonical_name: string
      description?: string | null
      domains?: string[]
      source_refs?: string[]
      /** LIB-IDEAL-004: distinct documents; versions and copies count once. */
      independent_source_count?: number
      claim_refs?: string[]
      status?: string | null
      metadata?: Record<string, unknown>
    }>
    claims: BundleClaim[]
    evidence: BundleEvidence[]
    sources: BundleSource[]
    contexts?: BundleContext[]
    beliefs?: BundleBelief[]
    relations: BundleRelation[]
    cases?: BundleCase[]
    patterns?: BundlePattern[]
    hypotheses: Array<{ id: string; statement?: string }>
    principles: Array<{ id: string; name: string; statement: string }>
  }
  layout: {
    id: string
    bundle_ref: string
    placement_method: string
    domains: Array<{
      id: string
      knowledge_ref: string
      label: string
      kind: string
      position: number[]
      radius: number
      importance: number
    }>
    concepts: Array<{
      id: string
      knowledge_ref: string
      kind: string
      cluster: string
      position: number[]
      importance: number
    }>
    visible_relations: string[]
    cameras: Record<string, { position: number[]; target: number[] }>
  }
  synthetic_domains: Array<{
    id: string
    canonical_name: string
    description?: string
  }>
}
