import { useCallback, useEffect, useState } from 'react'
import type { Components } from 'react-markdown'
import { runtimeLibraryText, type SourceText } from '../../../lib/runtimeApi'

/** `text`: undefined while it loads, null when it could not be read. */
export interface OriginalLoad { text: SourceText | null | undefined; retry: () => void }

export function useOriginalText(id: string | null, wanted: boolean): OriginalLoad {
  const [loaded, setLoaded] = useState<{ id: string; text: SourceText | null } | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!id || !wanted) return
    let live = true
    runtimeLibraryText(id).then((text) => { if (live) setLoaded({ id, text }) }, () => { if (live) setLoaded({ id, text: null }) })
    return () => { live = false }
  }, [id, wanted, attempt])
  const retry = useCallback(() => { setLoaded(null); setAttempt((n) => n + 1) }, [])
  return { text: loaded?.id === id ? loaded.text : undefined, retry }
}

/** Headings of a document inside a page, below the h3 of its section. */
export const HEADINGS_IN_SECTION: Components = { h1: 'h4', h2: 'h5', h3: 'h6', h4: 'h6', h5: 'h6' }
