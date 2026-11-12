/**
 * Per-domain inputs for the star-map stock and maturity formulas.
 *
 * A null count means that feed did not answer. Zero means it answered and nothing qualified.
 * Claims are this runtime's library ClaimStore (`GET /v1/claims?scope=library`), one workspace.
 * Personal Context and cognitive-plane claims are different stores and are not counted here.
 * `support_count` is the store's ENTAILED tally. Quote-only rows and citation-check SUPPORTED are not support.
 */

export type StockConcept = {
  id: string
  domainId: string
  lifecycle: string
}

export type StockClaim = {
  id: string
  status: string
  /** ClaimStore `support_count`. ENTAILED evidence only. */
  support_count: number
  quote_only_count?: number
  /** Present on library claims. `disputed` is a marker; it never subtracts other tallies. */
  review?: string
  /** Stored counter tally. It never reduces evidenced, confirmed, or disputed counts. */
  counter_count?: number
  topic_ids?: string[]
  support?: readonly { counted?: string | null; support_label?: string; quote_check?: { label?: string } }[]
}

/** A world-graph knowledge node. The universe list stops at 200; this scan is the wider read. */
export type StockGraphNode = {
  id: string
  kind?: string
  lifecycle?: string
  status?: string
  domain_placements?: readonly { domain_ref?: string }[]
}

export type StockSource = { id: string; domain: string }

export type StockTopic = { topicId: string | null; domainLabel: string }

export type MapStockDomain = {
  id: string
  label: string
  /** Library domain string when `label` is a display name. Claims and sources use this. */
  shelfLabel?: string
  concepts?: readonly { kind?: string; id: string; label: string; n?: number }[]
}

export type DomainStockCounts = {
  id: string
  confirmedConcepts: number | null
  evidencedClaims: number | null
  confirmedClaims: number | null
  candidateClaims: number | null
  uniqueSources: number | null
  /** Confirmed claims on this domain with ENTAILED support and review disputed. Null when claim tallies are unknown. */
  disputedClaims: number | null
  /** Workspace-wide confirmed or candidate claims with no topic ids. The same number on every row. Null when the claim feed did not answer. */
  unplacedClaims: number | null
}

export type StockFeeds = {
  /** null when the cognitive plane did not answer. */
  concepts: readonly StockConcept[] | null
  /** null when the claim store did not answer. */
  claims: readonly StockClaim[] | null
  /** null when the library source list did not answer. */
  sources: readonly StockSource[] | null
  /** null when the library tree did not answer. */
  topics: readonly StockTopic[] | null
}

const CONFIRMED_CONCEPT = 'CONFIRMED'
const CLAIM_CONFIRMED = 'confirmed'
const CLAIM_CANDIDATE = 'candidate'

type ClaimTally = { evidenced: number; confirmed: number; candidate: number; disputed: number }

/**
 * Concept rows for the stock count.
 * The universe payload keeps its 200-row cap. The world graph already reads a wider window,
 * so a confirmed concept that fell off the cap still counts when that graph names its domain.
 * A capped universe with no graph is not a verified count.
 */
export function conceptsForStock(
  indexConcepts: readonly StockConcept[] | null,
  graphNodes: readonly StockGraphNode[] | null,
  domainIds: ReadonlySet<string>,
  indexCapped: boolean,
): readonly StockConcept[] | null {
  // A failed universe read is unknown; graph placements use DomainCandidate ids, not shelf ids.
  if (indexConcepts === null) return null
  if (graphNodes === null) return indexCapped ? null : indexConcepts
  const graphConcepts = graphNodes.filter((node) => node.kind === 'CONCEPT' && node.id)
  if (graphConcepts.length === 0) return indexCapped ? null : indexConcepts
  const fromIndex = new Map((indexConcepts ?? []).map((concept) => [concept.id, concept]))
  const out: StockConcept[] = []
  const seen = new Set<string>()
  for (const node of graphConcepts) {
    const known = fromIndex.get(node.id)
    const placement = node.domain_placements?.find((row) => row.domain_ref && domainIds.has(row.domain_ref))?.domain_ref
    const domainId = known && domainIds.has(known.domainId) ? known.domainId : placement
    if (!domainId) continue
    seen.add(node.id)
    const lifecycle = known?.lifecycle
      ?? ((node.lifecycle ?? node.status) === CONFIRMED_CONCEPT ? CONFIRMED_CONCEPT : 'CANDIDATE')
    out.push({ id: node.id, domainId, lifecycle })
  }
  for (const concept of indexConcepts ?? []) {
    if (seen.has(concept.id) || !domainIds.has(concept.domainId)) continue
    out.push(concept)
  }
  return out
}

function claimReadable(claim: StockClaim): boolean {
  return typeof claim.id === 'string' && claim.id !== ''
    && typeof claim.status === 'string'
    && typeof claim.support_count === 'number' && Number.isFinite(claim.support_count)
}

/** A claim with topic ids is in this library feed. Empty or missing ids are another store's shape. */
function namesLibraryTopics(claim: StockClaim): boolean {
  return Array.isArray(claim.topic_ids) && claim.topic_ids.length > 0
}

