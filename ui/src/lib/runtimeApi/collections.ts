import type { Collection, Route } from '../../features/sai-home/collection/model'
import type { EgressRoute } from '../../features/home/attachments/model'
import { fetchJson, getRuntimeApiBase, httpError } from './http'

/** INTAKE-COLLECTION-001: one collection (folder, zip or multi-file drop). */
/** `looseIsNew`: a loose file (no folder, not from a zip) is its own original; it never versions an earlier file by name. */
export async function runtimeCreateCollection(name: string, looseIsNew = false): Promise<Collection> {
  const body = looseIsNew ? { name, loose_is_new: true } : { name }
  return (await fetchJson<{ collection: Collection }>('/v1/collections', { method: 'POST', body: JSON.stringify(body) })).collection
}

/** One file of a collection, through the attachment upload path. `path` is its place inside the collection, never a disk path. */
export async function runtimeUploadCollectionFile(collectionId: string, path: string, file: Blob, signal?: AbortSignal, source?: 'instagram'): Promise<void> {
  const res = await fetch(`${getRuntimeApiBase()}/v1/attachments`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/octet-stream', 'X-Sai-Collection': collectionId, 'X-Sai-Path': encodeURIComponent(path),
      ...(source ? { 'X-Sai-Source': source } : {}),
    },
    body: file,
    signal,
  })
  if (!res.ok) throw await httpError(res)
}

const collectionPost = async (id: string, action: string, body: object): Promise<Collection> =>
  (await fetchJson<{ collection: Collection }>(`/v1/collections/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify(body) })).collection

/** `activation_error`: the files are stored, and some or all are not active. The inventory sent again tries once more. */
export interface CollectionRead { collection: Collection; activation_error?: { error: string; failed: { path: string; error: string }[] } }
const collectionRead = (id: string, action: string, body: object) =>
  fetchJson<CollectionRead>(`/v1/collections/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify(body) })
export const runtimeCollectionInventory = (id: string) => collectionRead(id, 'inventory', {})
/** Read the text of this collection's images, sent only to the routes the person ticked. */
export const runtimeReadCollectionImages = (id: string, consent: EgressRoute[]) => collectionRead(id, 'read-images', { vision_consent: consent })
/** Inventory if still open, then activate every Knowledge file. Personal files stay unconfirmed. */
export async function runtimeReleaseCollection(id: string): Promise<{ collection: Collection; failed: { path: string; error: string }[] }> {
  return fetchJson(`/v1/collections/${encodeURIComponent(id)}/release`, { method: 'POST', body: '{}' })
}
export const runtimeConfirmCollection = (id: string, routes: Record<string, Route>) => collectionPost(id, 'confirm', { routes })
/** Activation is the Owner's step (LIVING-003): all Knowledge files, or one folder. */
export async function runtimeActivateCollection(id: string, folder?: string): Promise<{ collection: Collection; activated: string[] }> {
  return fetchJson(`/v1/collections/${encodeURIComponent(id)}/activate`, { method: 'POST', body: JSON.stringify(folder === undefined ? {} : { folder }) })
}

/** A set of sources and the most calls the queue makes for it. `tokens` is an estimate. */
interface AutoGrowthPart { sources: number; calls: number; tokens: number; scope: string }

/** What a new grant starts with: later sources only, also what waits in the queue, or also every source not done yet. */
export type AutoGrowthInclude = 'new' | 'waiting' | 'all'

/** What turning auto growth on would allow, and what it would send for the sources already here. */
export interface AutoGrowthPreview {
  purpose: string
  /** Null: no model can answer. */
  provider: string | null
  /** The models each step may use. '' is the plan's default model. */
  chains: { growth: string[]; refine: string[] } | null
  egress_host: string | null
  /** That host is this computer. */
  local?: boolean
  default_tokens: number
  max_ttl_hours: number
  /** Characters of source text one refine call carries. */
  window_chars: number | null
  pay_per_use?: boolean
  waiting: AutoGrowthPart
  backfill: AutoGrowthPart
}

export interface AutoGrowth {
  on: boolean
  /** Why nothing is sent now. `until`: when Sai tries again by itself. */
  problem: { reason: string; until: string | null } | null
  counts: { pending: number; done: number; skipped: number; uncertain: number; failed: number }
  grant: {
    id: string; provider: string; chains: { growth: string[]; refine: string[] }; egress_host: string; local?: boolean
    max_tokens: number; used_tokens: number; max_cost_usd: number | null; expires_at: string
  } | null
  paused?: boolean
  paused_line?: string | null
  /** Sends with an unknown outcome. `step: 'essence'` names a region and has no source. */
  uncertain?: { source_id: string; step: string; reason: string | null; region_id?: string; region_name?: string }[]
  preview: AutoGrowthPreview
}

export async function runtimeAutoGrowth(): Promise<AutoGrowth> {
  const body = await fetchJson<AutoGrowth>('/v1/library/auto-growth')
  if (!body.counts || !body.preview?.backfill || !body.preview.waiting) throw new Error('auto growth: unexpected shape')
  return body
}

/** Whether a refine, organise or essence the person starts runs under the standing grant without asking.
 * `paused`: expired, a cap reached or a provider change to confirm; Settings has the resume. */
export interface StandingState {
  on: boolean
  paused: boolean
  problem: { reason: string; until: string | null } | null
  provider: string | null
}

export async function runtimeStanding(): Promise<StandingState> {
  return fetchJson<StandingState>('/v1/library/auto-growth/state')
}

/** The consent is exactly what the preview showed; a 409 consent_mismatch means it changed since. */
export async function runtimeAutoGrowthOn(
  preview: AutoGrowthPreview, { include, ...limits }: { include: AutoGrowthInclude; max_tokens: number; max_cost_usd?: number; price_per_mtok_usd?: number },
): Promise<void> {
  const { purpose, provider, chains, egress_host, window_chars } = preview
  const { scope } = include === 'all' ? preview.backfill : preview.waiting
  await fetchJson('/v1/library/grants', {
    method: 'POST', body: JSON.stringify({ consent: { purpose, provider, chains, egress_host, window_chars, include, scope }, ...limits }),
  })
}

/** Send a source again that failed or may have been sent. */
export async function runtimeAutoGrowthRetry(sourceId: string): Promise<void> {
  await fetchJson('/v1/library/auto-growth/retry', { method: 'POST', body: JSON.stringify({ source_id: sourceId }) })
}
