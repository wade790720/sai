import { fetchJson } from './http'

export type ProviderKeyStatus = {
  id: string
  label: string
  env: string
  tier: 'paid' | 'free' | string
  provider: string
  docs_url: string
  note?: string
  configured: boolean
  hint?: string | null
}

export type RouteHealthState = 'AVAILABLE' | 'DEGRADED' | 'BLOCKED' | 'UNKNOWN' | 'NOT_CONFIGURED' | 'UNVERIFIED'

export type RouteState = {
  provider: string
  model: string
  health: RouteHealthState
  last_success_at: string | null
  last_failure_at: string | null
  last_checked_at: string | null
  last_latency_ms: number | null
  last_error_code: string | null
  last_error_category: string | null
  last_provider_error_code: string | null
  last_safe_error_message: string | null
  cooldown_until: string | null
}

export type ObservedUsage = {
  provider: string
  model: string
  requests: number
  input_tokens: number
  output_tokens: number
  cached_tokens: number
  first_at: string
  last_at: string
}

/** Only ever filled from an official API that returned both numbers. */
export type ReportedUsage = { used: number; limit: number; unit: string } | null

/** MODEL-CHAIN-001: one model in a provider's chain, as routing sees it now. */
export type ChainModel = {
  model: string
  first: boolean
  in_use?: boolean
  health: RouteHealthState
  cooldown_until: string | null
  last_error_code: string | null
}

export type ProviderCard = {
  id: string
  label: string
  kind: 'cloud' | 'local' | 'subscription'
  /** How the provider bills; shown in the chain list. */
  billing?: 'subscription' | 'free' | 'paid' | 'local'
  /** Its host is this computer. */
  local?: boolean
  /** false: used only when it leads the chain, never fallen back to. */
  fallback?: boolean
  configured: boolean
  enabled: boolean
  /** Env var that fixes the switch on or off; Settings cannot change it. */
  enabled_forced_by?: string | null
  /** Sign-in state of a subscription provider; null for key providers. */
  login?: {
    state: 'SIGNED_IN' | 'SIGNED_OUT' | 'NOT_CHATGPT' | 'NOT_FOUND' | 'CHECK_FAILED'
    in_progress: boolean
  } | null
  credential: { env: string; hint: string | null; docs_url: string; key_count?: number; note?: string } | null
  model: string
  model_source: 'settings' | 'environment' | 'config'
  env_var: string | null
  env_model: string | null
  config_model: string | null
  env_overridden: boolean
  endpoint: string | null
  known_models: string[]
  health: RouteHealthState
  route: RouteState | null
  other_routes: RouteState[]
  usage_observed: ObservedUsage[]
  usage_provider_reported: ReportedUsage
  usage_capability: string
  /** MODEL-CHAIN-001: one entry per configured capability; [] without a model_chain. */
  model_chain?: { capability: string; models: ChainModel[] }[]
  chain_next?: { model: string; position: number; length: number } | null
}

export type ControlCenter = {
  active: { provider: string; model: string; latency_ms: number | null; at: string } | null
  next_route: { provider: string; model: string; chain_position?: number; chain_length?: number } | null
  fallback_order: string[]
  unavailable_routes: number
  providers: ProviderCard[]
  /** The background model check: models still waiting this round, by provider. */
  check_all?: CheckAll | null
}

export type CheckAll = {
  running: boolean
  checking: Record<string, string[]>
  started_at: string | null
  finished_at: string | null
}

export type RouteCheck = {
  ok: boolean
  provider: string
  model: string
  latency_ms?: number | null
  error_code: string | null
  native_code?: string | null
  http_status?: number | null
  message: string | null
  /** ISO-8601, or null when this check left the route out of cooldown. */
  cooldown_until?: string | null
  /** Null when the check succeeded. */
  reason?: 'rate_limit' | 'quota' | 'auth' | 'provider_error' | null
  /** Tokens the provider reported for this one call. Absent when it reported none. */
  usage?: { input_tokens: number; output_tokens: number; total_tokens: number } | null
}

/** RUNTIME-SETTINGS-003: may Read-Now have a model transcribe a YouTube video
 *  that has no transcript? `source`: settings | config | default. */

export type ReadNowSettings = { youtube_model_transcript: boolean; source: string; active: boolean }

export async function runtimeReadNowSettings(): Promise<ReadNowSettings> {
  return fetchJson('/v1/settings/read-now')
}

export async function runtimeSetReadNowSettings(on: boolean): Promise<ReadNowSettings> {
  return fetchJson('/v1/settings/read-now', {
    method: 'POST',
    body: JSON.stringify({ youtube_model_transcript: on }),
  })
}

/** ADR-073 / ADR-074: the Reflex switches (each off by default). `active` also needs the key. */
export type ReflexSwitches = { jev_shadow: boolean; jev_domain_shadow: boolean; jev_evidence_formal: boolean }
export type ReflexSettings = ReflexSwitches & { key_configured: boolean; active: boolean }

