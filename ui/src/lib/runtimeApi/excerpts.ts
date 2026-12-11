import { fetchJson } from './http'

export type ExcerptIntent = 'INSIGHT' | 'DISAGREE' | 'QUESTION' | 'APPLY'
export type ExcerptQuoteOrigin = 'USER_TEXT' | 'SAI_REPLY' | 'TRANSCRIPT' | 'WEB_PAGE'

/** start/end are offsets in the rendered message text; the server recomputes quote_hash. */
export type ChatAnchor = { kind: 'chat'; thread_id: string; message_id: string; start: number; end: number; quote_hash: string }
/** M5 (SPEC capture_surface.excerpt_anchors): seconds into a YouTube video; source_ref is `youtube:<video_id>`. */
export type VideoAnchor = { kind: 'video'; source_ref: string; t_start: number; t_end?: number | null; quote_hash: string }
/** M5: a quote on a web page (TextQuoteSelector). The url has no fragment. */
export type WebAnchor = { kind: 'web'; url: string; exact: string; prefix?: string; suffix?: string; title?: string; quote_hash: string }
export type ExcerptAnchor = ChatAnchor | VideoAnchor | WebAnchor

export type Excerpt = {
  id: string
  quote: string
  note: string
  intent: ExcerptIntent
  anchor: ExcerptAnchor
  quote_origin: ExcerptQuoteOrigin
  source_state: 'AVAILABLE' | 'SOURCE_DELETED'
  filing: { concept_ref: string | null; label?: string | null; status: string | null; origin: string | null }
  /** Sai's links to earlier highlights: CANDIDATE until the person removes one (REJECTED). */
  links: { excerpt_id: string; status: string; quote?: string }[]
  created_at: string
  updated_at: string
  revision: number
  status: string
}

/** Web anchors come only from the browser extension (POST /v1/capture/highlight), never from this page. */
export type HighlightDraft = { quote: string; note: string; intent: ExcerptIntent; anchor: ChatAnchor | VideoAnchor }

export type HighlightSuggestion = {
  filing: { concept_ref: string; label: string } | null
  links: { excerpt_id: string; quote: string; note?: string; created_at?: string }[]
}

export async function runtimeHighlights(q: { thread_id?: string; concept_ref?: string; limit?: number } = {}): Promise<Excerpt[]> {
  const params = new URLSearchParams()
  if (q.thread_id) params.set('thread_id', q.thread_id)
  if (q.concept_ref) params.set('concept_ref', q.concept_ref)
  if (q.limit) params.set('limit', String(q.limit))
  const data = await fetchJson<{ ok: boolean; count: number; items: Excerpt[] }>(`/v1/highlights?${params}`)
  return data.items || []
}

/** Writes nothing: a filing suggestion and earlier highlights that share words with the draft. */
export async function runtimeSuggestHighlight(draft: HighlightDraft): Promise<HighlightSuggestion> {
  const data = await fetchJson<{ ok: boolean } & HighlightSuggestion>('/v1/highlights/suggest', {
    method: 'POST',
    body: JSON.stringify(draft),
  })
  return { filing: data.filing ?? null, links: data.links || [] }
}

export async function runtimeCreateHighlight(
  draft: HighlightDraft & { filing_ref: string | null; filing_origin: 'USER' | 'SAI_ACCEPTED'; link_ids: string[] },
): Promise<Excerpt> {
  const data = await fetchJson<{ ok: boolean; excerpt: Excerpt }>('/v1/highlights', { method: 'POST', body: JSON.stringify(draft) })
  return data.excerpt
}

/** A stale `expected_revision` answers 409 (RuntimeHttpError code 'revision_conflict'). `filing_ref: null` unfiles. */
export async function runtimeUpdateHighlight(
  id: string,
  patch: { expected_revision: number; note?: string; intent?: ExcerptIntent; filing_ref?: string | null; remove_link?: string },
): Promise<Excerpt> {
  const data = await fetchJson<{ ok: boolean; excerpt: Excerpt }>(`/v1/highlights/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
  return data.excerpt
}

export async function runtimeDeleteHighlight(id: string, expectedRevision: number): Promise<void> {
  await fetchJson(`/v1/highlights/${encodeURIComponent(id)}?expected_revision=${expectedRevision}`, { method: 'DELETE' })
}
