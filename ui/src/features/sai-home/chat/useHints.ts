import { useEffect, useState } from 'react'
import { runtimeRateHint, runtimeRunHints, type Hint } from '../../../lib/runtimeApi'

/** A choice under one answer hides or shows the same passage under the others. */
const RATED = 'sai:hint-rated'

/** SAI-701. The hints of one answer. They arrive after it; without any, or when they cannot be read, nothing shows. */
export function useHints(runId: string | null | undefined): [Hint[], (id: string, useful: boolean) => Promise<void>] {
  const [hints, setHints] = useState<Hint[]>([])
  useEffect(() => {
    if (!runId) return
    let alive = true
    const load = () => runtimeRunHints(runId).then((found) => { if (alive) setHints(found) }, () => undefined)
    void load()
    window.addEventListener(RATED, load)
    return () => { alive = false; window.removeEventListener(RATED, load) }
  }, [runId])
  const rate = async (id: string, useful: boolean) => {
    await runtimeRateHint(id, useful)
    setHints((all) => all.map((h) => (h.id === id ? { ...h, useful } : h)))
    window.dispatchEvent(new Event(RATED))
  }
  return [hints, rate]
}
