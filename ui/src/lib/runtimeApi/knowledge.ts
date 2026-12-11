import { fetchJson, RuntimeHttpError } from './http'

export type GrowthDelta = {
  concepts_added: number
  relations_added: number
  evidence_added: number
  concepts_strengthened: number
  concepts_challenged: number
  galaxies_proposed: number
}

/** What a turn actually changed. Absent when nothing durable happened. The
 *  UI must never render a receipt for an empty delta. */
export type GrowthReceipt = {
  delta: GrowthDelta
  event_id: string | null
  created: { id: string; kind: string; title: string; status: string }[]
  /** ADR-087: the model that answered. */
  provider?: string | null
  model?: string | null
}

export type GrowthHistoryItem = {
  kind: 'strengthened' | 'challenged' | string
  mark: string
  summary: string
  note?: string | null
  rationale?: string | null
  created_at?: string
  origin?: string
  run_id?: string | null
  record_id?: string
}

export type KnowledgeCandidate = {
  id: string
  kind: string
  status: string
  title: string
  display_title?: string
  created_at: string
  payload?: Record<string, unknown>
  provenance?: Record<string, unknown>
  source_refs?: string[]
  /** LIB-IDEAL-004: distinct independent sources; versions of one document count once. */
  independent_source_count?: number
  run_id?: string | null
  confidence?: number | null
  metadata?: Record<string, unknown>
  /** Strengthen / challenge records attached to this Knowledge object. */
  growth_history?: GrowthHistoryItem[]
  recent_changes?: string
  /** False for reinforcement / growth-event records. Confirm/Reject must not show. */
  governable?: boolean
  /** LIVING-004R, read time only: QUOTE_CHECKED | ACTIVATED_SOURCE | UNVERIFIED (「來源尚未核驗」) | null. */
  grounding?: 'QUOTE_CHECKED' | 'ACTIVATED_SOURCE' | 'UNVERIFIED' | null
  /** Display grouping only (LIVING-003-LIVE-002). `status` stays the source of truth. */
  lifecycle?: 'PROVISIONAL' | 'CONFIRMED'
}

export type PersonalUniverseView = {
  universe: {
    id: string
    title: string
    owner_id: string
    workspace_id: string
  }
  growth_enabled: boolean
  totals: GrowthDelta
  candidates: KnowledgeCandidate[]
}

export async function runtimeUniverse(): Promise<PersonalUniverseView> {
  const data = await fetchJson<{ ok: boolean } & PersonalUniverseView>('/v1/universe')
  return data
}

export type SelfItemView = {
  id: string
  category: string
  title: string
  content: string
  origin: string
  lifecycle: string
  /** the earlier version this item replaced (an edit), if any */
  supersedes?: string | null
  /** a CONFIRMED inference whose confirmation is not about its current claim (ADR-063) */
  needs_reconfirmation?: boolean
  supporting_domain_ids?: string[]
  created_at?: string
  updated_at?: string
}

export type DomainCandidateView = {
  id: string
  label: string
  /** ADR-074: the plain name the person set; label stays the stable key. */
  display_name?: string | null
  lifecycle: string
  observation_count: number
  explicit_user_named: boolean
  formation_reason: string
  origin_mix: Record<string, number>
  independence_groups: string[]
}

export type DomainPlacementView = {
  id: string
  knowledge_ref: string
  domain_ref: string
  lifecycle: string
  observation_count: number
  explicit: boolean
  formation_reason: string
  origin_mix: Record<string, number>
  independence_groups: string[]
}

export type PersonalWorldGraph = {
  owner_id: string
  workspace_id: string
  universe_id: string
  self_items: SelfItemView[]
  domains: DomainCandidateView[]
  /** `derived_region_ids`: a concept with no placement of its own shows in its sources' regions (SAI-554). */
  knowledge_nodes: (KnowledgeCandidate & { domain_placements?: DomainPlacementView[]; derived_region_ids?: string[] })[]
  placements: DomainPlacementView[]
  metadata: {
    self_item_count: number
    domain_count: number
    knowledge_node_count: number
    placement_count: number
    unassigned_knowledge_count: number
  }
}

export interface WorldLink { a: string; b: string; count: number; since: string; concepts: { id: string; label: string }[] }
export interface WorldUnknown { id: string; question: string; asked: number; last_at: string; near: string }

/** Domain pairs that share a concept. Stored data only, no model. */
export async function runtimeWorldLinks(): Promise<WorldLink[]> {
  return (await fetchJson<{ links: WorldLink[] }>('/v1/world/links')).links
}

export interface WorldSnapshot {
  date: string
  domains: { id: string; source_count: number; concept_count: number }[]
  links: { a: string; b: string; count: number }[]
}

/** One stored snapshot per day, oldest first: numbers and ids only. The star map's timeline replays these. */
export async function runtimeWorldHistory(): Promise<WorldSnapshot[]> {
  const rows = (await fetchJson<{ snapshots: WorldSnapshot[] }>('/v1/world/history')).snapshots
  return [...rows].sort((x, y) => x.date.localeCompare(y.date))
}

/** Questions whose stored answer cited nothing, grouped, with how often they were asked. */
export async function runtimeWorldUnknowns(): Promise<WorldUnknown[]> {
  return (await fetchJson<{ unknowns: WorldUnknown[] }>('/v1/world/unknowns')).unknowns
}

