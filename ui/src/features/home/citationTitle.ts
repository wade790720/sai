import { createContext, use } from 'react'
import type { Citation } from '../../lib/runtimeApi'

/** The Library's source by id. The title is the one the person sees there. */
export const LibrarySourceContext = createContext<(id: string) => { title: string } | undefined>(() => undefined)

/** A Library passage carries its section heading as title, so the document title goes first. */
export function useCitationTitle(): (c: Citation) => string {
  const source = use(LibrarySourceContext)
  return (c) => {
    const doc = c.source_type === 'SOURCE' && c.source_id ? source(c.source_id)?.title : undefined
    return doc && doc !== c.title ? [doc, c.title].filter(Boolean).join(' › ') : c.title
  }
}
