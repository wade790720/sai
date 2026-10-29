import type { Excerpt, KnowledgeCandidate, PersonalUniverseView, PersonalWorldGraph } from '../../../lib/runtimeApi'
import { isKnowledge } from '../shell/useHomeLive'

/**
 * Real runtime data -> the Knowledge zoom levels (V4 production plan, M3).
 *
 * Inputs: `/v1/universe` candidates (CONCEPT, CLAIM, RELATION, EVIDENCE; REJECTED
 * and growth-event records dropped by the same rule the orbit counts with),
 * `/v1/world/graph` domains and placements, and the person's highlights.
 * Nothing here is invented: an object with no domain goes to one "Unplaced"
 * group, a highlight with no concept on this map goes to "Unfiled" (ADR-058).
 * Highlights are projected next to concepts; they never become Knowledge (ADR-064).
 */

/** What the person sees: confirmed by them, or still a candidate. Never more. */
export type Lifecycle = 'CONFIRMED' | 'CANDIDATE'

export interface KSource { id: string; label: string }
/** `revision`: what a rename must name (KNOWLEDGE-GOV-001), from the candidate's metadata. */
/** `placements`: its active placements (id, domain) on the graph, which a move detaches (KNOWLEDGE-NODE-EDIT). */
export interface KConcept { id: string; label: string; description: string; lifecycle: Lifecycle; domainId: string; sources: KSource[]; revision: number; placements: { id: string; domainId: string }[] }
export interface KClaim { id: string; statement: string; lifecycle: Lifecycle; conceptIds: string[]; sources: KSource[] }
export interface KEvidence { id: string; summary: string; stance: string; evidenceType: string; lifecycle: Lifecycle; targetId: string; sources: KSource[] }
export interface KRelation { id: string; from: string; to: string; type: string; lifecycle: Lifecycle }
/** `galaxy`: drawn from a seed galaxy, not a Domain on the graph, so nothing can be placed into it. */
export interface KDomain { id: string; label: string; /** The stable label, set when a plain name is shown instead (ADR-074). */ formal?: string; lifecycle: Lifecycle; unplaced?: boolean; galaxy?: boolean; concepts: KConcept[] }

export const UNPLACED = 'domain:unplaced'
/** `/v1/universe` returns at most this many rows (before growth-event records are dropped). */
export const UNIVERSE_LIMIT = 200
/** The page loads at most this many highlights in one call (HighlightStore). */
export const HIGHLIGHT_LIMIT = 500

export const TYPE_ORDER = ['concepts', 'claims', 'evidence', 'relations'] as const
export type Counts = Record<(typeof TYPE_ORDER)[number] | 'highlights', number>

export interface KnowledgeIndex {
  /** Largest first; Unplaced last. */
  domains: KDomain[]
  domain: Map<string, KDomain>
  concept: Map<string, KConcept>
  claim: Map<string, KClaim>
  evidence: Map<string, KEvidence>
  relations: KRelation[]
  domainOf: Map<string, string>
  claimsOf: Map<string, KClaim[]>
  /** By target: a concept, a claim or a relation id. */
  evidenceOf: Map<string, KEvidence[]>
  relationsOf: Map<string, KRelation[]>
  /** Claims no relation ties to a concept on this map. Drawn with Unplaced. */
  looseClaims: KClaim[]
  highlightsOf: Map<string, Excerpt[]>
  /** No concept, or a concept that is not on this map. */
  unfiled: Excerpt[]
  counts: (domainId: string) => Counts
  /** Equal to the runtime lists after the Knowledge filter. */
  totals: { concepts: number; confirmed: number; claims: number; evidence: number; relations: number; domains: number; highlights: number; unfiled: number }
  /** The runtime list stopped at its limit: the map shows the first part only. */
  capped: { knowledge: boolean; highlights: boolean }
}

const rec = (v: unknown): Record<string, unknown> => (v && typeof v === 'object' ? (v as Record<string, unknown>) : {})
const str = (v: unknown) => (typeof v === 'string' ? v.trim() : '')
const push = <K, V>(m: Map<K, V[]>, k: K, v: V) => { const list = m.get(k); if (list) list.push(v); else m.set(k, [v]) }
const lifecycleOf = (c: KnowledgeCandidate): Lifecycle => ((c.lifecycle ?? c.status) === 'CONFIRMED' ? 'CONFIRMED' : 'CANDIDATE')
const refSources = (refs: string[] | undefined, names?: Map<string, string>): KSource[] =>
  (refs ?? []).filter(Boolean).map((r) => ({ id: r, label: names?.get(r) ?? r }))

/**
 * Owner 2026-10-28: a source is shown by its title, not by the key Knowledge cites it with.
 * One upload folder is one key, so a key with several files shows the first title and "+N".
 */
export function sourceNames(rows: { title: string; refs?: string[] }[]): Map<string, string> {
  const byRef = new Map<string, string[]>()
  for (const row of rows) for (const ref of row.refs ?? []) push(byRef, ref, row.title)
  return new Map([...byRef].map(([ref, titles]) => [ref, titles.length > 1 ? `${titles[0]} +${titles.length - 1}` : titles[0]]))
}

