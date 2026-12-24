import { useState } from 'react'
import { runtimeLibraryKeepAsIs, runtimeLibraryRefinedDelete } from '../../../lib/runtimeApi'
import type { LibrarySource } from '../../sai-home/knowledge/library/model'

/** 只留原文 on one source, or its undo when the as-is draft is current. */
export function useKeepAsIs(sourceId: string, refined: LibrarySource['refined'], onDone?: () => void) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const valid = !!refined && !refined.stale
  const run = async () => {
    setBusy(true); setFailed(false)
    try {
      if (valid) await runtimeLibraryRefinedDelete(refined.id)
      else {
        const got = await runtimeLibraryKeepAsIs([sourceId])
        if (!got.sources[sourceId]?.ok) throw new Error(got.sources[sourceId]?.error ?? 'failed')
      }
      window.dispatchEvent(new Event('sai:library'))
      onDone?.()
    } catch { setFailed(true) } finally { setBusy(false) }
  }
  return {
    shown: !(valid && !refined.as_is), valid, busy, run,
    label: valid ? 'library.src.undoKeepAsIs' : 'library.src.keepAsIs',
    error: failed ? (valid ? 'library.src.removeRefinedFailed' : 'library.src.keepAsIsFailed') : null,
  }
}
