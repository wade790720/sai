import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  runtimeEssenceSaved, runtimeLibrary, runtimeLibraryProposals, runtimeLibrarySources, type EssenceResult,
} from '../../../lib/runtimeApi'
import { useCollectionImport, type CollectionImport } from '../../sai-home/collection/useCollectionImport'
import type { LibraryPage, LibraryProposal, LibrarySource, LibraryTree, SourcePlace } from '../../sai-home/knowledge/library/model'

type Known = { title: string } & Pick<SourcePlace, 'primary_region'>

export interface LibraryData {
  tree: LibraryTree | null
  /** Every source in the Library, activated or not. */
  sources: LibrarySource[] | null
  proposals: LibraryProposal[]
  /** Saved essence by region id; null = none saved. Missing = not read yet. */
  essences: Map<string, EssenceResult | null>
  failed: boolean
}

export interface LibraryStore extends LibraryData {
  refresh(): void
  setProposals(rows: LibraryProposal[] | ((prev: LibraryProposal[]) => LibraryProposal[])): void
  setEssence(regionId: string, essence: EssenceResult | null): void
  /** A source page that was opened: its title and region, for the breadcrumb. */
  notePage(page: Pick<LibraryPage, 'id' | 'title' | 'primary_region'>): void
  source(id: string): Known | undefined
  /** 「匯入檔案」 on the Library home. Kept here because the engine redraws (and remounts) the home screen. */
  imports: CollectionImport
}

/** 「匯入檔案」: two different files that share a name are two originals. */
export const LIBRARY_IMPORT = { looseIsNew: true } as const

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
    const ids = tree.regions.map((g) => g.region.id)
    void Promise.allSettled(ids.map((id) => runtimeEssenceSaved({ region_id: id, language }))).then((rows) => {
      if (!alive) return
      const essences = new Map<string, EssenceResult | null>()
      rows.forEach((row, i) => { if (row.status === 'fulfilled') essences.set(ids[i], row.value) })
      setData((prev) => ({ ...prev, essences }))
    })
    return () => { alive = false }
  }, [tree, language])

  const refresh = useCallback(() => setRevision((n) => n + 1), [])
  useEffect(() => {
    window.addEventListener('sai:library', refresh)
    return () => window.removeEventListener('sai:library', refresh)
  }, [refresh])
  const setProposals = useCallback((rows: LibraryProposal[] | ((prev: LibraryProposal[]) => LibraryProposal[])) =>
    setData((prev) => ({ ...prev, proposals: typeof rows === 'function' ? rows(prev.proposals) : rows })), [])
  const setEssence = useCallback((regionId: string, essence: EssenceResult | null) => setData((prev) => {
    const essences = new Map(prev.essences)
    essences.set(regionId, essence)
    return { ...prev, essences }
  }), [])
  const notePage = useCallback((page: Pick<LibraryPage, 'id' | 'title' | 'primary_region'>) => {
    pages.current.set(page.id, { title: page.title, primary_region: page.primary_region })
  }, [])
  const sources = data.sources
  const byId = useMemo(() => new Map((sources ?? []).map((s) => [s.id, s])), [sources])
  const source = useCallback((id: string) => {
    const row = byId.get(id)
    return row ? { title: row.title, primary_region: row.primary_region } : pages.current.get(id)
  }, [byId])

  // useCollectionImport returns a new object each render; pin it to its fields so the store below stays stable.
  const { phase, done, total, failedUploads, activateFailures, collection, growthSkipped, error, start, confirm, activate, close } = useCollectionImport(LIBRARY_IMPORT)
  const imports = useMemo<CollectionImport>(
    () => ({ phase, done, total, failedUploads, activateFailures, collection, growthSkipped, error, start, confirm, activate, close }),
    [phase, done, total, failedUploads, activateFailures, collection, growthSkipped, error, start, confirm, activate, close])
  const imported = imports.phase === 'ready' || imports.phase === 'failed'
  useEffect(() => { if (imported) window.dispatchEvent(new Event('sai:library')) }, [imported])

  return useMemo(() => ({ ...data, refresh, setProposals, setEssence, notePage, source, imports }),
    [data, refresh, setProposals, setEssence, notePage, source, imports])
}
