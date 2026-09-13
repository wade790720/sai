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
}

export interface ConceptDetailView {
  conceptId: string
  name: string
  description?: string
  domains: string[]
  prototype: boolean
  claimCount: number
  sourceCount: number
  evidenceCount: number
  claims: ClaimDetailView[]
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
      claim_refs?: string[]
      status?: string | null
      metadata?: Record<string, unknown>
    }>
    claims: BundleClaim[]
    evidence: BundleEvidence[]
    sources: BundleSource[]
    contexts?: BundleContext[]
    beliefs?: BundleBelief[]
    relations: Array<{
      id: string
      source_ref: string
      target_ref: string
      relation_type: string
      status?: string | null
      strength?: number | null
      notes?: string | null
    }>
    hypotheses: Array<{ id: string; statement: string }>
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
