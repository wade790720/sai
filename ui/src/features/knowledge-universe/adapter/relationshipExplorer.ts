import type { BundleClaim, BundleEvidence, BundleRelation, BundleSource, KnowledgeExportPayload } from './types'

/** Pure, read-only projection of one existing bundle. No runtime/extraction seam. */
export type RelationshipBundle = KnowledgeExportPayload['bundle']
export type RelationshipConcept = RelationshipBundle['concepts'][number] & { aliases?: string[] }
export type ExplorerLocale = 'en' | 'zh-TW'
export interface RelationshipLabels {
  name?: string
  title?: string
  description?: string
  statement?: string
  summary?: string
  notes?: string
  locator?: string
  aliases?: string[]
}
export type RelationshipLabelsMap = Record<string, RelationshipLabels>
export type ExplorerIssueCode =
  | 'MISSING_SCOPE' | 'MISSING_CONCEPT' | 'MISSING_CLAIM' | 'MISSING_EVIDENCE'
  | 'EVIDENCE_CLAIM_MISMATCH' | 'MISSING_SOURCE' | 'UNKNOWN_STANCE'
  | 'UNKNOWN_RELATION_STATUS' | 'MISSING_RELATION_ENDPOINT' | 'DUPLICATE_ID'
  | 'UNCONFIRMED_CONCEPT' | 'UNCONFIRMED_CLAIM' | 'MISSING_ENDPOINT' | 'TRUNCATED'
export interface ExplorerIssue {
  code: ExplorerIssueCode
  recordId: string
  ref?: string
}
export interface EvidenceRow {
  evidenceId: string
  evidence: BundleEvidence | null
  source: BundleSource | null
  issues: ExplorerIssue[]
  /** Complete, consistent recorded attribution; never a truth/verification claim. */
  validProof: boolean
}
export interface ExplorerView {
  concepts: RelationshipConcept[]
  relations: BundleRelation[]
  issues: ExplorerIssue[]
  totalConcepts: number
  hiddenConcepts: number
  totalRelations: number
  hiddenRelations: number
  truncated: boolean
}
export interface NeighborhoodOptions {
  hops: 1 | 2
  domainId?: string
  sourceId?: string
  query?: string
  limit?: number
  labels?: RelationshipLabelsMap
}

const STANCES = new Set(['SUPPORTS', 'CHALLENGES', 'QUALIFIES', 'NEUTRAL'])
const RELATION_STATUSES = new Set(['VERIFIED', 'SUPPORTED', 'INFERRED', 'HYPOTHESIZED', 'WEAK', 'DISPUTED', 'UNKNOWN'])
const UNCONFIRMED = new Set(['CANDIDATE', 'OBSERVED', 'UNCONFIRMED', 'PROPOSED', 'PROVISIONAL', 'REJECTED'])
const CONTENT_SCOPES = new Set(['workspace', 'knowledge_pack', 'staging'])
const MAX_NODES = 18

function issue(code: ExplorerIssueCode, recordId: string, ref?: string): ExplorerIssue {
  return { code, recordId, ...(ref === undefined ? {} : { ref }) }
}
function uniqueIssues(issues: ExplorerIssue[]): ExplorerIssue[] {
  return [...new Map(issues.map((item) => [JSON.stringify(item), item])).values()]
}
function hasScope(bundle: RelationshipBundle): boolean {
  return Boolean(bundle.scope && CONTENT_SCOPES.has(bundle.scope.kind) &&
    typeof bundle.scope.id === 'string' && bundle.scope.id.trim() && typeof bundle.id === 'string' && bundle.id.trim())
}
/** JSON tuple encoding avoids delimiter collisions; missing ownership stays null. */
export function scopeEntityKey(bundle: RelationshipBundle, id: string): string {
  return JSON.stringify([bundle.scope?.kind || null, bundle.scope?.id || null, bundle.id || null, id])
}
function isUnconfirmed(concept: RelationshipConcept): boolean {
  return concept.metadata?.candidate === true || UNCONFIRMED.has((concept.status || '').toUpperCase())
}
function indexes(bundle: RelationshipBundle) {
  const issues: ExplorerIssue[] = []
  // IDs are bundle-local across all object types. Ambiguous IDs never resolve by first match.
  const records = [
    ...bundle.concepts, ...bundle.claims, ...bundle.evidence, ...bundle.sources,
    ...bundle.relations, ...(bundle.contexts || []), ...(bundle.beliefs || []),
    ...(bundle.cases || []), ...(bundle.patterns || []), ...bundle.hypotheses, ...bundle.principles,
  ]
  const counts = new Map<string, number>()
  for (const record of records) counts.set(record.id, (counts.get(record.id) || 0) + 1)
  for (const [id, count] of counts) if (count > 1) issues.push(issue('DUPLICATE_ID', id))
  const map = <T extends { id: string }>(items: T[]) => new Map(items.filter((item) => counts.get(item.id) === 1).map((item) => [item.id, item]))
  return {
    concepts: map<RelationshipConcept>(bundle.concepts), claims: map(bundle.claims),
    evidence: map(bundle.evidence), sources: map(bundle.sources), relations: map(bundle.relations),
    objects: map(records),
    issues,
  }
}
type Indexes = ReturnType<typeof indexes>

