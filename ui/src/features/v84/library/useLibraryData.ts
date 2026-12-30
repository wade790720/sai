import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  runtimeEssenceSaved, runtimeLibrary, runtimeLibraryProposals, runtimeLibrarySources, type EssenceResult,
} from '../../../lib/runtimeApi'
import { useCollectionImport, type CollectionImport } from '../../sai-home/collection/useCollectionImport'
import type { LibraryPage, LibraryProposal, LibrarySource, LibraryTree, SourcePlace } from '../../sai-home/knowledge/library/model'

type Known = Pick<LibrarySource, 'title' | 'original_title'> & Pick<SourcePlace, 'primary_region'>

export interface LibraryData {
  tree: LibraryTree | null
  /** Every source in the Library, activated or not. */
  sources: LibrarySource[] | null
  proposals: LibraryProposal[]
  /** Saved essence by region id; null = none saved. Missing = not read yet. */
  essences: Map<string, EssenceResult | null>
  /** The last read of the tree or the sources failed. What an earlier read brought stays. */
  failed: boolean
}

export interface LibraryStore extends LibraryData {
  refresh(): void
  setProposals(rows: LibraryProposal[] | ((prev: LibraryProposal[]) => LibraryProposal[])): void
  setEssence(regionId: string, essence: EssenceResult | null): void
  /** A source page that was opened: its names and region, for the breadcrumb and for the citations of old answers. */
  notePage(page: Pick<LibraryPage, 'id' | 'title' | 'original_title' | 'primary_region'>): void
  source(id: string): Known | undefined
  imports: CollectionImport
}

/** 「匯入檔案」: two different files that share a name are two originals. */
export const LIBRARY_IMPORT = { looseIsNew: true } as const

const UNREAD_RETRY_MS = 15_000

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
        tree: tree.status === 'fulfilled' ? tree.value : prev.tree,
        sources: list.status === 'fulfilled' ? list.value.sources : prev.sources,
        proposals: props.status === 'fulfilled' ? props.value : prev.proposals,
        failed: tree.status === 'rejected' || list.status === 'rejected',
      }))
    })
    return () => { alive = false }
  }, [revision])

  const tree = data.tree
  const essenceLanguage = useRef(language)
  useEffect(() => {
    if (!tree) return
    let alive = true
    const ids = tree.regions.map((g) => g.region.id)
    void Promise.allSettled(ids.map((id) => runtimeEssenceSaved({ region_id: id, language }))).then((rows) => {
      if (!alive) return
      const sameLanguage = essenceLanguage.current === language
      essenceLanguage.current = language
      setData((prev) => {
        const essences = new Map<string, EssenceResult | null>()
        rows.forEach((row, i) => {
          const essence = row.status === 'fulfilled' ? row.value : sameLanguage ? prev.essences.get(ids[i]) : undefined
          if (essence !== undefined) essences.set(ids[i], essence)
        })
        return { ...prev, essences }
      })
    })
    return () => { alive = false }
  }, [tree, language])

  const refresh = useCallback(() => setRevision((n) => n + 1), [])
  useEffect(() => {
    window.addEventListener('sai:library', refresh)
    return () => window.removeEventListener('sai:library', refresh)
  }, [refresh])
  const unread = !!tree?.unreadFiles
  useEffect(() => {
    if (!unread) return
    const id = window.setInterval(refresh, UNREAD_RETRY_MS)
    return () => window.clearInterval(id)
  }, [unread, refresh])
  const setProposals = useCallback((rows: LibraryProposal[] | ((prev: LibraryProposal[]) => LibraryProposal[])) =>
    setData((prev) => ({ ...prev, proposals: typeof rows === 'function' ? rows(prev.proposals) : rows })), [])
  const setEssence = useCallback((regionId: string, essence: EssenceResult | null) => setData((prev) => {
    const essences = new Map(prev.essences)
    essences.set(regionId, essence)
    return { ...prev, essences }
  }), [])
  const notePage = useCallback((page: Pick<LibraryPage, 'id' | 'title' | 'original_title' | 'primary_region'>) => {
    pages.current.set(page.id, { title: page.title, original_title: page.original_title, primary_region: page.primary_region })
  }, [])
  const sources = data.sources
  const byId = useMemo(() => new Map((sources ?? []).map((s) => [s.id, s])), [sources])
  const source = useCallback((id: string) => {
    const row = byId.get(id)
    return row ? { title: row.title, original_title: row.original_title, primary_region: row.primary_region } : pages.current.get(id)
  }, [byId])

  const imports = useCollectionImport(LIBRARY_IMPORT)
  const imported = imports.phase === 'ready' || imports.phase === 'failed'
  useEffect(() => { if (imported) window.dispatchEvent(new Event('sai:library')) }, [imported])

  return useMemo(() => ({ ...data, refresh, setProposals, setEssence, notePage, source, imports }),
    [data, refresh, setProposals, setEssence, notePage, source, imports])
}
