/** Presentation view-model types for Knowledge Lens (not epistemic truth). */

export type VisualKind = 'domain' | 'concept' | 'claim' | 'principle' | 'hypothesis'

export type NavLevel = 'universe' | 'galaxy' | 'concept'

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
}

export interface KnowledgeSceneViewModel {
  level: NavLevel
  title: string
  nodes: KnowledgeVisualNode[]
  edges: KnowledgeVisualEdge[]
  camera: { position: number[]; target: number[] }
  placementMethod: string
}

export interface KnowledgeExportPayload {
  placement_method?: string
  bundle: {
    id: string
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
    claims: Array<{ id: string; subject_ref?: string | null; object_ref?: string | null }>
    evidence: Array<{ id: string; claim_ref: string }>
    sources: Array<{ id: string }>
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
