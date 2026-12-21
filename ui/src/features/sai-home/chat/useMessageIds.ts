import { useCallback, useEffect, useState } from 'react'
import { runtimeGetThread } from '../../../lib/runtimeApi'
import type { StreamMessage } from '../../home/types'
import { isServerMessageId, matchServerIds } from './messageIds'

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
