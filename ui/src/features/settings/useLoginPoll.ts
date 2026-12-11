import { useCallback, useEffect, useState } from 'react'
import { runtimeProviders, type ControlCenter } from '../../lib/runtimeApi'

const POLL_MS = 2000
const POLL_LIMIT_MS = 5 * 60 * 1000

/**
 * While the CLI sign-in runs, reread the provider view. After five minutes read once more and stop
 * waiting: the runtime still reports the `codex login` process as running, so `waiting` turns false
 * and the caller offers sign-in again. Call `restart` when the person starts a new sign-in.
 */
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
        // The next tick tries again; the 5 minute limit ends the loop.
      } finally {
        if (last) setExpired(true)
      }
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [waiting, onView])
  const restart = useCallback(() => setExpired(false), [])
  return { waiting, restart }
}
