import { useCallback, useEffect, useRef, useState } from 'react'
import {
  runtimeEssenceSaved, runtimeLibrary, runtimeLibraryProposals, runtimeLibrarySources, type EssenceResult,
} from '../../../lib/runtimeApi'
import type { LibraryPage, LibraryProposal, LibrarySource, LibraryTree } from '../../sai-home/knowledge/library/model'

export interface LibraryData {
  tree: LibraryTree | null
  /** Every source on every shelf, activated or not. */
  sources: LibrarySource[] | null
  proposals: LibraryProposal[]
  /** Saved essence by topic name; null = none saved. Missing = not read yet. */
  essences: Map<string, EssenceResult | null>
  failed: boolean
}

export interface LibraryStore extends LibraryData {
  refresh(): void
  setProposals(rows: LibraryProposal[]): void
  setEssence(topic: string, essence: EssenceResult | null): void
  /** A source page that was opened: its title and shelf, for the breadcrumb. */
  notePage(page: Pick<LibraryPage, 'id' | 'title' | 'domain' | 'topic'>): void
  source(id: string): { title: string; domain: string | null; topic: string | null } | undefined
}

/** The library as the workspace shows it. Reads only: nothing here calls a model. */
export function useLibraryData(language: string): LibraryStore {
  const [revision, setRevision] = useState(0)
  const [data, setData] = useState<LibraryData>({ tree: null, sources: null, proposals: [], essences: new Map(), failed: false })
  const pages = useRef(new Map<string, { title: string; domain: string | null; topic: string | null }>())

  useEffect(() => {
    let alive = true
    void Promise.allSettled([runtimeLibrary(), runtimeLibrarySources(), runtimeLibraryProposals()]).then(([tree, list, props]) => {
      if (!alive) return
      setData((prev) => ({
        ...prev,
        tree: tree.status === 'fulfilled' ? tree.value : null,
        sources: list.status === 'fulfilled' ? list.value.sources : null,
        proposals: props.status === 'fulfilled' ? props.value : [],
        failed: tree.status === 'rejected' || list.status === 'rejected',
      }))
    })
    return () => { alive = false }
  }, [revision])

  const tree = data.tree
  useEffect(() => {
    if (!tree) return
    let alive = true
    // The saved essence of each topic, for its tag on the shelf row and for 「需要你」. Never a model call.
    const topics = [...new Set(tree.domains.flatMap((d) => d.topics.map((t) => t.topic)).filter(Boolean))]
    void Promise.allSettled(topics.map((topic) => runtimeEssenceSaved({ topic, language }))).then((rows) => {
      if (!alive) return
      const essences = new Map<string, EssenceResult | null>()
      rows.forEach((row, i) => { if (row.status === 'fulfilled') essences.set(topics[i], row.value) })
      setData((prev) => ({ ...prev, essences }))
    })
    return () => { alive = false }
  }, [tree, language])

  const refresh = useCallback(() => setRevision((n) => n + 1), [])
  useEffect(() => {
    window.addEventListener('sai:library', refresh)
    return () => window.removeEventListener('sai:library', refresh)
  }, [refresh])
  const setProposals = useCallback((rows: LibraryProposal[]) => setData((prev) => ({ ...prev, proposals: rows })), [])
  const setEssence = useCallback((topic: string, essence: EssenceResult | null) => setData((prev) => {
    const essences = new Map(prev.essences)
    essences.set(topic, essence)
    return { ...prev, essences }
  }), [])
  const notePage = useCallback((page: Pick<LibraryPage, 'id' | 'title' | 'domain' | 'topic'>) => {
    pages.current.set(page.id, { title: page.title, domain: page.domain, topic: page.topic })
  }, [])
  const sources = data.sources
  const source = useCallback((id: string) => {
    const row = sources?.find((s) => s.id === id)
    return row ? { title: row.title, domain: row.domain, topic: row.topic } : pages.current.get(id)
  }, [sources])

  return { ...data, refresh, setProposals, setEssence, notePage, source }
}