function conceptClaims(index: Indexes, conceptId: string): BundleClaim[] {
  const concept = index.concepts.get(conceptId)
  if (!concept || isUnconfirmed(concept)) return []
  const explicit = new Set(concept.claim_refs || [])
  return [...index.claims.values()].filter((claim) => explicit.has(claim.id) || claim.subject_ref === conceptId || claim.object_ref === conceptId)
}
export function claimsForConcept(bundle: RelationshipBundle, conceptId: string): BundleClaim[] {
  return conceptClaims(indexes(bundle), conceptId)
}

function claimEvidence(bundle: RelationshipBundle, index: Indexes, claimId: string): EvidenceRow[] {
  const claim = index.claims.get(claimId)
  if (!claim) return [{ evidenceId: '', evidence: null, source: null, issues: [issue('MISSING_CLAIM', claimId)], validProof: false }]
  // Preserve explicit mismatches as rows. Evidence's own matching claim_ref also
  // records an attribution even when a legacy Claim omitted evidence_refs.
  const refs = new Set([...(claim.evidence_refs || []), ...[...index.evidence.values()].filter((ev) => ev.claim_ref === claimId).map((ev) => ev.id)])
  const claimIssues: ExplorerIssue[] = []
  if (!hasScope(bundle)) claimIssues.push(issue('MISSING_SCOPE', claimId))
  if (UNCONFIRMED.has((claim.status || '').toUpperCase())) claimIssues.push(issue('UNCONFIRMED_CLAIM', claimId))
  for (const ref of [claim.subject_ref, claim.object_ref]) {
    const concept = ref ? index.concepts.get(ref) : undefined
    if (concept && isUnconfirmed(concept)) claimIssues.push(issue('UNCONFIRMED_CONCEPT', claimId, ref!))
    // ID prefixes are a soft convention; the canonical validator resolves
    // present endpoints against all unique objects in this bundle only.
    if (ref && !index.objects.has(ref)) claimIssues.push(issue('MISSING_ENDPOINT', claimId, ref))
  }
  return [...refs].map((evidenceId) => {
    const evidence = index.evidence.get(evidenceId) || null
    const issues = [...claimIssues]
    if (!evidence) {
      issues.push(issue('MISSING_EVIDENCE', claimId, evidenceId))
      return { evidenceId, evidence: null, source: null, issues, validProof: false }
    }
    if (evidence.claim_ref !== claimId) issues.push(issue('EVIDENCE_CLAIM_MISMATCH', evidence.id, evidence.claim_ref))
    if (!STANCES.has(evidence.stance)) issues.push(issue('UNKNOWN_STANCE', evidence.id, evidence.stance))
    const source = index.sources.get(evidence.source_ref) || null
    if (!source) issues.push(issue('MISSING_SOURCE', evidence.id, evidence.source_ref))
    return { evidenceId, evidence, source, issues, validProof: issues.length === 0 }
  })
}
export function evidenceForClaim(bundle: RelationshipBundle, claimId: string): EvidenceRow[] {
  return claimEvidence(bundle, indexes(bundle), claimId)
}

export function conceptsForSource(bundle: RelationshipBundle, sourceId: string): RelationshipConcept[] {
  const index = indexes(bundle)
  if (!index.sources.has(sourceId)) return []
  return [...index.concepts.values()].filter((concept) => !isUnconfirmed(concept) && (
    (concept.source_refs || []).includes(sourceId) ||
    conceptClaims(index, concept.id).some((claim) => claimEvidence(bundle, index, claim.id).some((row) => row.validProof && row.source?.id === sourceId))
  ))
}

function normalize(value: string): string {
  return value.normalize('NFKC').toLowerCase().replace(/\s+/gu, ' ').trim()
}
function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
}
export function searchConcepts(bundle: RelationshipBundle, query: string, labels: RelationshipLabelsMap = {}): RelationshipConcept[] {
  const terms = normalize(query).split(' ').filter(Boolean)
  return [...indexes(bundle).concepts.values()].filter((concept) => {
    if (isUnconfirmed(concept)) return false
    const overlay = labels[concept.id]
    const text = normalize([
      concept.canonical_name, concept.description || '', ...strings(concept.aliases),
      ...strings(concept.metadata?.aliases), overlay?.name || '', overlay?.description || '',
      ...strings(overlay?.aliases),
    ].join(' '))
    return terms.every((term) => text.includes(term))
  })
}

