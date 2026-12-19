import { useEffect, useState } from 'react'
import { runtimeStanding, type StandingState } from '../../../lib/runtimeApi'

/** The standing grant as a person's run sees it. Null while it loads or when it cannot be read: the run then asks for
 * its own consent, as with the switch off. */
export function useStanding(): StandingState | null {
  const [state, setState] = useState<StandingState | null>(null)
  useEffect(() => {
    let live = true
    const read = () => { runtimeStanding().then((next) => { if (live) setState(next) }, () => { if (live) setState(null) }) }
    read()
    window.addEventListener('sai:library', read)
    return () => { live = false; window.removeEventListener('sai:library', read) }
  }, [])
  return state
}
