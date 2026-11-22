import { useEffect } from 'react'
import { createPortal } from 'react-dom'
import type { LibraryRoute } from './model'
import type { LibraryStore } from './useLibraryData'
import { HomeScreen } from './HomeScreen'
import { IntakeScreen } from './IntakeScreen'
import { RefinedScreen } from './RefinedScreen'
import { RegionScreen } from './RegionScreen'
import { ReorgScreen } from './ReorgScreen'
import { SourceScreen } from './SourceScreen'
import './library.css'

type Ask = (source: { id: string; title: string; summary: string }) => void

export interface LibraryContext {
  lib: LibraryStore
  /** Region ids drawn on the star map, so a region page can open the same region there. */
  atlas: ReadonlySet<string>
  onAsk: Ask
  /** Opens the thread and brings this answer into view. */
  onOpenAnswer: (threadId: string, messageId: string) => void
}

/** The library screen for one route, drawn into the element the engine gave. */
export function LibraryHost({ host, route, ctx, onDrawn }: { host: HTMLElement; route: LibraryRoute; ctx: LibraryContext; onDrawn: () => void }) {
  useEffect(() => {
    let frame = requestAnimationFrame(onDrawn)
    const watch = new MutationObserver(() => { cancelAnimationFrame(frame); frame = requestAnimationFrame(onDrawn) })
    watch.observe(host, { childList: true, subtree: true })
    return () => { watch.disconnect(); cancelAnimationFrame(frame) }
  }, [host, onDrawn])
  const screen = route.view === 'shelf' ? <RegionScreen key={route.shelf ?? ''} placeKey={route.shelf} ctx={ctx} />
    : route.view === 'src' ? <SourceScreen key={route.source ?? ''} sourceKey={route.source} ctx={ctx} />
    : route.view === 'refined' ? <RefinedScreen key={route.refined ?? ''} refinedId={route.refined ?? null} />
    : route.view === 'intake' ? <IntakeScreen ctx={ctx} />
    : route.view === 'reorg' ? <ReorgScreen ctx={ctx} />
    : <HomeScreen ctx={ctx} domain={route.domain} />
  return createPortal(screen, host)
}
