import { fetchJson, getRuntimeApiBase, httpError } from './http'
import type { TopicClaim } from './claims'
import type { ContextItem } from './daily'

/** One declared Personal Context item the person typed. `bodyLimit` marks it as a limit on the body. */
export async function runtimeAddContext(category: 'PROFILE' | 'PROJECT' | 'GOAL' | 'PREFERENCE' | 'CONSTRAINT', title: string, content: string, bodyLimit?: boolean): Promise<ContextItem> {
  const data = await fetchJson<{ ok: boolean; item: ContextItem }>('/v1/context', {
    method: 'POST', body: JSON.stringify({ category, title, content, body_limit: bodyLimit }),
  })
  return data.item
}

/** The person says whether an item is a limit on the body. null takes back a yes of Sai and stores no answer of the
 *  person. The item keeps its id. */
export async function runtimeMarkBodyLimit(id: string, limit: boolean | null): Promise<ContextItem> {
  const data = await fetchJson<{ ok: boolean; item: ContextItem }>(`/v1/context/${encodeURIComponent(id)}`, {
    method: 'PATCH', body: JSON.stringify({ body_limit: limit }),
  })
  return data.item
}

/** What marking the older entries would send, and to whom. `entries` have no mark and no model was asked about them. */
export type LimitMarksPreview = {
  ok: boolean; error: 'no_model' | 'nothing_to_mark' | null; purpose: string
  provider: string | null; egress_host: string | null; local: boolean; models: string[]
  entries: number; calls: number; tokens_est: number; scope: string
}
export type LimitMarksJob = {
  id: string; state: 'running' | 'done' | 'failed' | 'cancelled'; done: number; total: number; error: string | null
  answered: number; limits: number; elapsed_s: number
}
/** `to_confirm`: the entries that only Sai calls a limit on the body. */
export type LimitMarks = { preview: LimitMarksPreview; to_confirm: { id: string; title: string; content: string }[]; job: LimitMarksJob | null }

const LIMIT_MARKS = '/v1/context/limit-marks'

/** Calls no model. */
export async function runtimeLimitMarks(): Promise<LimitMarks> {
  return fetchJson<LimitMarks>(LIMIT_MARKS)
}

/** Starts the run under the consent built from the preview the person saw. */
export async function runtimeStartLimitMarks(shown: LimitMarksPreview): Promise<LimitMarksJob> {
  const { purpose, provider, egress_host, models, scope } = shown
  return (await fetchJson<{ job: LimitMarksJob }>(LIMIT_MARKS, { method: 'POST', body: JSON.stringify({ consent: { purpose, provider, egress_host, models, scope } }) })).job
}

export async function runtimeLimitMarksJob(id: string): Promise<LimitMarksJob> {
  return (await fetchJson<{ job: LimitMarksJob }>(`${LIMIT_MARKS}/${encodeURIComponent(id)}`)).job
}

/** Stops the run. No entry is changed. */
export async function runtimeCancelLimitMarks(id: string): Promise<LimitMarksJob> {
  return (await fetchJson<{ job: LimitMarksJob }>(`${LIMIT_MARKS}/${encodeURIComponent(id)}/cancel`, { method: 'POST', body: '{}' })).job
}