export async function runtimeReflexSettings(): Promise<ReflexSettings> {
  return fetchJson('/v1/settings/reflex')
}

export async function runtimeSetReflexSettings(change: Partial<ReflexSwitches>): Promise<ReflexSettings> {
  return fetchJson('/v1/settings/reflex', {
    method: 'POST',
    body: JSON.stringify(change),
  })
}

export async function runtimeProviders(): Promise<ControlCenter> {
  return fetchJson('/v1/providers')
}

/** The Owner's provider order and who may be fallback (MODEL-CHAIN-SETTINGS-001). */
export async function runtimeProviderChain(chain: {
  order: string[]
  fallback: Record<string, boolean>
}): Promise<ControlCenter> {
  return fetchJson('/v1/providers/chain', { method: 'POST', body: JSON.stringify(chain) })
}

/** Change a route's model/enabled/quota. Applies on the next request; a model
 *  change is tested right away with the smallest real request, unless
 *  `check: false` (Home): then it is only saved and the route is UNVERIFIED
 *  until a real turn answers on it. */
export async function runtimeProviderSettings(
  id: string,
  change: {
    model?: string
    check?: boolean
    enabled?: boolean
  },
): Promise<ControlCenter & { check: RouteCheck | null; verified?: false }> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/settings`, {
    method: 'POST',
    body: JSON.stringify(change),
  })
}

/** RUNTIME-SETTINGS-GROQ-001: the models this key can use, from the
 * provider's own /models (cached server-side), or the config fallback. */
export type ProviderModelCatalog = {
  provider: string
  models: string[]
  source: 'live' | 'config'
  current_model: string
  current_listed: boolean | null
  error: string | null
}

export async function runtimeProviderModels(id: string, refresh = false): Promise<ProviderModelCatalog> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/models${refresh ? '?refresh=1' : ''}`)
}

/** Start one background round that checks every model of each enabled provider. Answers at once. */
export async function runtimeProviderCheckAll(): Promise<ControlCenter & { started: boolean }> {
  return fetchJson('/v1/providers/check-all', { method: 'POST', body: '{}' })
}

export async function runtimeProviderCheck(
  id: string,
  model?: string,
): Promise<ControlCenter & { check: RouteCheck | null }> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/check`, {
    method: 'POST',
    body: JSON.stringify(model ? { model } : {}),
  })
}

export async function runtimeProviderLogin(id: string): Promise<ControlCenter & { login: string }> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/login`, { method: 'POST', body: '{}' })
}

export async function runtimeProviderLogout(id: string): Promise<ControlCenter> {
  return fetchJson(`/v1/providers/${encodeURIComponent(id)}/logout`, { method: 'POST', body: '{}' })
}

/** Save allowlisted keys to local `.env.local` via Sai runtime. Never store in browser. */
export async function runtimeSaveProviderKeys(
  keys: Partial<
    Record<'openai' | 'anthropic' | 'kimi' | 'groq' | 'qwen' | 'nvidia' | 'cerebras' | 'tavily', string>
  >,
): Promise<{
  ok: boolean
  written: string[]
  skipped: string[]
  providers: ProviderKeyStatus[]
}> {
  return fetchJson('/v1/providers/keys', {
    method: 'POST',
    body: JSON.stringify(keys),
  })
}

/** Drop allowlisted keys from local `.env.local`. A key set in the system environment stays. */
export async function runtimeRemoveProviderKeys(ids: 'tavily'[]): Promise<{ ok: boolean; removed: string[] }> {
  return fetchJson('/v1/providers/keys', {
    method: 'POST',
    body: JSON.stringify({ remove: ids }),
  })
}

/** Whether this Workspace still owes the first-run flow: never finished, and holds nothing yet. */
export const runtimeFirstRun = () => fetchJson<{ tenant_id: string; done: boolean; empty: boolean; needed: boolean }>('/v1/first-run')

export const runtimeFirstRunDone = (body: { auto_organize?: boolean; max_tokens?: number; max_cost_usd?: number; price_per_mtok_usd?: number; provider?: string | null; egress_host?: string | null } = {}) =>
  fetchJson<{ done: boolean }>('/v1/first-run', { method: 'POST', body: JSON.stringify(body) })

export type McpReadConsent = { ok?: boolean; v: number; allowed: boolean }

/** The one switch for a local MCP client. Off unless the person turned it on. */
export const runtimeMcpRead = () => fetchJson<McpReadConsent>('/v1/settings/mcp-read')

export const runtimeSetMcpRead = (allowed: boolean) =>
  fetchJson<McpReadConsent>('/v1/settings/mcp-read', {
    method: 'POST',
    body: JSON.stringify({ allowed }),
  })