export type DistrictAutomation = 'suggest' | 'tell' | 'do'
export interface DistrictOpen { k: 'red' | 'ask'; title: string; n?: number; ref?: string }
/** What the star-map panel of one domain shows. Every field is a stored fact. */
export interface WorldDistrict {
  sources: number
  since: string
  last_seen: string
  months: { month: string; sources: number }[]
  month: { sources_added: number | null; concepts_new: number }
  tidy: number
  goals: string[]
  opens: DistrictOpen[]
  opens_more: number
  automation: DistrictAutomation
}

export async function runtimeWorldDistricts(): Promise<Record<string, WorldDistrict>> {
  return (await fetchJson<{ districts: Record<string, WorldDistrict> }>(`/v1/world/districts?tz_offset_minutes=${-new Date().getTimezoneOffset()}`)).districts
}

export interface Together { since: string | null; today: string; conversations: number }

/** `since` is the local date of the earliest real record, null while there is none. */
export async function runtimeTogether(): Promise<Together> {
  return fetchJson<Together>(`/v1/workspace/together?tz_offset_minutes=${-new Date().getTimezoneOffset()}`)
}

export async function runtimeSetDomainAutomation(id: string, automation: DistrictAutomation): Promise<void> {
  await fetchJson(`/v1/world/domains/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify({ automation }) })
}

export async function runtimeWorldGraph(): Promise<PersonalWorldGraph> {
  const data = await fetchJson<{ ok: boolean; graph: PersonalWorldGraph }>('/v1/world/graph')
  return data.graph
}

export async function runtimeKnowledgeMerge(
  keep: string,
  drop: string[],
): Promise<{ keep: string; drop: string[]; citation_count: number }> {
  return fetchJson(`/v1/knowledge/merge`, {
    method: 'POST',
    body: JSON.stringify({ keep, drop }),
  })
}

export async function runtimeRejectCandidate(
  id: string,
  reason = '',
): Promise<KnowledgeCandidate> {
  const data = await fetchJson<{ ok: boolean; candidate: KnowledgeCandidate }>(
    `/v1/growth/candidates/${encodeURIComponent(id)}/reject`,
    { method: 'POST', body: JSON.stringify({ by: 'user', reason }) },
  )
  return data.candidate
}

/** KNOWLEDGE-FILE-PICKER: the person names a new concept, placed in `domainRef` when given. The same name again returns the one that exists. */
export async function runtimeCreateConcept(name: string, domainRef?: string): Promise<{ candidate: KnowledgeCandidate; existing: boolean }> {
  return fetchJson('/v1/growth/candidates', {
    method: 'POST',
    body: JSON.stringify({ kind: 'CONCEPT', canonical_name: name, ...(domainRef ? { domain_ref: domainRef } : {}) }),
  })
}

export async function runtimeAttachPlacement(
  knowledgeRef: string,
  domainRef: string,
): Promise<DomainPlacementView> {
  const data = await fetchJson<{ ok: boolean; placement: DomainPlacementView }>('/v1/world/placements', {
    method: 'POST',
    body: JSON.stringify({ knowledge_ref: knowledgeRef, domain_ref: domainRef }),
  })
  return data.placement
}

export async function runtimeDetachPlacement(id: string, reason = ''): Promise<DomainPlacementView> {
  const data = await fetchJson<{ ok: boolean; placement: DomainPlacementView }>(
    `/v1/world/placements/${encodeURIComponent(id)}`,
    { method: 'PATCH', body: JSON.stringify({ detach: true, reason }) },
  )
  return data.placement
}

/** One lexical match from the Workspace's Knowledge (`GET /v1/knowledge/search`). */
export type KnowledgeSearchItem = {
  scope_id: string
  bundle_id: string | null
  object_id: string
  source_id: string | null
  /** CONCEPT | CLAIM | EVIDENCE | CASE | PRINCIPLE | SOURCE … */
  type: string
  title: string
  excerpt: string
  score: number
}

export async function runtimeKnowledgeSearch(q: string, limit = 20): Promise<KnowledgeSearchItem[]> {
  const data = await fetchJson<{ ok: boolean; items: KnowledgeSearchItem[] }>(
    `/v1/knowledge/search?q=${encodeURIComponent(q)}`,
  )
  return (data.items || []).slice(0, limit)
}

/** An Outcome as GET /v1/runs/{id}/outcome returns it. DAILY_REVIEW outcomes are review reflections: no run, never learned from (ADR-065). */
export type GrowthOutcome = {
  id: string
  run_id: string
  created_at: string
  outcome_type: string
  result: string
  feedback: string
  user_confirmed: boolean
  origin: 'RUN' | 'DAILY_REVIEW'
  review_id: string | null
}

/** The latest Outcome of a run, or null when it has none. */
export async function runtimeRunOutcome(runId: string): Promise<GrowthOutcome | null> {
  try {
    return (await fetchJson<{ ok: boolean; outcome: GrowthOutcome }>(`/v1/runs/${encodeURIComponent(runId)}/outcome`)).outcome
  } catch (err) {
    if (err instanceof RuntimeHttpError && err.status === 404) return null
    throw err
  }
}

/** N2: "Useful" / "Not useful" on an answer, confirmed by the person. */
export async function runtimeRecordFeedback(runId: string, useful: boolean): Promise<GrowthOutcome> {
  const data = await fetchJson<{ ok: boolean; outcome: GrowthOutcome }>(`/v1/runs/${encodeURIComponent(runId)}/outcome`, {
    method: 'POST',
    body: JSON.stringify({ outcome_type: useful ? 'ACCEPTED' : 'REJECTED', user_confirmed: true }),
  })
  return data.outcome
}
