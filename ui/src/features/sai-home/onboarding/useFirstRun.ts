import { useEffect, useState } from 'react'
import { runtimeFirstRun } from '../../../lib/runtimeApi'

/** The first-run flow opens by itself only for an empty Workspace that never finished it; `open` also serves 設定's replay.
 *  `checked` turns true once the runtime has answered (or when nothing is asked), so other offers can wait for it. */
export function useFirstRun(enabled = true): [boolean, (open: boolean) => void, boolean] {
  const [open, setOpen] = useState(false)
  const [answered, setAnswered] = useState(false)
  useEffect(() => {
    if (!enabled) return
    let alive = true
    runtimeFirstRun().then((view) => { if (alive && view.needed) setOpen(true) })
      .catch(() => { /* no runtime yet: nothing to ask */ })
      .finally(() => { if (alive) setAnswered(true) })
    return () => { alive = false }
  }, [enabled])
  return [open, setOpen, answered || !enabled]
}
