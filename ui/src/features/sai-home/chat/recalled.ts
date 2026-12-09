import type { Citation } from '../../../lib/runtimeApi'
import type { StreamMessage } from '../../home/types'

type Recalled = { excerpt_id: string; thread_id?: string | null; message_id?: string | null; snippet?: string | null }

/** SPEC excerpt.recall: every highlight recall put into the prompt counts,
 *  whether or not the model cited it; excerpt citations fill in the quote. */
export function highlightsFor(message: { metadata?: StreamMessage['metadata'] }): Recalled[] {
  const citations = Array.isArray(message.metadata?.citations) ? message.metadata.citations : []
  return recalledHighlights(message.metadata?.excerpts_used, citations)
}

function recalledHighlights(used: unknown, citations: readonly Citation[]): Recalled[] {
  const seen = new Set<string>()
  const rows: Recalled[] = []
  const add = (r: Recalled) => {
    if (!r.excerpt_id || seen.has(r.excerpt_id)) return
    seen.add(r.excerpt_id)
    rows.push(r)
  }
  if (Array.isArray(used)) for (const u of used as Recalled[]) add({ ...u, snippet: citations.find((c) => c.excerpt_id === u.excerpt_id)?.snippet })
  for (const c of citations) if (c.excerpt && c.excerpt_id) add({ excerpt_id: c.excerpt_id, thread_id: c.thread_id, message_id: c.message_id, snippet: c.snippet || c.title })
  return rows
}
