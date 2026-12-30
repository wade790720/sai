import type { StandingState } from './collections'
import { fetchJson } from './http'

/** What one passage carries: checked quotes, the person's own words, Sai's words, or one of the two states that stand alone. */
export type HandbookMark = 'quotes_source' | 'quotes_person' | 'sai' | 'unchecked' | 'removed'

export type HandbookCitation =
  | { by: 'source'; source_id: string; segment_id: string; page: number | null; quote: string; context: string; lead_in: string | null }
  | { by: 'person'; question_id: string; quote: string }

export interface HandbookPassage {
  id: string
  /** Passages of one Markdown block (the items of a list, the rows of a table) share it. */
  block: number
  kind: 'heading' | 'text' | 'list' | 'table_head' | 'table' | 'quote' | 'code' | 'rule'
  text: string
  marks: HandbookMark[]
  citations: HandbookCitation[]
}

interface HandbookReason { code: string; step?: string; reason?: string; source_ids?: string[] }

interface HandbookBrief { id: string; version: number; status: 'COMPLETE' | 'PARTIAL'; at: string; reasons: HandbookReason[] }

type Shown = 'whole' | 'parts' | 'opening'

export interface HandbookDocument extends HandbookBrief {
  stale_reason: 'source_removed' | 'source_changed' | 'source_personal' | null
  provider: string | null
  /** Written on this computer. Missing in a version stored before the runtime kept it. */
  local?: boolean
  models: string[]
  passages: HandbookPassage[]
  sources: { id: string; title: string | null; chars_total: number; chars_read: number; shown: Shown; cited: number; available: boolean }[]
  not_used: { id: string; title: string | null; reason: string; detail: string | null }[]
  questions: { id: string; text: string }[]
  /** The answers this version was written with. */
  answers: { question_id: string; question: string | null; text: string }[]
  /** The answers as they stand now. */
  replies: { question_id: string; question: string | null; text: string; in_handbook: boolean }[]
  quote_check: { total: number; verbatim: number }
}

/** The run a press would start, under the standing grant when it covers the run. Sends nothing. */
export interface HandbookPreview {
  ok: boolean
  error?: string | null
  count?: number
  min?: number
  max?: number
  purpose?: string
  provider?: string | null
  model?: string | null
  /** The host the text goes to. */
  egress_host?: string | null
  /** The text stays on this computer. The runtime knows it from that host. */
  local?: boolean
  chain?: string[]
  scope?: string
  calls?: number
  sources?: { id: string; title: string; chars_total: number; chars_read: number; shown: Shown }[]
  answers?: number
}

export interface HandbookJob {
  id: string
  provider: string
  /** What the run is made from, as in the preview. */
  scope: string
  state: 'RUNNING' | 'DONE' | 'FAILED' | 'INTERRUPTED'
  step: 'write' | 'match' | 'review' | 'claims' | null
  done: number
  /** Null until the body is written. */
  total: number | null
  error: string | null
  status: 'COMPLETE' | 'PARTIAL' | null
  /** It has a step left. A press goes on with it only while the provider and the scope are those of the preview. */
  resumable: boolean
  /** A request got no answer and may have been charged; going on sends it again. */
  uncertain: boolean
  lost: { step: string; reason: string }[]
}

export interface HandbookOverview {
  preview: HandbookPreview
  /** The standing grant, null when it is off or does not cover this run: the run then asks for its own consent. */
  standing: StandingState | null
  handbook: HandbookDocument | null
  newer_partial: HandbookBrief | null
  job: HandbookJob | null
}

export async function runtimeHandbook(regionId: string, language: string): Promise<HandbookOverview> {
  const body = await fetchJson<HandbookOverview>(`/v1/library/handbook?${new URLSearchParams({ region_id: regionId, language })}`)
  if (!body.preview) throw new Error('handbook: unexpected shape')
  return body
}

/** The consent is exactly what the preview showed, and the runtime refuses a run that differs from it.
 *  `standing`: the standing grant gives the permission. */
export async function runtimeHandbookStart(regionId: string, language: string, preview: HandbookPreview, { standing, restart }: { standing: boolean; restart: boolean }): Promise<HandbookJob> {
  const { purpose, provider, egress_host, chain, scope, calls } = preview
  const body = await fetchJson<{ job: HandbookJob }>('/v1/library/handbook', {
    method: 'POST',
    body: JSON.stringify({
      region_id: regionId, language, ...(restart ? { restart: true } : {}),
      ...(standing ? { standing: true } : {}), consent: { purpose, provider, egress_host, chain, scope, calls },
    }),
  })
  return body.job
}

export async function runtimeHandbookJob(id: string): Promise<HandbookJob> {
  return (await fetchJson<{ job: HandbookJob }>(`/v1/library/handbook/jobs/${encodeURIComponent(id)}`)).job
}

/** An empty text takes an answer back. The answers count from the next run on. */
export async function runtimeHandbookAnswer(id: string, answers: { question_id: string; text: string }[]): Promise<HandbookDocument> {
  const body = await fetchJson<{ handbook: HandbookDocument }>(`/v1/library/handbook/${encodeURIComponent(id)}/answers`, {
    method: 'POST', body: JSON.stringify({ answers }),
  })
  return body.handbook
}
