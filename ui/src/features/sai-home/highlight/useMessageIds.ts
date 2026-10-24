import { useCallback, useEffect, useState } from 'react'
import { runtimeGetThread } from '../../../lib/runtimeApi'
import type { StreamMessage } from '../../home/types'
import { isServerMessageId, matchServerIds } from './anchor'

/**
 * The server id of each message, or null. A fresh turn in useConversation
 * keeps local ids (`pending-…`, `assistant-<run_id>`), and an anchor needs the
 * stored id, so once the reply has settled the thread is read once more
 * (a plain GET: no session rebuild, no scroll) and the local ids are mapped.
 * useConversation itself is not changed.
 */
export function useMessageIds(threadId: string | null, messages: StreamMessage[], reasoning: boolean) {
  const [map, setMap] = useState<Record<string, string>>({})
  const missing = !reasoning && threadId !== null && messages.some((m) => !m.pending && !isServerMessageId(m.id) && !map[m.id])

  useEffect(() => {
    if (!missing || !threadId) return
    let alive = true
    void runtimeGetThread(threadId)
      .then((detail) => {
        if (alive) setMap((prev) => ({ ...prev, ...matchServerIds(messages, detail.messages ?? []) }))
      })
      .catch(() => undefined)
    return () => {
      alive = false
    }
  }, [missing, threadId, messages])

  return useCallback((m: StreamMessage): string | null => (isServerMessageId(m.id) ? m.id : map[m.id] ?? null), [map])
}