export interface KnowledgeInput {
  universe: Pick<PersonalUniverseView, 'candidates'> & { universe?: { galaxies?: PersonalUniverseView['universe']['galaxies'] } } | null
  graph: Pick<PersonalWorldGraph, 'domains' | 'placements'> | null
  highlights: Excerpt[]
  unplacedLabel: string
  /** Source key → title, from the library. Without it a source shows its key. */
  sourceNames?: Map<string, string>
}

export function buildKnowledgeIndex({ universe, graph, highlights, unplacedLabel, sourceNames: names }: KnowledgeInput): KnowledgeIndex {
  const rows = (universe?.candidates ?? []).filter(isKnowledge)
  // A relation or evidence may name a candidate by its store id or by its payload id (concept.<slug>).
  const canon = new Map<string, string>()
  for (const c of rows) {
    canon.set(c.id, c.id)
    const pid = str(rec(c.payload).id)
    if (pid && !canon.has(pid)) canon.set(pid, c.id)
  }
  const resolve = (ref: unknown) => canon.get(str(ref)) ?? ''

  // Domains: a placement into an active Domain candidate, the confirmed one first; else an assigned galaxy.
  const domain = new Map<string, KDomain>()
  for (const d of graph?.domains ?? []) {
    if (d.lifecycle === 'REJECTED') continue
    const plain = d.display_name?.trim()
    domain.set(d.id, { id: d.id, label: plain || d.label, formal: plain && plain !== d.label ? d.label : undefined, lifecycle: d.lifecycle === 'CONFIRMED' ? 'CONFIRMED' : 'CANDIDATE', concepts: [] })
  }
  const placed = new Map<string, string>()
  const placementsOf = new Map<string, { id: string; domainId: string }[]>()
  const placements = [...(graph?.placements ?? [])].filter((p) => p.lifecycle !== 'REJECTED' && domain.has(p.domain_ref))
  placements.sort((a, b) => Number(b.lifecycle === 'CONFIRMED') - Number(a.lifecycle === 'CONFIRMED'))
  // shortcut: a concept placed in two domains is drawn in its first one only; draw it in each when people place concepts twice.
  // knowledge_ref is the candidate store id today (domain_formation.py); a payload id resolves too.
  for (const p of placements) {
    const ref = resolve(p.knowledge_ref) || p.knowledge_ref
    if (!placed.has(ref)) placed.set(ref, p.domain_ref)
    push(placementsOf, ref, { id: p.id, domainId: p.domain_ref })
  }
  const galaxies = new Map((universe?.universe?.galaxies ?? []).map((g) => [g.id, g]))

  const unplaced: KDomain = { id: UNPLACED, label: unplacedLabel, lifecycle: 'CANDIDATE', unplaced: true, concepts: [] }
  const concept = new Map<string, KConcept>()
  const domainOf = new Map<string, string>()
  for (const c of rows) {
    if (c.kind !== 'CONCEPT') continue
    const pay = rec(c.payload)
    let domId = placed.get(c.id) ?? ''
    const gid = c.placement?.method === 'assigned' ? c.placement.galaxy_id : null
    const galaxy = gid ? galaxies.get(gid) : undefined
    // A PROPOSED galaxy is not part of the universe yet (universe.py GalaxyStatus): its concepts stay Unplaced.
    if (!domId && galaxy && galaxy.status !== 'PROPOSED') {
      if (!domain.has(galaxy.id)) domain.set(galaxy.id, { id: galaxy.id, label: galaxy.label, lifecycle: galaxy.status === 'ACTIVE' ? 'CONFIRMED' : 'CANDIDATE', galaxy: true, concepts: [] })
      domId = galaxy.id
    }
    const d = domain.get(domId) ?? unplaced
    const k: KConcept = {
      id: c.id, label: c.display_title || c.title, description: str(pay.description), lifecycle: lifecycleOf(c), domainId: d.id, sources: refSources(c.source_refs, names),
      revision: Number(rec(c.metadata).revision) || 0, placements: placementsOf.get(c.id) ?? [],
    }
    concept.set(k.id, k)
    domainOf.set(k.id, d.id)
    d.concepts.push(k)
  }

  const relations: KRelation[] = []
  const relationsOf = new Map<string, KRelation[]>()
  const claim = new Map<string, KClaim>()
  for (const c of rows) {
    if (c.kind !== 'CLAIM') continue
    const pay = rec(c.payload)
    const sources = Array.isArray(pay.sources)
      ? pay.sources.map(rec).map((s) => ({ id: str(s.source_ref) || str(s.url) || str(s.content_hash) || str(s.cite_id), label: names?.get(str(s.source_ref)) || str(s.host) || str(s.url) || str(s.source_ref) || str(s.cite_id) })).filter((s) => s.id)
      : []
    claim.set(c.id, { id: c.id, statement: str(pay.statement) || c.display_title || c.title, lifecycle: lifecycleOf(c), conceptIds: [], sources })
  }
  const claimsOf = new Map<string, KClaim[]>()
  for (const c of rows) {
    if (c.kind !== 'RELATION') continue
    const pay = rec(c.payload)
    const from = resolve(pay.source_ref), to = resolve(pay.target_ref)
    // An end that is not in this list (rejected, or past the runtime limit) is not drawn or counted.
    if (!from || !to) continue
    const r: KRelation = { id: c.id, from, to, type: str(pay.relation_type) || 'RELATED_TO', lifecycle: lifecycleOf(c) }
    relations.push(r)
    // A relation between a claim and a concept is what ties the claim to that concept.
    for (const [a, b] of [[from, to], [to, from]]) {
      const cl = claim.get(a)
      if (cl && concept.has(b) && !cl.conceptIds.includes(b)) { cl.conceptIds.push(b); push(claimsOf, b, cl) }
    }
    if (concept.has(from) && concept.has(to)) { push(relationsOf, from, r); if (to !== from) push(relationsOf, to, r) }
  }
  const looseClaims = [...claim.values()].filter((c) => !c.conceptIds.length)

  const evidence = new Map<string, KEvidence>()
  const evidenceOf = new Map<string, KEvidence[]>()
  for (const c of rows) {
    if (c.kind !== 'EVIDENCE') continue
    const pay = rec(c.payload)
    const e: KEvidence = {
      id: c.id, summary: str(pay.summary) || c.display_title || c.title, stance: str(pay.stance).toUpperCase() || 'SUPPORTS',
      evidenceType: str(pay.evidence_type), lifecycle: lifecycleOf(c), targetId: resolve(pay.target_ref), sources: refSources(c.source_refs, names),
    }
    if (!e.targetId) continue
    evidence.set(e.id, e)
    push(evidenceOf, e.targetId, e)
  }

  const highlightsOf = new Map<string, Excerpt[]>()
  const unfiled: Excerpt[] = []
  for (const h of highlights) {
    const ref = h.filing.concept_ref ? resolve(h.filing.concept_ref) : ''
    if (concept.has(ref)) push(highlightsOf, ref, h)
    else unfiled.push(h)
  }

  if (unplaced.concepts.length || looseClaims.length) domain.set(UNPLACED, unplaced)
  const domains = [...domain.values()].sort((a, b) => Number(!!a.unplaced) - Number(!!b.unplaced) || b.concepts.length - a.concepts.length)

  const memo = new Map<string, Counts>()
  const counts = (domId: string): Counts => {
    const hit = memo.get(domId)
    if (hit) return hit
    const cs = domain.get(domId)?.concepts ?? []
    const ids = new Set(cs.map((c) => c.id))
    const claims = new Set(cs.flatMap((c) => claimsOf.get(c.id) ?? []))
    if (domId === UNPLACED) looseClaims.forEach((c) => claims.add(c))
    const out: Counts = {
      concepts: cs.length,
      claims: claims.size,
      evidence: [...cs.map((c) => c.id), ...[...claims].map((c) => c.id)].reduce((n, id) => n + (evidenceOf.get(id)?.length ?? 0), 0),
      relations: relations.filter((r) => ids.has(r.from) && ids.has(r.to)).length,
      highlights: cs.reduce((n, c) => n + (highlightsOf.get(c.id)?.length ?? 0), 0),
    }
    memo.set(domId, out)
    return out
  }

  return {
    domains, domain, concept, claim, evidence, relations, domainOf, claimsOf, evidenceOf, relationsOf, looseClaims, highlightsOf, unfiled, counts,
    totals: {
      concepts: concept.size,
      confirmed: [...concept.values()].filter((c) => c.lifecycle === 'CONFIRMED').length,
      claims: claim.size,
      evidence: evidence.size,
      relations: relations.length,
      domains: domains.filter((d) => !d.unplaced).length,
      highlights: highlights.length,
      unfiled: unfiled.length,
    },
    capped: { knowledge: (universe?.candidates.length ?? 0) >= UNIVERSE_LIMIT, highlights: highlights.length >= HIGHLIGHT_LIMIT },
  }
}

/** Nothing recorded yet: no Knowledge object and no Domain. Highlights alone do not fill the map. */
export const isEmptyKnowledge = (ix: KnowledgeIndex) => ix.totals.concepts + ix.totals.claims + ix.totals.evidence + ix.totals.relations + ix.totals.domains === 0

/** Domains a concept can be moved into: on the graph, not where it is drawn now. Unplaced and seed galaxies take no placement. */
export const moveTargets = (ix: KnowledgeIndex, cid: string): KDomain[] =>
  ix.domains.filter((d) => !d.unplaced && !d.galaxy && d.id !== ix.domainOf.get(cid))

/**
 * A move is two governed actions (WORLD-001D): attach the concept to the new
 * domain first, then detach each placement it has elsewhere. Attach first, so a
 * failed detach leaves the concept in both domains, never in none.
 */
export function movePlan(ix: KnowledgeIndex, cid: string, to: string): { attach: { knowledgeRef: string; domainRef: string }; detach: string[] } {
  return { attach: { knowledgeRef: cid, domainRef: to }, detach: (ix.concept.get(cid)?.placements ?? []).filter((p) => p.domainId !== to).map((p) => p.id) }
}