/** An edit supersedes: the answer is a new item with a new id. */
export async function runtimeEditContext(id: string, content: string, title?: string): Promise<ContextItem> {
  const data = await fetchJson<{ ok: boolean; item: ContextItem }>(`/v1/context/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(title === undefined ? { content } : { title, content }),
  })
  return data.item
}

export async function runtimeDeleteContext(id: string): Promise<void> {
  await fetchJson(`/v1/context/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

/** The image stored for one imported preference. The id is the only key; a missing file rejects. */
export async function runtimeContextImage(id: string, base = getRuntimeApiBase()): Promise<Blob> {
  const res = await fetch(`${base}/v1/context/${encodeURIComponent(id)}/image`)
  if (!res.ok) throw await httpError(res)
  return res.blob()
}

export type SelfNarrative = {
  id: string
  category: string
  /** Sentences end with [ctx_…] cites of this section's items. */
  text: string
  cites: string[]
  author: 'SAI' | 'OWNER'
  lifecycle: 'CANDIDATE' | 'CONFIRMED'
  route: string
  supersedes: string | null
  created_at: string
}
export type SelfDocItem = ContextItem & {
  source: {
    provenance: string; origin: string; thread_title: string | null; run_count: number; quote: string | null
    /** PC-EVIDENCE-001: an observation written by the daily review. */
    daily_review: boolean
    /** PC-EVIDENCE-001: the person's words in the source turn. null: no turn on record; missing: the turn or its thread is gone. */
    turn: { state: 'found'; thread_id: string; message_id: string; at: string; text: string } | { state: 'missing' } | null
  }
  /** Where this item sits in the claim contract: the claim id (root of its correction chain) and the version. */
  claim: { id: string; version: number } | null
}
export type SelfDocSection = { category: string; narrative: SelfNarrative | null; confirmed: SelfDocItem[]; candidates: SelfDocItem[] }
export type SelfDocChange = {
  item_id: string; category: string; title: string; content: string
  kind: 'added' | 'corrected' | 'archived' | 'rejected'; at: string
  previous?: { title: string; content: string }
}
export type SelfDocument = {
  sections: SelfDocSection[]
  changes: SelfDocChange[]
  /** The engine 更新 would use (null: none configured). */
  route: { provider: string; model: string | null; local?: boolean; external: boolean } | null
}

export async function runtimeSelfDocument(): Promise<SelfDocument> {
  return (await fetchJson<{ ok: boolean; document: SelfDocument }>('/v1/self/document')).document
}

/** 「你認識的你」 (ADR-119): the person's own Markdown note. `note` is null before the first save. */
export type AboutYouNote = { version_id: string; markdown: string; updated_at: string }
/** `portrait_enabled` (ADR-120): Sai writes 「Sai 認識的你」 and every chat carries its digest. */
export type AboutYou = { tenant_id: string; note: AboutYouNote | null; reading_enabled: boolean; portrait_enabled: boolean; max_chars: number }

export async function runtimeAboutYou(): Promise<AboutYou> {
  const { tenant_id, note, reading_enabled, portrait_enabled, max_chars } = await fetchJson<{ ok: boolean } & AboutYou>('/v1/about-you')
  return { tenant_id, note, reading_enabled, portrait_enabled, max_chars }
}

/** 409 version_conflict when another window saved first; 413 too_long over max_chars. `written` is false for unchanged text. */
export async function runtimeSaveAboutYou(markdown: string, baseVersionId: string | null, keepalive = false): Promise<{ written: boolean; note: AboutYouNote | null }> {
  const body = JSON.stringify({ markdown, base_version_id: baseVersionId })
  // Browsers refuse a keepalive body over 64 KiB.
  return fetchJson('/v1/about-you/note', { method: 'PUT', body, keepalive: keepalive && new TextEncoder().encode(body).length < 60_000 })
}

async function putAboutYouSettings(body: Partial<Pick<AboutYou, 'reading_enabled' | 'portrait_enabled'>>): Promise<AboutYou> {
  const { tenant_id, note, reading_enabled, portrait_enabled, max_chars } = await fetchJson<{ ok: boolean } & AboutYou>('/v1/about-you/settings', { method: 'PUT', body: JSON.stringify(body) })
  return { tenant_id, note, reading_enabled, portrait_enabled, max_chars }
}

/** Off: Sai does not read the note at all. */
export function runtimeSetAboutYouReading(on: boolean): Promise<AboutYou> {
  return putAboutYouSettings({ reading_enabled: on })
}

/** Off: Sai stops writing 「Sai 認識的你」 and no chat carries it. */
export function runtimeSetPortraitEnabled(on: boolean): Promise<AboutYou> {
  return putAboutYouSettings({ portrait_enabled: on })
}

export type PortraitCite =
  | { kind: 'pc'; id: string; title: string; content: string; category: string; settled: boolean; claim_id: string | null }
  | { kind: 'msg'; id: string; thread_id: string; thread_title: string; at: string; text: string }
  | { kind: 'page'; version_id: string; quote: string }
/** Worked out at each read: the person's page, a guess, a chat message, or confirmed items only. */
export type PortraitBasis = 'SELF_PAGE' | 'GUESS' | 'CONVERSATION' | 'CONFIRMED'
export type PortraitSentence = { id: string; text: string; basis: PortraitBasis; cites: PortraitCite[] }
export type PortraitSection = {
  id: string; heading: string; author: 'SAI' | 'USER'; rev: number
  /** The person's text, for a section they wrote. */
  text: string
  sentences: PortraitSentence[]
  /** Sai's new text for a section the person wrote. */
  proposal: { heading: string; text: string } | null
  /** Personal Context item ids this section cites: its 依據. */
  items: string[]
}
export type Portrait = { version_id: string; version: number; title: string; locale: string; updated_at: string; sections: PortraitSection[] }
export type PortraitRun = { at: string; trigger: string; outcome: string; tokens_in: number; tokens_out: number; dropped_sentences: number; route: string; error: string | null }
export type PortraitState = {
  portrait: Portrait | null
  running: boolean
  enabled: boolean
  route: SelfDocument['route']
  /** Every host a write may send to. A press sends them back, and the runtime refuses it when they changed. */
  egress_hosts: string[]
  reading_page: boolean
  has_material: boolean
  last_run: PortraitRun | null
  last_outcome: { outcome: string; at: string; trigger: string } | null
}

export async function runtimePortrait(): Promise<PortraitState> {
  const { ok: _ok, ...state } = await fetchJson<{ ok: boolean } & PortraitState>('/v1/self/portrait')
  return state
}

/** 'open': the tab opened with no article; 'button': 立即更新. started: Sai is writing (202); otherwise `reason` says why not. */
export async function runtimeRefreshPortrait(trigger: 'open' | 'button', locale: string, egress_hosts?: string[]): Promise<{ started: boolean; reason?: string }> {
  return fetchJson('/v1/self/portrait/refresh', { method: 'POST', body: JSON.stringify({ trigger, locale, egress_hosts }) })
}

/** The person rewrites one section; 409 section_conflict when it changed since `baseRev`. */
export async function runtimeEditPortraitSection(id: string, heading: string, text: string, baseRev: number): Promise<Portrait> {
  return (await fetchJson<{ ok: boolean; portrait: Portrait }>(`/v1/self/portrait/sections/${encodeURIComponent(id)}`, {
    method: 'POST', body: JSON.stringify({ heading, text, base_rev: baseRev }),
  })).portrait
}

export async function runtimeAnswerPortraitProposal(id: string, action: 'accept' | 'dismiss', baseRev: number): Promise<Portrait> {
  return (await fetchJson<{ ok: boolean; portrait: Portrait }>(`/v1/self/portrait/sections/${encodeURIComponent(id)}/proposal`, {
    method: 'POST', body: JSON.stringify({ action, base_rev: baseRev }),
  })).portrait
}

export type PersonalContextClaim = Pick<TopicClaim, 'id' | 'version' | 'text' | 'status' | 'at'>

/** One category's claims; `status` is a comma list (default candidate,confirmed). */
export async function runtimePersonalContextClaims(category: string, status?: string): Promise<PersonalContextClaim[]> {
  const q = new URLSearchParams({ scope: `personal_context:${category}`, ...(status ? { status } : {}) })
  return (await fetchJson<{ ok: boolean; claims: PersonalContextClaim[] }>(`/v1/claims?${q}`)).claims
}