function conceptCounts(domains: readonly MapStockDomain[], concepts: StockFeeds['concepts']): Map<string, number | null> {
  const counts = new Map<string, number | null>(domains.map((d) => [d.id, concepts === null ? null : 0]))
  if (concepts === null) return counts
  const seen = new Set<string>()
  for (const concept of concepts) {
    if (concept.lifecycle !== CONFIRMED_CONCEPT || !counts.has(concept.domainId)) continue
    const key = `${concept.domainId}\0${concept.id}`
    if (seen.has(key)) continue
    seen.add(key)
    counts.set(concept.domainId, (counts.get(concept.domainId) ?? 0) + 1)
  }
  return counts
}

/** First domain id for a label or its shelf string. A later domain with the same string does not receive another copy. */
function canonicalIdByLabel(domains: readonly MapStockDomain[]): Map<string, string> {
  const byLabel = new Map<string, string>()
  for (const domain of domains) {
    if (!byLabel.has(domain.label)) byLabel.set(domain.label, domain.id)
    if (domain.shelfLabel && !byLabel.has(domain.shelfLabel)) byLabel.set(domain.shelfLabel, domain.id)
  }
  return byLabel
}

function claimDomainId(claim: StockClaim, domainByTopic: ReadonlyMap<string, string>): string | null {
  for (const topicId of claim.topic_ids ?? []) {
    const id = domainByTopic.get(topicId)
    if (id) return id
  }
  return null
}

function claimCounts(
  domains: readonly MapStockDomain[],
  claims: StockFeeds['claims'],
  topics: StockFeeds['topics'],
): { rows: Map<string, ClaimTally | null>; unplaced: number | null } {
  const unknown = new Map<string, ClaimTally | null>(domains.map((d) => [d.id, null]))
  if (claims === null || topics === null) return { rows: unknown, unplaced: null }
  const byLabel = canonicalIdByLabel(domains)
  const domainByTopic = new Map<string, string>()
  for (const topic of topics) {
    if (!topic.topicId) continue
    const id = byLabel.get(topic.domainLabel)
    if (id) domainByTopic.set(topic.topicId, id)
  }
  const placeable = (claim: StockClaim) => claim.status === CLAIM_CONFIRMED || claim.status === CLAIM_CANDIDATE
  const tallies = new Map<string, ClaimTally>(domains.map((d) => [d.id, { evidenced: 0, confirmed: 0, candidate: 0, disputed: 0 }]))
  const seen = new Set<string>()
  let poison = false
  let unplaced = 0
  for (const claim of claims) {
    if (!claimReadable(claim) || seen.has(claim.id)) continue
    if (!namesLibraryTopics(claim)) {
      if (!placeable(claim)) continue
      seen.add(claim.id)
      unplaced += 1
      continue
    }
    const id = claimDomainId(claim, domainByTopic)
    if (!id) {
      if (placeable(claim)) poison = true
      continue
    }
    if (!placeable(claim)) continue
    seen.add(claim.id)
    const tally = tallies.get(id)
    if (!tally) continue
    if (claim.status === CLAIM_CONFIRMED) {
      tally.confirmed += 1
      if (claim.support_count > 0) tally.evidenced += 1
      if (claim.review === 'disputed' && claim.support_count > 0) tally.disputed += 1
    } else if (claim.status === CLAIM_CANDIDATE) {
      tally.candidate += 1
    }
  }
  // One confirmed or candidate claim that names topics and matches no domain makes every tally unknown.
  return { rows: poison ? unknown : tallies, unplaced }
}

function sourceCounts(domains: readonly MapStockDomain[], sources: StockFeeds['sources']): Map<string, number | null> {
  if (sources === null) return new Map(domains.map((d) => [d.id, null]))
  const byLabel = canonicalIdByLabel(domains)
  const byId = new Set(domains.map((d) => d.id))
  const counts = new Map<string, number>(domains.map((d) => [d.id, 0]))
  const seen = new Set<string>()
  for (const source of sources) {
    if (!source.id || seen.has(source.id)) continue
    const id = byId.has(source.domain) ? source.domain : byLabel.get(source.domain)
    if (!id) continue
    seen.add(source.id)
    counts.set(id, (counts.get(id) ?? 0) + 1)
  }
  return counts
}

/** One row per domain, in the same order. Listed children are not counts. */
export function aggregateDomainStock(domains: readonly MapStockDomain[], feeds: StockFeeds): DomainStockCounts[] {
  const concepts = conceptCounts(domains, feeds.concepts)
  const claims = claimCounts(domains, feeds.claims, feeds.topics)
  const sources = sourceCounts(domains, feeds.sources)
  return domains.map((d) => {
    const claim = claims.rows.get(d.id) ?? null
    return {
      id: d.id,
      confirmedConcepts: concepts.get(d.id) ?? null,
      evidencedClaims: claim ? claim.evidenced : null,
      confirmedClaims: claim ? claim.confirmed : null,
      candidateClaims: claim ? claim.candidate : null,
      uniqueSources: sources.get(d.id) ?? null,
      disputedClaims: claim ? claim.disputed : null,
      unplacedClaims: claims.unplaced,
    }
  })
}
