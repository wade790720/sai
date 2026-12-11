import { fetchJson } from './http'
import { claimsChanged } from './claimsEvent'

export type ResearchSourceSummary = {
  url?: string
  host?: string
  title?: string
  state: 'ACQUIRED_CURRENT_RUN' | 'HISTORICAL_REFERENCE' | 'UNVERIFIED_LEGACY' | 'FAILED' | 'UNSUPPORTED'
  failure_code?: string
  acquisition_mode?: string
  cite_id?: string
  fetched_at?: string
  original_fetched_at?: string
  included_at?: string
  /** LIVING-004B.1: a recalled Candidate's own trust class and governance status. */
  trust?: 'SOURCE_GROUNDED' | 'USER_STATEMENT' | 'MODEL_INFERENCE' | 'UNVERIFIED_LEGACY' | 'UNKNOWN'
  candidate_status?: string
  /** The fetch was still running at the deadline and its result was dropped. */
  abandoned?: boolean
}

export type ResearchSummary = {
  research_run_id: string
  state: string
  stop_reason?: string | null
  trigger_origin?: string
  client_turn_id?: string | null
  request?: string
  created_at?: string
  terminal_at?: string | null
  limitations: string[]
  sources: ResearchSourceSummary[]
  claims: ResearchClaim[]
  /** Links / re-included items this run set out to read (for live progress). */
  planned_sources?: number
  /** LIVING-004C: consent, refusal and every executed query (refused ones never left). */
  search?: ResearchSearchSummary
}

/** LIVING-004D: one piece of evidence, a checked short quote from a current-run source. */
export type ResearchEvidence = {
  cite_id: string | null
  quote: string
  quote_found: boolean
  /** SUPPORTS | CHALLENGES | CONTEXT_ONLY | INSUFFICIENT | QUOTE_MISMATCH, always model-derived */
  relation: string
  model_relation?: string
  downgrade_reason?: string | null
  group?: string | null
  source_type?: string | null
  source_role?: string | null
  period?: string[]
  source_date?: string | null
  fetched_at?: string | null
}

export type ResearchClaim = {
  claim: string
  status: string
  cite_ids: string[]
  relation_origin?: string
  external_verification?: string
  independent_sources?: number
  supporting?: ResearchEvidence[]
  challenging?: ResearchEvidence[]
  context?: ResearchEvidence[]
  unmatched?: ResearchEvidence[]
  limitations?: string[]
  unresolved?: string[]
}

/** LIVING-004D: what proposing a claim as Knowledge WOULD be. Read-only: nothing is saved. */
export type ResearchClaimPreview = {
  claim: string
  wording: string
  edited: boolean
  status: string
  supporting: ResearchEvidence[]
  challenging: ResearchEvidence[]
  context: ResearchEvidence[]
  limitations: string[]
  unresolved: string[]
  relation_origin: string
  external_verification: string
  confirmation_means: string
  provenance: { origin: string; support?: string | null; source_refs?: string[]; revised_from?: { claim: string; support: string | null; source_refs: string[] } }
  would_be: { kind: string; status: string }
  eligible: boolean
  reasons: string[]
  can_save: boolean
  save_blocked: string | null
  proposed_candidate_id: string | null
  evidence_scope: 'CURRENT_WORDING' | 'ORIGINAL_CLAIM_ONLY'
}

export async function runtimeResearchClaimPreview(runId: string, index: number, wording?: string): Promise<ResearchClaimPreview> {
  const data = await fetchJson<{ ok: boolean; preview: ResearchClaimPreview }>(
    `/v1/research/${encodeURIComponent(runId)}/claims/${index}/preview`,
    { method: 'POST', body: JSON.stringify(wording ? { wording } : {}) },
  )
  return data.preview
}

/** The person's explicit Save. Writes the claim store and tells the star map to refetch. */
export async function runtimeResearchClaimPropose(runId: string, index: number, wording?: string): Promise<{ candidate: { id: string }; existing: boolean }> {
  const result = await fetchJson<{ ok: boolean; candidate: { id: string }; existing: boolean }>(
    `/v1/research/${encodeURIComponent(runId)}/claims/${index}/propose`,
    { method: 'POST', body: JSON.stringify(wording ? { wording } : {}) },
  )
  claimsChanged()
  return result
}

export type ResearchSearchSummary = {
  requested: boolean
  refused: string | null
  provider: string | null
  max_searches: number | null
  calls: number
  /** In the provider's own unit (Tavily: credits). */
  cost: number
  unit: string | null
  unfetched_leads: number
  queries: { query: string; origin: string | null; status: string; billing_outcome: string | null; sources: number }[]
  refused_queries: number
}

export type SearchConsentGrant = { granted: true; provider: string; egress_host: string; max_searches: number }

/** LIVING-004C: whether web search can be offered, and on what terms. Never the key. */
export type SearchStatus = {
  available: boolean
  enabled: boolean
  workspace_allowed: boolean
  key_configured: boolean
  reading_enabled: boolean
  provider: string
  egress_host: string
  max_searches_per_run: number
  /** The provider's own unit, Tavily: 'credits', Brave: 'usd'. Never mixed with model usage. */
  budget_unit: string
  cost_per_search: number
  monthly_budget: number
  spent_this_month: number
  /** The server-side variable NAME the key must be in (never the key). */
  key_env: string
  /** ADR-066: the person's standing consent; `active` is false while search is unavailable. */
  standing_consent?: StandingSearchConsent | null
}

export type StandingSearchConsent = {
  active: boolean
  granted_at: string
  provider: string
  egress_host: string
  max_searches_per_run: number
}

export async function runtimeSearchStatus(): Promise<SearchStatus> {
  return fetchJson('/v1/settings/research-search')
}

export async function runtimeSetSearchPermission(allowed: boolean): Promise<SearchStatus> {
  return fetchJson('/v1/settings/research-search', {
    method: 'POST',
    body: JSON.stringify({ workspace_allowed: allowed }),
  })
}

/** ADR-066: grant or revoke "Let Sai search the web when needed". */
export async function runtimeSetStandingSearchConsent(on: boolean): Promise<SearchStatus> {
  return fetchJson('/v1/settings/research-search', {
    method: 'POST',
    body: JSON.stringify({ standing_consent: on }),
  })
}

export async function runtimeResearchList(limit = 20): Promise<ResearchSummary[]> {
  const data = await fetchJson<{ ok: boolean; runs: ResearchSummary[] }>(`/v1/research?limit=${limit}`)
  return data.runs
}

export async function runtimeResearchRun(id: string): Promise<ResearchSummary> {
  const data = await fetchJson<{ ok: boolean; run: ResearchSummary }>(`/v1/research/${encodeURIComponent(id)}`)
  return data.run
}

/** Cooperative: stops before the next stage; a stage already running finishes. */
export async function runtimeResearchCancel(clientTurnId: string): Promise<ResearchSummary> {
  const data = await fetchJson<{ ok: boolean; run: ResearchSummary }>('/v1/research/cancel', {
    method: 'POST',
    body: JSON.stringify({ client_turn_id: clientTurnId }),
  })
  return data.run
}
