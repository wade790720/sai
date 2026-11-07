import { useEffect, useState } from 'react'
import { runtimeFirstRun } from '../../../lib/runtimeApi'

/** The first-run flow opens by itself only for an empty Workspace that never finished it; `open` also serves 設定's replay. */
export function useFirstRun(enabled = true): [boolean, (open: boolean) => void] {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (!enabled) return
    let alive = true
    runtimeFirstRun().then((view) => { if (alive && view.needed) setOpen(true) }).catch(() => { /* no runtime yet: nothing to ask */ })
    return () => { alive = false }
  }, [enabled])
  return [open, setOpen]
}
