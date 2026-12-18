import { useEffect, useState } from 'react'
import { runtimeFirstRun } from '../../../lib/runtimeApi'

export function useFirstRun(enabled = true): [boolean, (open: boolean) => void, boolean] {
  const [open, setOpen] = useState(false)
  const [answered, setAnswered] = useState(false)
  useEffect(() => {
    if (!enabled) return
    let alive = true
    runtimeFirstRun().then((view) => { if (alive && view.needed) setOpen(true) })
      .catch(() => {})
      .finally(() => { if (alive) setAnswered(true) })
    return () => { alive = false }
  }, [enabled])
  return [open, setOpen, answered || !enabled]
}