/** Filters constrain traversal. Discovery is undirected; returned edges retain recorded direction. */
export function neighborhood(bundle: RelationshipBundle, focusId: string, options: NeighborhoodOptions): ExplorerView {
  const index = indexes(bundle)
  const issues = [...index.issues]
  if (!hasScope(bundle)) issues.push(issue('MISSING_SCOPE', bundle.id))
  const focus = index.concepts.get(focusId)
  const empty = (): ExplorerView => ({ concepts: [], relations: [], issues: uniqueIssues(issues), totalConcepts: 0, hiddenConcepts: 0, totalRelations: 0, hiddenRelations: 0, truncated: false })
  if (!focus) { issues.push(issue('MISSING_CONCEPT', bundle.id, focusId)); return empty() }
  if (isUnconfirmed(focus)) { issues.push(issue('UNCONFIRMED_CONCEPT', focus.id)); return empty() }
  if (options.sourceId && !index.sources.has(options.sourceId)) issues.push(issue('MISSING_SOURCE', bundle.id, options.sourceId))
  const sourceIds = options.sourceId ? new Set(conceptsForSource(bundle, options.sourceId).map((concept) => concept.id)) : null
  const searchIds = options.query?.trim() ? new Set(searchConcepts(bundle, options.query, options.labels).map((concept) => concept.id)) : null
  const eligible = new Map([...index.concepts].filter(([id, concept]) =>
    !isUnconfirmed(concept) && (!sourceIds || sourceIds.has(id)) && (!searchIds || searchIds.has(id)) &&
    (!options.domainId || (concept.domains || []).some((domain) => normalize(domain) === normalize(options.domainId!))),
  ))
  if (!eligible.has(focusId)) return empty()
  const relations = [...index.relations.values()].filter((relation) => {
    const source = index.concepts.get(relation.source_ref)
    const target = index.concepts.get(relation.target_ref)
    if (!source || !target) {
      issues.push(issue('MISSING_RELATION_ENDPOINT', relation.id, !source ? relation.source_ref : relation.target_ref))
      return false
    }
    if (isUnconfirmed(source) || isUnconfirmed(target)) {
      issues.push(issue('UNCONFIRMED_CONCEPT', relation.id, isUnconfirmed(source) ? source.id : target.id))
      return false
    }
    if (relation.status && !RELATION_STATUSES.has(relation.status)) issues.push(issue('UNKNOWN_RELATION_STATUS', relation.id, relation.status))
    return eligible.has(source.id) && eligible.has(target.id)
  })
  const distances = new Map([[focusId, 0]])
  const queue = [focusId]
  const hops = options.hops === 2 ? 2 : 1
  for (let next = 0; next < queue.length; next++) {
    const id = queue[next]
    const depth = distances.get(id)!
    if (depth >= hops) continue
    for (const relation of relations) {
      const adjacent = relation.source_ref === id ? relation.target_ref : relation.target_ref === id ? relation.source_ref : null
      if (adjacent && !distances.has(adjacent)) { distances.set(adjacent, depth + 1); queue.push(adjacent) }
    }
  }
  const limit = Number.isFinite(options.limit) ? Math.max(1, Math.min(MAX_NODES, Math.trunc(options.limit!))) : MAX_NODES
  const selectedIds = new Set(queue.slice(0, limit))
  const concepts = queue.slice(0, limit).map((id) => eligible.get(id)!)
  const fullRelations = relations.filter((relation) => distances.has(relation.source_ref) && distances.has(relation.target_ref))
  const shownRelations = fullRelations.filter((relation) => selectedIds.has(relation.source_ref) && selectedIds.has(relation.target_ref))
  for (const concept of concepts) {
    for (const ref of concept.source_refs || []) if (!index.sources.has(ref)) issues.push(issue('MISSING_SOURCE', concept.id, ref))
    for (const ref of concept.claim_refs || []) if (!index.claims.has(ref)) issues.push(issue('MISSING_CLAIM', concept.id, ref))
    for (const claim of conceptClaims(index, concept.id)) for (const row of claimEvidence(bundle, index, claim.id)) issues.push(...row.issues)
  }
  const hiddenConcepts = queue.length - concepts.length
  if (hiddenConcepts) issues.push(issue('TRUNCATED', focusId, String(hiddenConcepts)))
  return { concepts, relations: shownRelations, issues: uniqueIssues(issues), totalConcepts: queue.length, hiddenConcepts,
    totalRelations: fullRelations.length, hiddenRelations: fullRelations.length - shownRelations.length, truncated: hiddenConcepts > 0 }
}

export function buildExplorerView(bundle: RelationshipBundle, focusId: string, options: {
  hops: 1 | 2; domain?: string; source?: string; query?: string; maxNodes?: number; labels?: RelationshipLabelsMap
}): ExplorerView {
  return neighborhood(bundle, focusId, { hops: options.hops, domainId: options.domain, sourceId: options.source,
    query: options.query, limit: options.maxNodes, labels: options.labels })
}
