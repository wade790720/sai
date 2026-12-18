import { useCallback, useEffect, useState } from 'react'
import { runtimeProviders, type ControlCenter } from '../../lib/runtimeApi'

const POLL_MS = 2000
const POLL_LIMIT_MS = 5 * 60 * 1000

export function useLoginPoll(inProgress: boolean, onView: (view: ControlCenter) => void) {
  const [expired, setExpired] = useState(false)
  const waiting = inProgress && !expired
  useEffect(() => {
    if (!waiting) return
    const stopAt = Date.now() + POLL_LIMIT_MS
    const timer = window.setInterval(async () => {
      const last = Date.now() > stopAt
      if (last) window.clearInterval(timer)
      try {
        onView(await runtimeProviders())
      } catch {
      } finally {
        if (last) setExpired(true)
      }
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [waiting, onView])
  const restart = useCallback(() => setExpired(false), [])
  return { waiting, restart }
}
