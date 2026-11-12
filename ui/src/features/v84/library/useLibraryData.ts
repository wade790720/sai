import { useCallback, useEffect, useRef, useState } from 'react'
import {
  runtimeEssenceSaved, runtimeLibrary, runtimeLibraryProposals, runtimeLibrarySources, type EssenceResult,
} from '../../../lib/runtimeApi'
import type { LibraryPage, LibraryProposal, LibrarySource, LibraryTree, SourcePlace } from '../../sai-home/knowledge/library/model'

type Known = { title: string } & Pick<SourcePlace, 'primary_region'>

export interface LibraryData {
  tree: LibraryTree | null
  /** Every source in the Library, activated or not. */
  sources: LibrarySource[] | null
  proposals: LibraryProposal[]
  /** Saved essence by region name; null = none saved. Missing = not read yet. */
  essences: Map<string, EssenceResult | null>
  failed: boolean
}

export interface LibraryStore extends LibraryData {
  refresh(): void
  setProposals(rows: LibraryProposal[]): void
  setEssence(name: string, essence: EssenceResult | null): void
  /** A source page that was opened: its title and region, for the breadcrumb. */
  notePage(page: Pick<LibraryPage, 'id' | 'title' | 'primary_region'>): void
  source(id: string): Known | undefined
}

/** The Library as the workspace shows it. Reads only: nothing here calls a model. */
export function useLibraryData(language: string): LibraryStore {
  const [revision, setRevision] = useState(0)
  const [data, setData] = useState<LibraryData>({ tree: null, sources: null, proposals: [], essences: new Map(), failed: false })
  const pages = useRef(new Map<string, Known>())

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
    // The saved essence of each region, for its tag and for 「需要你」. Never a model call.
    // shortcut: the essence key is still the region name (the old topic key); SAI-383 switches it to the region id.
    const names = [...new Set(tree.regions.map((g) => g.region.name))]
    void Promise.allSettled(names.map((topic) => runtimeEssenceSaved({ topic, language }))).then((rows) => {
      if (!alive) return
      const essences = new Map<string, EssenceResult | null>()
      rows.forEach((row, i) => { if (row.status === 'fulfilled') essences.set(names[i], row.value) })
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
  const setEssence = useCallback((name: string, essence: EssenceResult | null) => setData((prev) => {
    const essences = new Map(prev.essences)
    essences.set(name, essence)
    return { ...prev, essences }
  }), [])
  const notePage = useCallback((page: Pick<LibraryPage, 'id' | 'title' | 'primary_region'>) => {
    pages.current.set(page.id, { title: page.title, primary_region: page.primary_region })
  }, [])
  const sources = data.sources
  const source = useCallback((id: string) => {
    const row = sources?.find((s) => s.id === id)
    return row ? { title: row.title, primary_region: row.primary_region } : pages.current.get(id)
  }, [sources])

  return { ...data, refresh, setProposals, setEssence, notePage, source }
}
