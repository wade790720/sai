import { useEffect } from 'react'
import { runtimeProviders, type ControlCenter } from '../../lib/runtimeApi'

const POLL_MS = 2000
const POLL_LIMIT_MS = 5 * 60 * 1000

/** While the CLI sign-in runs, reread the provider view until it ends or five minutes pass. */
export function useLoginPoll(waiting: boolean, onView: (view: ControlCenter) => void) {
  useEffect(() => {
    if (!waiting) return
    const stopAt = Date.now() + POLL_LIMIT_MS
    const timer = window.setInterval(async () => {
      if (Date.now() > stopAt) {
        window.clearInterval(timer)
        return
      }
      try {
        onView(await runtimeProviders())
      } catch {
        // The next tick tries again; the 5 minute limit ends the loop.
      }
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [waiting, onView])
}
