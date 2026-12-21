import type { ConversationMessage } from '../../../lib/runtimeApi'

// Local rows (`pending-…`, `assistant-<run_id>`) have no server id until the thread is re-read.
export const isServerMessageId = (id: string) => !id.startsWith('pending-') && !id.startsWith('assistant-')

/**
 * Server ids for local rows, aligned from the newest message back (the thread
 * detail may hold only the tail). A pair counts only when the role matches and
 * the run id (Sai) or the text (the person) is the same.
 */
export function matchServerIds(local: ConversationMessage[], server: ConversationMessage[]): Record<string, string> {
  const out: Record<string, string> = {}
  for (let k = 1; k <= Math.min(local.length, server.length); k++) {
    const l = local[local.length - k], s = server[server.length - k]
    if (l.role !== s.role) break
    const same = l.run_id ? l.run_id === s.run_id : l.content.trim() === s.content.trim()
    if (!same) break
    if (!isServerMessageId(l.id)) out[l.id] = s.id
  }
  return out
}
