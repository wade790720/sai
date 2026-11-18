import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { ChevronDown, ChevronRight, MoreHorizontal, Pencil, Search } from 'lucide-react'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Card } from '../../../components/Card'
import { Checkbox } from '../../../components/Checkbox'
import { Dialog } from '../../../components/Dialog'
import { EmptyState } from '../../../components/EmptyState'
import { IconButton } from '../../../components/IconButton'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { Menu, type MenuItem } from '../../../components/Menu'
import { RowButton } from '../../../components/RowButton'
import { Select } from '../../../components/Select'
import { Skeleton } from '../../../components/Skeleton'
import { Tooltip } from '../../../components/Tooltip'
import {
  RuntimeHttpError, runtimeActivateStaged, runtimeEssence, runtimeEssenceSaved, runtimeLibraryAcceptAll, runtimeLibraryAlias,
  runtimeLibraryAskAgain, runtimeLibraryDecide, runtimeLibraryDelete, runtimeLibraryGrant, runtimeLibraryJob, runtimeLibraryJobCancel, runtimeLibraryJobs,
  runtimeLibraryGrantRevoke, runtimeLibraryJobStart, runtimeLibraryMoveRegion, runtimeLibraryOriginal, runtimeLibraryProposals, runtimeLibraryRefine,
  runtimeLibraryRefineGet, runtimeLibraryRefined, runtimeLibraryRefinedDelete, runtimeLibraryKeepAsIs, runtimeLibraryRename, runtimeLibraryReorgPreview,
  runtimeLibrarySource, runtimeLibrarySources, type EssenceResult, type LibrarySearchMeta,
  type LibraryDeleteImpact, type RefinePreview, type RefinedDocument, type RefinedParagraph, type ReorgPreview,
} from '../../../lib/runtimeApi'
import { ActivateConsent } from '../../sai-home/collection/ActivateConsent'
import {
  batchProgress, grownLabel, jobActive, jobReasonKey, needsSettings, proposalChanges, providerErrorKey,
  quoteLocator, reasonKey, searchQuery, sourcesWithoutSuggestion,
  type LibraryCitedBy, type LibraryJob, type LibraryPage, type LibraryProposal, type LibrarySource, type LibraryTree, type RegionRef,
} from '../../sai-home/knowledge/library/model'
import { useLibraryImport } from './LibraryImport'
import { OriginalBody } from './OriginalMarkdown'
import {
  ESSENCE_TAG, EVIDENCE, UNPLACED_KEY, byFolder, essenceCallCeiling, essenceState, findPlace, inPlace, monthDay, needs, placeOf, recent,
  routeId, routeKey, searchLine, stagedRunId, totals, type LibraryRoute, type Place,
} from './model'
import type { LibraryStore } from './useLibraryData'
import { LibraryClaims, SummaryVersions, TopicClaims } from './TopicReview'
import { RetrievalConsent } from './RetrievalConsent'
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

/** Rows a Library home block shows before 「全部」 opens the region page. */
const ROWS_PER_BLOCK = 8

const kindLabel = (t: TFunction, kind: string | null) =>
  t(kind ? `library.kind.${kind}` : 'library.kind.FILE', { defaultValue: t('library.kind.FILE') })

const placeName = (t: TFunction, place: Pick<Place, 'region'>) => place.region?.name ?? t('library.unplaced')

/** The library screen for one route, drawn into the element the engine gave. */
export function LibraryHost({ host, route, ctx, onDrawn }: { host: HTMLElement; route: LibraryRoute; ctx: LibraryContext; onDrawn: () => void }) {
  // Screens load their own data, so any change under the host moves the margin notes and the breadcrumb (one frame later).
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

function Loading({ failed, onRetry }: { failed: boolean; onRetry: () => void }) {
  const { t } = useTranslation('saiShell')
  return failed
    ? <p className="lnone" role="alert">{t('library.failed')} <Link onClick={onRetry}>{t('library.retry')}</Link></p>
    : <div className="lload" aria-busy="true"><p className="lnone" role="status">{t('library.home.loading')}</p><Skeleton width="60%" /><Skeleton width="90%" /><Skeleton width="40%" /></div>
}

function SourceRow({ s }: { s: LibrarySource }) {
  const { t } = useTranslation('saiShell')
  const day = monthDay(s.imported_at)
  const refined = s.refined
  return (
    <RowButton className="lrow" data-go={`src:${routeKey(s.id)}`} data-testid="v85-source-row" data-source-id={s.id}>
      <span className="lt">
        <b>{s.title}</b>
        <small>
          {kindLabel(t, s.source_kind)}
          {s.source_folder && ` · ${s.source_folder}`}
          {day && ` · ${t('library.src.importedOn', { day })}`}
          {s.citation_count > 0 && ` · ${t('library.src.citedTimes', { count: s.citation_count })}`}
          {refined && !refined.stale
            ? ` · ${t(refined.as_is ? 'library.src.keptAsIs' : 'library.src.refined')}`
            : ` · ${t('library.src.unrefined')}`}
        </small>
      </span>
      <Badge dot tone={s.active ? 'accent' : 'neutral'} dashed={!s.active}>{s.active ? t('library.active') : t('library.staged')}</Badge>
    </RowButton>
  )
}

/** 「移到區域」: one Owner placement. Lists only the regions that exist now; the current one is not offered. */
function MoveToRegion({ source, regions, onMoved }: {
  source: Pick<LibrarySource, 'id' | 'title' | 'primary_region'>
  regions: readonly RegionRef[]
  onMoved: () => void
}) {
  const { t } = useTranslation('saiShell')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const [choice, setChoice] = useState('')
  const others = regions.filter((r) => r.id !== source.primary_region?.id)
  if (!others.length) return null
  const move = async (regionId: string) => {
    if (!regionId) return
    setBusy(true); setFailed(null)
    try {
      await runtimeLibraryMoveRegion(source.id, regionId)
      // Cleared at once, so the button cannot send the same move again while the screens reload.
      setChoice('')
      // The star map and every Library screen read the same placements, so both reload.
      window.dispatchEvent(new Event('sai:library'))
      onMoved()
    } catch (err) {
      setFailed(err instanceof RuntimeHttpError && err.code === 'region_not_found' ? 'library.move.gone' : 'library.move.failed')
    } finally { setBusy(false) }
  }
  return (
    <span className="lmove">
      {/* Choosing a region alone never moves the source; 「移動」 does. */}
      <Select testId="v85-move-region" label={t('library.move.label', { title: source.title })} value={choice} disabled={busy}
        placeholder={t('library.move.menu')} options={others.map((r) => ({ value: r.id, label: r.name }))} onChange={setChoice} />
      <Button data-testid="v85-move-go" aria-label={t('library.move.goLabel', { title: source.title })} disabled={busy || !choice} onClick={() => void move(choice)}>{t('library.move.go')}</Button>
      {failed && <span className="lerr" role="alert">{t(failed)}</span>}
    </span>
  )
}

type RefinedFlag = LibrarySource['refined']

/** 「不需提煉」 on a source with no valid 提煉稿; 「取消「不需提煉」」 on one whose valid 提煉稿 is the source as it is. No model call. */
function useKeepAsIs(sourceId: string, refined: RefinedFlag, onDone?: () => void) {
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

function KeepAsIs({ sourceId, refined, onDone }: { sourceId: string; refined: RefinedFlag; onDone?: () => void }) {
  const { t } = useTranslation('saiShell')
  const keep = useKeepAsIs(sourceId, refined, onDone)
  if (!keep.shown) return null
  return (
    <span className="lkeep">
      <Button variant="text" data-testid={keep.valid ? 'v85-keep-as-is-undo' : 'v85-keep-as-is'} disabled={keep.busy} onClick={() => void keep.run()}>
        {t(keep.label)}
      </Button>
      {keep.error && <span className="lerr" role="alert">{t(keep.error)}</span>}
    </span>
  )
}

/**
 * A 區域 page row's actions in one 「⋯」 menu. Inline they need about 300px, half of the widest row, and push the
 * row onto two lines below a 1300px window; the menu keeps the row on one line at every width.
 * 「移到區域…」 opens a dialog with the region list (smaller than a submenu, which Menu does not have).
 */
function RowActions({ source, regions, onMoved }: { source: LibrarySource; regions: readonly RegionRef[]; onMoved: () => void }) {
  const { t } = useTranslation('saiShell')
  const keep = useKeepAsIs(source.id, source.refined)
  const [moving, setMoving] = useState(false)
  const items: MenuItem[] = []
  if (keep.shown) items.push({ key: keep.valid ? 'keep-as-is-undo' : 'keep-as-is', label: t(keep.label), onSelect: () => void keep.run(), disabled: keep.busy })
  if (regions.some((r) => r.id !== source.primary_region?.id)) items.push({ key: 'move', label: t('library.move.menu'), onSelect: () => setMoving(true) })
  if (!items.length) return null
  return (
    <span className="lacts">
      {keep.error && <span className="lerr" role="alert">{t(keep.error)}</span>}
      <Menu icon label={t('library.rowActions', { title: source.title })} items={items} testId="v85-row-actions">
        <MoreHorizontal size={16} aria-hidden="true" />
      </Menu>
      <Dialog open={moving} onClose={() => setMoving(false)} title={t('library.move.label', { title: source.title })} closeLabel={t('library.cancel')}>
        <MoveToRegion source={source} regions={regions} onMoved={() => { setMoving(false); onMoved() }} />
      </Dialog>
    </span>
  )
}

/** 「刪除」 a 提煉稿 after one confirmation. The server appends a tombstone; nothing is rewritten. */
function RemoveRefined({ id, onRemoved }: { id: string; onRemoved: (now: RefinedDocument | null) => void }) {
  const { t } = useTranslation('saiShell')
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const remove = async () => {
    setBusy(true); setFailed(false)
    try {
      const { refined } = await runtimeLibraryRefinedDelete(id)
      setAsking(false)
      window.dispatchEvent(new Event('sai:library'))
      onRemoved(refined)
    } catch { setFailed(true) } finally { setBusy(false) }
  }
  if (!asking) return <Button variant="text" data-testid="v85-refined-remove" onClick={() => setAsking(true)}>{t('library.src.removeRefined')}</Button>
  return (
    <span className="lkeep lask" role="group" data-testid="v85-refined-remove-confirm">
      <span>{t('library.src.removeRefinedAsk')}</span>
      <Button data-testid="v85-refined-remove-yes" disabled={busy} onClick={() => void remove()}>{t('library.src.removeRefinedYes')}</Button>
      <Button variant="text" disabled={busy} onClick={() => setAsking(false)}>{t('library.cancel')}</Button>
      {failed && <span className="lerr" role="alert">{t('library.src.removeRefinedFailed')}</span>}
    </span>
  )
}

/** Source rows of one place; with `regions`, each row has a 「⋯」 menu with 「不需提煉」 and 「移到區域」. */
function SourceRows({ list, regions, onMoved }: { list: readonly LibrarySource[]; regions?: readonly RegionRef[]; onMoved?: () => void }) {
  return (
    <div className="lrows">
      {list.map((s) => regions
        ? <div key={s.id} className="lrow-line"><SourceRow s={s} /><RowActions source={s} regions={regions} onMoved={onMoved ?? (() => undefined)} /></div>
        : <SourceRow key={s.id} s={s} />)}
    </div>
  )
}

/** 「這個區域全部不需提煉」: every source of the place with no valid 提煉稿, in one call. */
function KeepPlaceAsIs({ list }: { list: readonly LibrarySource[] }) {
  const { t } = useTranslation('saiShell')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<{ done: number } | 'failed' | null>(null)
  const open = list.filter((s) => !s.refined || s.refined.stale)
  if (!open.length && !note) return null
  const run = async () => {
    setBusy(true); setNote(null)
    try {
      const got = await runtimeLibraryKeepAsIs(open.map((s) => s.id))
      setNote({ done: got.marked })
      window.dispatchEvent(new Event('sai:library'))
    } catch { setNote('failed') } finally { setBusy(false) }
  }
  return (
    <div className="libacts">
      {open.length > 0 && <Button data-testid="v85-region-keep-as-is" disabled={busy} onClick={() => void run()}>{t('library.src.regionKeepAsIs', { count: open.length })}</Button>}
      {note === 'failed' && <span className="lerr" role="alert">{t('library.src.keepAsIsFailed')}</span>}
      {note && note !== 'failed' && <span className="why" role="status">{t('library.src.regionKeepAsIsDone', { count: note.done })}</span>}
    </div>
  )
}

function EssenceTag({ essence }: { essence: EssenceResult | null | undefined }) {
  const { t } = useTranslation('saiShell')
  if (essence === undefined) return <Badge dashed aria-hidden="true">…</Badge>
  const [label, tone] = ESSENCE_TAG[essenceState(essence)]
  return <Badge data-testid="v85-essence-tag" tone={tone === 'ok' ? 'accent' : tone === 'conf' ? 'error' : 'neutral'} dashed={tone === 'none' || tone === 'stale'}>{t(label)}</Badge>
}

const regionsOf = (tree: LibraryTree) => tree.regions.map((g) => g.region)

/* ───────── 檔案庫首頁 ───────── */

function HomeScreen({ ctx, domain }: { ctx: LibraryContext; domain: string | null }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib, atlas } = ctx
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<{ sources: LibrarySource[]; search: LibrarySearchMeta | null } | 'failed' | null>(null)
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set())
  const root = useRef<HTMLDivElement>(null)
  const imp = useLibraryImport(lib.imports)

  useEffect(() => {
    const id = window.setTimeout(() => setQ(searchQuery(query)), 200)
    return () => window.clearTimeout(id)
  }, [query])
  useEffect(() => {
    if (!q) { setHits(null); return }
    let live = true
    runtimeLibrarySources({ q }).then((body) => { if (live) setHits(body) }, () => { if (live) setHits('failed') })
    return () => { live = false }
  }, [q])

  const ready = lib.tree !== null && lib.sources !== null
  // From the star map: open on that region's block.
  useLayoutEffect(() => {
    if (!ready || !domain) return
    root.current?.querySelector(`[data-dom="${CSS.escape(domain)}"]`)?.scrollIntoView({ block: 'start' })
  }, [ready, domain])

  if (!lib.tree || !lib.sources) return <div ref={root}><Header /><Loading failed={lib.failed} onRetry={lib.refresh} /></div>
  const tree = lib.tree
  const sources = lib.sources
  const all = totals(tree, sources)
  const need = needs({
    staged: sources.filter((s) => !s.active).length,
    proposals: lib.proposals.length,
    essences: tree.regions.filter((g) => lib.essences.has(g.region.id))
      .map((g) => ({ place: { key: routeKey(g.region.id), name: g.region.name }, essence: lib.essences.get(g.region.id) ?? null })),
  }, t)
  const unplaced = inPlace(sources, null, new Set(tree.regions.map((g) => g.region.id)))
  // A region block is a heading card with its source rows indented under it; the arrow folds the rows away.
  const fold = (key: string, name: string) => {
    const open = !closed.has(key)
    return {
      open,
      arrow: <IconButton data-testid="v85-region-toggle" aria-expanded={open} label={t('library.src.regionToggle', { name })}
        onClick={() => setClosed((prev) => { const next = new Set(prev); if (open) next.add(key); else next.delete(key); return next })}>
        {open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
      </IconButton>,
    }
  }

  return (
    <div ref={root} data-testid="v85-lib-home" className={imp.dragging ? 'ldrop' : undefined} {...imp.dropProps}>
      <Header />
      {sources.length > 0 && <div className="limport-bar">{imp.button}<span className="lnone">{t('library.import.dropHint')}</span></div>}
      {imp.report}
      <div className="libstats" data-testid="v85-lib-stats">
        <span><b>{all.sources}</b> {t('library.home.stat.sources', { count: all.sources })}</span>
        <span><b>{all.regions}</b> {t('library.home.stat.regions', { count: all.regions })}</span>
        <span><b>{all.unplaced}</b> {t('library.home.stat.unplaced', { count: all.unplaced })}</span>
        <span><b>{all.cited.toLocaleString(i18n.language)}</b> {t('library.home.stat.cited', { count: all.cited })}</span>
      </div>
      {sources.length === 0
        ? <Card data-testid="v85-lib-empty"><EmptyState title={t('library.home.emptyTitle')} action={imp.button}>{t('library.home.empty')}</EmptyState></Card>
        : <>
          <div className="libsearch" data-n="libsearch">
            <Input id="libq" variant="search" icon={<Search size={16} aria-hidden="true" />} data-testid="v85-lib-search" placeholder={t('library.home.searchPlaceholder')} aria-label={t('library.search')} autoComplete="off" value={query}
              onChange={(e) => setQuery(e.target.value)} />
          </div>
          {q && hits !== null && (
            <div className="lres" data-testid="v85-lib-results">
              {hits === 'failed'
                ? <p className="lnone" role="alert">{t('library.home.searchFailed')}</p>
                : <>
                  <p className="meta" data-testid="v85-lib-search-meta" data-fallback={hits.search?.fallback ?? ''}>{searchLine(hits.sources.length, hits.search, t)}</p>
                  {hits.sources.length
                    ? <SourceRows list={hits.sources.slice(0, 8)} />
                    : <p className="lnone">{t('library.home.noHits')}</p>}
                </>}
            </div>
          )}
        </>}
      <h3 className="sh">{t('library.home.needHeading')}</h3>
      <div className="libneed" data-n="libneed" data-testid="v85-lib-need">
        {need.length
          ? need.map((n) => <div key={n.go + n.text} className={`pin c-${n.tone}`} data-go={n.go}><p>{n.text}</p></div>)
          : <p className="lnone">{t('library.home.needNone')}</p>}
      </div>
      <RetrievalConsent />
      <LibraryClaims title={(id) => lib.source(id)?.title ?? id} />
      <h3 className="sh" data-n="lshelves">{t('library.home.regions')}</h3>
      {tree.regions.length === 0 && sources.length > 0 && <p className="lnone">{t('library.home.noRegions')}</p>}
      {tree.regions.map((g) => {
        const key = routeKey(g.region.id)
        const list = inPlace(sources, g.region)
        const { open, arrow } = fold(key, g.region.name)
        return (
          <section key={g.region.id} className="ldom" data-dom={key} data-testid="v85-lib-region" data-region-id={g.region.id}>
            <div className="ldh">
              {arrow}
              <Link variant="plain" data-testid="v85-region-name" data-go={`shelf:${key}`}><b>{g.region.name}</b></Link><span className="n">{t('library.count.sources', { count: g.count })}</span>
              <EssenceTag essence={lib.essences.get(g.region.id)} />
              {atlas.has(g.region.id) && <Link data-go={`district:${g.region.id}`}>{t('library.home.onMap')}</Link>}
            </div>
            {open && <div className="ldb" data-testid="v85-region-rows">
              {list.length
                ? <SourceRows list={list.slice(0, ROWS_PER_BLOCK)} />
                : <p className="lnone">{t('library.region.noSources')}</p>}
              {list.length > ROWS_PER_BLOCK && <Link data-go={`shelf:${key}`}>{t('library.home.allSources', { count: list.length })}</Link>}
            </div>}
          </section>
        )
      })}
      {unplaced.length > 0 && (() => { const { open, arrow } = fold(UNPLACED_KEY, t('library.unplaced')); return (
        <section className="ldom" data-dom={UNPLACED_KEY} data-testid="v85-lib-unplaced">
          <div className="ldh">
            {arrow}
            <Link variant="plain" data-testid="v85-region-name" data-go={`shelf:${UNPLACED_KEY}`}><b>{t('library.unplaced')}</b></Link><span className="n">{t('library.count.sources', { count: unplaced.length })}</span>
            {/* Pending suggestions already lead to the organise screen through 「需要你」. */}
            {lib.proposals.length === 0 && <Link data-testid="v85-lib-reorg-open" data-go="doc:reorg">{t('library.reorg')}</Link>}
          </div>
          {open && <div className="ldb" data-testid="v85-region-rows">
            <p className="why">{t('library.home.unplacedNote')}</p>
            {byFolder(unplaced).map(({ folder, sources: rows }) => (
              <div key={folder} className="lfolder" data-testid="v85-lib-folder" data-folder={folder}>
                <p className="dom">{folder || t('library.noFolder')} <span className="n">{t('library.count.sources', { count: rows.length })}</span></p>
                <SourceRows list={rows.slice(0, ROWS_PER_BLOCK)} />
              </div>
            ))}
            {unplaced.length > ROWS_PER_BLOCK && <Link data-go={`shelf:${UNPLACED_KEY}`}>{t('library.home.allSources', { count: unplaced.length })}</Link>}
          </div>}
        </section>
      ) })()}
      {sources.length > 0 && <>
        <h3 className="sh">{t('library.home.recent')}</h3>
        <SourceRows list={recent(sources)} />
      </>}
    </div>
  )
}

function Header() {
  const { t } = useTranslation('saiShell')
  return <>
    <div className="dateline">{t('library.paneLibrary')}</div>
    <h1 className="greet">{t('library.home.greet')}</h1>
    <p className="sub">{t('library.home.sub')}</p>
  </>
}

/* ───────── 區域頁（未歸屬也用這頁） ───────── */

function RegionScreen({ placeKey, ctx }: { placeKey: string | null; ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib, atlas } = ctx
  if (!lib.tree || !lib.sources) return <Loading failed={lib.failed} onRetry={lib.refresh} />
  const place = findPlace(lib.tree, placeKey)
  if (!place) return <><div className="over">{t('library.paneLibrary')}</div><p className="lnone" role="alert">{t('library.region.notFound')}</p><Link data-go="doc:lib">{t('library.region.back')}</Link></>
  const list = inPlace(lib.sources, place.region, new Set(lib.tree.regions.map((g) => g.region.id)))
  const active = list.filter((s) => s.active).length
  const cited = list.reduce((n, s) => n + s.citation_count, 0)
  const regions = regionsOf(lib.tree)
  const name = placeName(t, place)

  return (
    <div data-testid="v85-lib-region-page" data-region-id={place.region?.id ?? ''}>
      <div className="over">{t('library.paneLibrary')}</div>
      <h1 className="ttl">{name}</h1>
      <div className="meta">{t('library.count.sourcesFull', { count: list.length })} · {active === list.length ? t('library.region.allActive') : t('library.region.someActive', { count: active })} · {t('library.region.cited', { count: cited })}</div>
      {place.region && atlas.has(place.region.id) && <div className="libacts"><Link data-testid="v85-region-on-map" data-go={`district:${place.region.id}`}>{t('library.region.onMap')}</Link></div>}
      {place.region && <Essence regionId={place.region.id} count={list.length} ctx={ctx} />}
      {place.region && <RegionRecord regionId={place.region.id} ctx={ctx} />}
      {/* Pending suggestions already lead to the organise screen through 「需要你」. */}
      {!place.region && list.length > 0 && lib.proposals.length === 0 && <div className="libacts"><Link data-testid="v85-region-reorg-open" data-go="doc:reorg">{t('library.reorg')}</Link></div>}
      {!place.region && <p className="why" data-testid="v85-unplaced-no-record">{t('library.region.unplacedNoRecord')}</p>}
      <section className="sec" data-n="lsrcs">
        <h3>{t('library.region.sourcesHeading')}</h3>
        {!list.length && <p className="lnone">{t('library.region.noSources')}</p>}
        <KeepPlaceAsIs list={list} />
        {place.region
          ? <SourceRows list={list} regions={regions} onMoved={lib.refresh} />
          : byFolder(list).map(({ folder, sources: rows }) => (
            <div key={folder} className="lfolder" data-testid="v85-lib-folder" data-folder={folder}>
              <p className="dom">{folder || t('library.noFolder')} <span className="n">{t('library.count.sources', { count: rows.length })}</span></p>
              <SourceRows list={rows} regions={regions} onMoved={lib.refresh} />
            </div>
          ))}
      </section>
    </div>
  )
}

/** The region's summary versions and claims, keyed by region id. A new essence run writes a version and may propose claims, so both reload when its time changes. */
function RegionRecord({ regionId, ctx }: { regionId: string; ctx: LibraryContext }) {
  const { i18n } = useTranslation('saiShell')
  const stamp = ctx.lib.essences.get(regionId)?.at ?? undefined
  return <>
    <SummaryVersions regionId={regionId} language={i18n.language} stamp={stamp} />
    <TopicClaims regionId={regionId} title={(id) => ctx.lib.source(id)?.title ?? id} stamp={stamp} />
  </>
}

type Ess = EssenceResult | null

/** The region's essence, keyed by region id: a rename keeps it, and two regions with one name never share it. */
function Essence({ regionId, count, ctx }: { regionId: string; count: number; ctx: LibraryContext }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib } = ctx
  const saved = lib.essences.get(regionId)
  const [essence, setEssence] = useState<Ess | undefined>(saved)
  const [asking, setAsking] = useState(false)
  const [agree, setAgree] = useState(false)
  const [needAgree, setNeedAgree] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<Set<number>>(() => new Set())
  const [left, setLeft] = useState<{ id: string; title?: string }[]>([])

  // The saved essence is read again here, so a result made elsewhere since shows.
  useEffect(() => {
    let live = true
    runtimeEssenceSaved({ region_id: regionId, language: i18n.language })
      .then((found) => { if (live) setEssence(found) }, () => { if (live) setEssence((prev) => prev ?? null) })
    return () => { live = false }
  }, [regionId, i18n.language])

  const title = (id: string) => lib.source(id)?.title ?? id
  const run = async () => {
    if (!agree) { setNeedAgree(true); return }
    setBusy(true); setError(null); setAsking(false)
    try {
      // Same call and messages as the library panel: the answer follows the screen language.
      const result = await runtimeEssence({ region_id: regionId, language: i18n.language })
      setLeft(result.unread ?? [])
      if (!result.ok || !Array.isArray(result.logic) || result.logic.length === 0) { setError(result.error || 'failed'); return }
      const next = { ...result, stale: false }
      setEssence(next)
      lib.setEssence(regionId, next)
    } catch {
      setError('failed')
    } finally {
      setBusy(false); setAgree(false)
    }
  }
  const consent = (
    <div className="lconsent" data-testid="v85-essence-consent">
      <small>{t('library.consentLeaves')}</small>
      <p data-testid="v85-essence-consent-body">{t('library.ess.consentBody', { count, calls: essenceCallCeiling(count) })}</p>
      <label className="tg"><Checkbox data-testid="v85-essence-agree" checked={agree} onChange={(on) => { setAgree(on); setNeedAgree(false) }} /> {t('library.ess.agree')}</label>
      {needAgree && <p className="lerr" role="alert">{t('library.ess.needAgree')}</p>}
      <div className="opts">
        <Button variant="primary" data-testid="v85-essence-go" onClick={() => void run()}>{t('library.ess.send')}</Button>
        <Button variant="text" onClick={() => { setAsking(false); setAgree(false); setNeedAgree(false) }}>{t('library.cancel')}</Button>
      </div>
    </div>
  )
  const err = error && <p className="lerr" data-testid="v85-essence-error" data-error={error} role="alert">{t([`library.essenceError.${error}`, 'library.essenceFailed'])}</p>
  const has = essence && essence.logic?.length > 0
  const unreadRows = left.length ? left : (essence?.unread ?? [])
  const unreadNote = unreadRows.length > 0
    ? <p className="why" data-testid="v85-essence-unread">{t('library.ess.unread', { titles: unreadRows.map((row) => row.title || row.id).join(i18n.language.startsWith('en') ? ', ' : '、') })}</p>
    : null
  const coverage = essence && typeof essence.chars_total === 'number'
    ? <p className="why" data-testid="v85-essence-coverage">{t('library.ess.coverage', { read: essence.chars_read ?? 0, total: essence.chars_total })}</p>
    : null

  if (busy) return <section className="sec" data-n="less"><h3>{t('library.ess.heading')}</h3><p className="lnone" role="status">{t('library.essenceRunning')}</p></section>
  if (essence === undefined) return <section className="sec" data-n="less"><h3>{t('library.ess.heading')}</h3><p className="lnone" role="status">{t('library.ess.loading')}</p></section>
  if (!has) return (
    <section className="sec" data-n="less" data-testid="v85-essence">
      <h3>{t('library.ess.heading')}</h3>
      <p className="lnone">{t('library.ess.none')}</p>
      {err}
      {unreadNote}
      {asking ? consent : count > 0 && <div className="opts"><Button data-testid="v85-essence-ask" onClick={() => setAsking(true)}>{t('library.ess.extract', { count })}</Button></div>}
    </section>
  )
  const stale = Boolean(essence.stale)
  const at = monthDay(essence.at)
  return (
    <section className="sec" data-n="less" data-testid="v85-essence">
      <h3>{t('library.ess.heading')}{at && ` · ${t('library.ess.extractedOn', { day: at })}`}</h3>
      {essence.question && <p className="why">{t('library.essenceQuestion', { question: essence.question })}</p>}
      {stale && !asking && (
        <div className="lstale" data-testid="v85-essence-stale">
          <p>{t('library.ess.staleNote')}</p>
          <Button onClick={() => setAsking(true)}>{t('library.ess.again')}</Button>
        </div>
      )}
      {asking && consent}
      {err}
      {essence.summary && <p className={`ess${stale ? ' dim' : ''}`}>{essence.summary}</p>}
      {coverage}
      {unreadNote}
      <div className="llogic">
        {essence.logic.map((sentence, i) => {
          const ev = essence.evidence?.[i]
          const look = ev ? EVIDENCE[ev.label] : null
          const isOpen = open.has(i)
          return (
            <div key={`${i}:${sentence.text}`} className={`lsent${look ? ` k-${look.tone}` : ''}${isOpen ? ' open' : ''}`} data-testid="v85-essence-sentence" data-label={ev?.label ?? ''}
              role="button" tabIndex={0} aria-expanded={isOpen}
              onClick={(e) => { if (!(e.target as HTMLElement).closest('.lwhy')) setOpen((prev) => toggle(prev, i)) }}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpen((prev) => toggle(prev, i)) } }}>
              <p>{look && <Badge className="lev" tone={look.tone === 'ok' ? 'accent' : 'neutral'} dashed={look.tone === 'pen'}>{t(look.labelKey)}</Badge>}{sentence.text}</p>
              {sentence.source_ids.length > 0 && <span className="lsrc">{sentence.source_ids.map(title).join(' · ')}</span>}
              <div className="lwhy">
                <small>{t('library.evidence.why')}</small>
                {ev && ev.checks.length > 0
                  ? ev.checks.map((check, j) => (
                    <blockquote key={`${check.source_id}:${j}`}>
                      <b>{title(check.source_id)}{quoteLocator(check, t) && ` · ${quoteLocator(check, t)}`}</b>
                      {check.quote ? t('library.quote', { text: check.quote }) : ''}
                      {/* An inference needs no quote, so a missing one is not shown as a failure. */}
                      {!check.ok && ev.label !== 'INFERRED' && <em>{t(`library.evidence.reason.${reasonKey(check.reason)}`)}</em>}
                    </blockquote>
                  ))
                  : <p>{ev ? t('library.ess.noQuote') : t('library.ess.noBasis')}</p>}
                {look && <em>{t(look.hintKey)}</em>}
              </div>
            </div>
          )
        })}
      </div>
      {(essence.conflicts ?? []).map((c, i) => (
        <div key={`${i}:${c.about}`} className="lconf" data-n={i === 0 ? 'lconf' : undefined} data-testid="v85-essence-conflict" data-status={c.status}>
          <h4><i />{t('library.ess.conflictHead', { kind: c.status === 'CONFLICTED' ? t('library.evidence.conflicts') : t('library.evidence.UNCONFIRMED'), about: c.about })}</h4>
          {c.sides.map((side, j) => (
            <div key={`${side.source_id}:${j}`} className="lside">
              <b>{title(side.source_id)} · {side.position}</b>
              {side.quote && <blockquote>{t('library.quote', { text: side.quote })}</blockquote>}
              {!side.ok && <p className="why">{t(`library.evidence.reason.${reasonKey(side.reason)}`)}</p>}
            </div>
          ))}
          <p className="why">{c.status === 'CONFLICTED' ? t('library.ess.conflictSides') : t('library.ess.conflictUnconfirmed')}</p>
        </div>
      ))}
      {!stale && !asking && <div className="opts opts--after"><Button variant="text" data-testid="v85-essence-again" onClick={() => setAsking(true)}>{t('library.ess.again')}</Button></div>}
    </section>
  )
}

function toggle(set: Set<number>, i: number) {
  const next = new Set(set)
  if (next.has(i)) next.delete(i)
  else next.add(i)
  return next
}

/* ───────── 來源頁 ───────── */

/** The answers that cite a source, newest first. Title and time only, never the answer's text. */
function CitedBy({ rows, total, onOpen }: { rows: readonly LibraryCitedBy[]; total: number; onOpen: LibraryContext['onOpenAnswer'] }) {
  const { t, i18n } = useTranslation('saiShell')
  const when = (iso: string) => {
    const d = new Date(iso)
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(i18n.language, { dateStyle: 'medium', timeStyle: 'short' })
  }
  return (
    <>
      <ol className="lcited" data-testid="v85-cited-by">
        {rows.map((r) => (
          <li key={r.message_id}>
            {r.deleted
              ? <span className="gone">{t('library.src.citedDeleted')}</span>
              : <Link onClick={() => onOpen(r.thread_id, r.message_id)}>{r.title || t('library.src.citedUntitled')}</Link>}
            <time dateTime={r.created_at}>{when(r.created_at)}</time>
          </li>
        ))}
      </ol>
      {total > rows.length && <p className="why">{t('library.src.citedShown', { shown: rows.length, count: total })}</p>}
    </>
  )
}

function SourceScreen({ sourceKey: key, ctx }: { sourceKey: string | null; ctx: LibraryContext }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib } = ctx
  const id = key ? routeId(key) : null
  const [revision, setRevision] = useState(0)
  const [page, setPage] = useState<LibraryPage | null>(null)
  const [failed, setFailed] = useState(false)
  const [summary, setSummary] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [renameError, setRenameError] = useState(false)
  const [aliasing, setAliasing] = useState(false)
  const [alias, setAlias] = useState('')
  const [aliasError, setAliasError] = useState(false)
  const [originalFailed, setOriginalFailed] = useState(false)
  const [consentOpen, setConsentOpen] = useState(false)
  const [growBusy, setGrowBusy] = useState(false)
  const [growNote, setGrowNote] = useState<{ kind: 'done' | 'none' | 'failed' | 'activated'; reason?: string } | null>(null)
  const [refineOpen, setRefineOpen] = useState(false)
  const [refinePreview, setRefinePreview] = useState<RefinePreview | null>(null)
  const [refineResult, setRefineResult] = useState<RefinedDocument | null>(null)
  const [refineBusy, setRefineBusy] = useState(false)
  const [refineError, setRefineError] = useState<string | null>(null)
  const [refineAgree, setRefineAgree] = useState(false)
  // 「仍要提煉」: the person overrides the clear-structure default; the consent then names the full call count.
  const [refineOverride, setRefineOverride] = useState(false)
  // Delete: the impact preview is read first; nothing is written until the Owner confirms.
  const [deleteImpact, setDeleteImpact] = useState<LibraryDeleteImpact | null>(null)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [deleteFailed, setDeleteFailed] = useState(false)
  const [deleted, setDeleted] = useState<LibraryDeleteImpact | null>(null)
  const deleteCancel = useRef<HTMLButtonElement>(null)
  const deleteOpen = useRef<HTMLButtonElement>(null)
  const deleteWasOpen = useRef(false)
  const { notePage } = lib
  // Focus goes to 取消 when the confirmation opens (the shared Dialog alone would pick its close button, the body
  // has no control), and back to 刪除 when it closes without a delete.
  useEffect(() => {
    if (deleteImpact) { deleteWasOpen.current = true; deleteCancel.current?.focus() }
    else if (deleteWasOpen.current) { deleteWasOpen.current = false; deleteOpen.current?.focus() }
  }, [deleteImpact])

  useEffect(() => {
    if (!id) return
    let live = true
    setFailed(false)
    runtimeLibrarySource(id).then((next) => {
      if (!live) return
      setPage(next)
      notePage(next)
    }, () => { if (live) { setPage(null); setFailed(true) } })
    // The narrative summary from an essence of this one source, when there is one.
    runtimeEssenceSaved({ source_ids: [id], language: i18n.language })
      .then((found) => { if (live) setSummary(found?.summary || null) }, () => undefined)
    runtimeLibraryRefineGet(id).then((body) => {
      if (!live) return
      setRefinePreview(body.preview)
      setRefineResult(body.result)
    }, () => undefined)
    return () => { live = false }
  }, [id, revision, i18n.language, notePage])

  const reload = useCallback(() => { setRevision((n) => n + 1); lib.refresh() }, [lib])
  const refinedFlag: RefinedFlag = refineResult ? { id: refineResult.id, stale: Boolean(refineResult.stale), as_is: refineResult.mode === 'as_is' } : null
  const openRefine = () => {
    setRefineOpen(true); setRefineAgree(false); setRefineError(null); setRefineOverride(false)
    // A source the gate skips is kept as its own 不需提煉 draft, so its region does not count it as waiting.
    // If that save fails, the 不需提煉 button stays in the panel and does the same.
    if (id && refinePreview?.mode === 'skipped' && !(refinedFlag && !refinedFlag.stale)) {
      void runtimeLibraryRefine(id, refinePreview).then(() => {
        window.dispatchEvent(new Event('sai:library'))
        reload()
      }, () => undefined)
    }
  }

  if (!id) return <p className="lnone" role="alert">{t('library.src.notFound')}</p>
  if (deleted) {
    return (
      <div data-testid="v85-source-deleted">
        <div className="over">{t('library.paneLibrary')}</div>
        <p className="why" role="status">{deleted.already_deleted ? t('library.src.deleteAlready') : t('library.src.deleteDone', { title: deleted.title ?? '' })}</p>
        <div className="opts"><Button data-go="doc:lib">{t('library.src.backToLibrary')}</Button></div>
      </div>
    )
  }
  if (failed) return <><div className="over">{t('library.paneLibrary')}</div><p className="lnone" role="alert">{t('library.failed')} <Link onClick={() => setRevision((n) => n + 1)}>{t('library.retry')}</Link></p></>
  if (!page) return <p className="lnone" role="status">{t('library.src.loading')}</p>

  const place = placeOf(lib.tree, page)
  const run = stagedRunId(page.id)
  const revisions = [...(page.revisions ?? [])].reverse()
  const current = page.revisions?.find((r) => r.current)?.revision ?? 1
  const where = page.original.location === 'WEB' ? t('library.src.whereWeb') : page.original.location === 'CONVERSATION' ? t('library.src.whereChat') : t('library.localFile')
  const day = monthDay(page.imported_at)
  const siblings = lib.sources ? inPlace(lib.sources, page.primary_region).filter((s) => s.id !== page.id) : []

  const openOriginal = async () => {
    setOriginalFailed(false)
    if (page.original.uri) { window.open(page.original.uri, '_blank', 'noopener'); return }
    // PDF, images and text open in a new tab; HTML and other types download, so no script in them runs here.
    const tab = page.original.inline ? window.open('', '_blank') : null
    try {
      const { blob, name, inline } = await runtimeLibraryOriginal(page.id)
      const url = URL.createObjectURL(blob)
      if (inline && tab) tab.location.href = url
      else {
        tab?.close()
        const link = document.createElement('a')
        link.href = url
        link.download = name
        link.click()
      }
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch {
      tab?.close()
      setOriginalFailed(true)
    }
  }
  const askDelete = async () => {
    setDeleteFailed(false); setDeleteBusy(true)
    try {
      const impact = await runtimeLibraryDelete(page.id)
      if (impact.already_deleted) { setDeleted(impact); lib.refresh() } else setDeleteImpact(impact)
    } catch { setDeleteFailed(true) } finally { setDeleteBusy(false) }
  }
  const confirmDelete = async () => {
    setDeleteFailed(false); setDeleteBusy(true)
    try {
      const result = await runtimeLibraryDelete(page.id, true)
      setDeleted({ ...result, title: page.title }); setDeleteImpact(null); lib.refresh()
    } catch { setDeleteFailed(true) } finally { setDeleteBusy(false) }
  }
  const rename = async () => {
    if (renaming === null || !renaming.trim()) return
    if (renaming.trim() === page.title) { setRenaming(null); return }
    setRenameError(false)
    try { await runtimeLibraryRename(page.id, renaming); setRenaming(null); reload() } catch { setRenameError(true) }
  }
  const addAlias = async () => {
    const value = alias.trim()
    if (!value) return
    setAliasError(false)
    try {
      await runtimeLibraryAlias(page.id, value)
      setPage({ ...page, aliases: [...(page.aliases ?? []), value] })
      setAlias(''); setAliasing(false)
    } catch { setAliasError(true) }
  }
  // Activation and growth go through ActivateConsent: a grant only when the Owner ticked it.
  const activate = async (grantId?: string) => {
    if (!run) return
    setConsentOpen(false); setGrowBusy(true); setGrowNote(null)
    try {
      const result = await runtimeActivateStaged(run, grantId)
      const g = result.growth
      if (!grantId && !page.active) setGrowNote({ kind: 'activated' })
      else if (g?.ran) setGrowNote({ kind: 'done' })
      else setGrowNote({ kind: 'none', reason: g?.already_grown ? 'already_grown' : g?.no_change_reason ?? 'unknown' })
      reload()
    } catch {
      setGrowNote({ kind: 'failed' })
    } finally { setGrowBusy(false) }
  }

  return (
    <div data-testid="v85-lib-source-page" data-source-id={page.id}>
      <div className="over">{t('library.paneLibrary')}</div>
      {renaming !== null
        ? (
          <form onSubmit={(e) => { e.preventDefault(); void rename() }}>
            <h1 className="ttl"><Input className="lrn" data-testid="v85-rename-input" aria-label={t('library.renameLabel')} value={renaming} maxLength={80} autoFocus
              onChange={(e) => setRenaming(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setRenaming(null) } }} /></h1>
            <div className="opts opts--under-title">
              <Button variant="primary" type="submit" data-testid="v85-rename-save" disabled={!renaming.trim()}>{t('library.renameSave')}</Button>
              <Button variant="text" onClick={() => setRenaming(null)}>{t('library.cancel')}</Button>
            </div>
          </form>
        )
        : (
          <h1 className="ttl">
            {page.title}
            <Tooltip label={t('library.rename')}>
              <IconButton data-testid="v85-rename" label={t('library.rename')} onClick={() => setRenaming(page.title)}><Pencil size={16} aria-hidden="true" /></IconButton>
            </Tooltip>
          </h1>
        )}
      {renameError && <p className="lerr" role="alert">{t('library.renameFailed')}</p>}
      {page.original_title && page.original_title !== page.title && <div className="meta">{t('library.originalTitle', { title: page.original_title })}</div>}
      <div className="meta">
        {kindLabel(t, page.source_kind)} · {where}{day && ` · ${t('library.src.importedOn', { day })}`} · {t('library.versionN', { n: current })} · {t('library.src.citedTimes', { count: page.citation_count })} · {page.active ? t('library.active') : t('library.staged')}
      </div>
      <dl className="lplace" data-testid="v85-source-place">
        <dt>{t('library.src.primaryRegion')}</dt>
        <dd data-testid="v85-source-region" data-region-id={page.primary_region?.id ?? ''}>
          {place ? <Link data-go={`shelf:${place.key}`}>{placeName(t, place)}</Link> : placeName(t, { region: page.primary_region })}
          {lib.tree && <MoveToRegion source={page} regions={regionsOf(lib.tree)} onMoved={reload} />}
        </dd>
        {page.also_in.length > 0 && <>
          <dt>{t('library.src.alsoIn')}</dt>
          <dd data-testid="v85-source-also-in">{page.also_in.map((r, i) => <span key={r.id}>{i > 0 && t('library.listSep')}<Link data-go={`shelf:${routeKey(r.id)}`}>{r.name}</Link></span>)}</dd>
        </>}
        <dt>{t('library.src.sourceFolder')}</dt>
        <dd data-testid="v85-source-folder">{page.source_folder || t('library.noFolder')}</dd>
      </dl>
      <div className="libacts" data-n="lacts">
        <Button variant="primary" data-testid="v85-open-original" disabled={!page.original.uri && !page.original.file}
          title={!page.original.uri && !page.original.file ? t('library.src.originalLocal') : undefined} onClick={() => void openOriginal()}>{t('library.openOriginal')}</Button>
        <Button data-testid="v85-ask" onClick={() => ctx.onAsk({ id: page.id, title: page.title, summary: page.summary })}>{t('library.ask')}</Button>
        <Button data-testid="v85-refine-open" disabled={refineBusy}
          onClick={openRefine}>{t('library.src.refine')}</Button>
        {refineResult && !refineResult.stale && (
          <Button data-testid="v85-open-refined" data-go={`refined:${refineResult.id}`}>{t('library.src.openRefined')}</Button>
        )}
        <KeepAsIs sourceId={page.id} refined={refinedFlag} onDone={reload} />
        <Button variant="text" ref={deleteOpen} data-testid="v85-delete-open" disabled={deleteBusy || deleteImpact !== null}
          onClick={() => void askDelete()}>{t('library.src.delete')}</Button>
      </div>
      <Dialog open={deleteImpact !== null} onClose={() => setDeleteImpact(null)} closeLabel={t('library.cancel')}
        title={t('library.src.deleteTitle', { title: deleteImpact?.title ?? page.title })}
        footer={<>
          <Button variant="text" ref={deleteCancel} data-testid="v85-delete-cancel" onClick={() => setDeleteImpact(null)}>{t('library.cancel')}</Button>
          <Button variant="danger" data-testid="v85-delete-send" disabled={deleteBusy} onClick={() => void confirmDelete()}>{t('library.src.deleteConfirm')}</Button>
        </>}>
        {deleteImpact && <div data-testid="v85-delete-confirm">
          <ul>
            <li>{(deleteImpact.ids?.length ?? 1) > 1 ? t('library.src.deleteWholeMany', { count: deleteImpact.ids?.length }) : t('library.src.deleteWhole')}</li>
            <li data-testid="v85-delete-refined">{t('library.src.deleteRefined', { count: deleteImpact.refined ?? 0 })}</li>
            <li data-testid="v85-delete-claims">{t('library.src.deleteClaims', { count: deleteImpact.claims ?? 0 })}</li>
            <li data-testid="v85-delete-concepts">{t('library.src.deleteConcepts', { count: deleteImpact.concepts ?? 0 })}</li>
          </ul>
          <p>{t('library.src.deleteKeep')}</p>
        </div>}
      </Dialog>
      {deleteFailed && <p className="lerr" role="alert">{t('library.src.deleteFailed')}</p>}
      {originalFailed && <p className="lerr" role="alert">{t('library.originalFailed')}</p>}
      {refineOpen && refinePreview && refinePreview.mode === 'skipped' && !refineOverride && (
        <section className="lconsent" data-testid="v85-refine-skip">
          <h4>{t('library.src.refineSkipTitle')}</h4>
          <p>{t('library.src.refineSkipWhy', {
            headings: refinePreview.rule?.headings ?? 0,
            tables: refinePreview.rule?.tables ?? 0,
            chars: refinePreview.rule?.chars ?? 0,
          })}</p>
          <h4>{t('library.src.outline')}</h4>
          <ol className="lrev" data-testid="v85-refine-outline">
            {(refinePreview.outline ?? []).map((o) => <li key={o.segment_id} data-segment-id={o.segment_id}><span>{o.text}</span></li>)}
          </ol>
          <p>{t('library.src.refineOverrideNote')}</p>
          {!(refinedFlag && !refinedFlag.stale) && <p>{t('library.src.keepAsIsNote')}</p>}
          <div className="opts">
            <Button data-testid="v85-refine-override"
              disabled={!refinePreview.provider || !refinePreview.windows}
              onClick={() => { setRefineOverride(true); setRefineAgree(false); setRefineError(null) }}>{t('library.src.refineOverride')}</Button>
            <KeepAsIs sourceId={page.id} refined={refinedFlag} onDone={() => { setRefineOpen(false); reload() }} />
            <Button variant="text" onClick={() => setRefineOpen(false)}>{t('library.cancel')}</Button>
          </div>
        </section>
      )}
      {refineOpen && refinePreview && (refinePreview.mode !== 'skipped' || refineOverride) && (
        <div className="lconsent" data-testid="v85-refine-consent">
          <p>{t('library.src.refineConsent', {
            title: refinePreview.title || page.title,
            provider: refinePreview.provider || '—',
            chain: (refinePreview.chain || []).join(t('library.listSep')) || (refinePreview.model || '—'),
            calls: refineOverride ? refinePreview.override_calls ?? refinePreview.windows : refinePreview.calls,
          })}</p>
          <label className="tg">
            <Checkbox checked={refineAgree} onChange={setRefineAgree} data-testid="v85-refine-agree" />
            {t('library.src.refineAgree')}
          </label>
          {refineError && <p className="lerr" role="alert">{t(`library.src.refineError.${refineError}`, { defaultValue: t('library.src.refineFailed') })}</p>}
          <div className="opts">
            <Button variant="primary" data-testid="v85-refine-send"
              disabled={!refineAgree || refineBusy || !(refineOverride ? refinePreview.provider && refinePreview.windows : refinePreview.ok)}
              onClick={() => {
                if (!id || !refinePreview) return
                setRefineBusy(true); setRefineError(null)
                void runtimeLibraryRefine(id, refinePreview, refineOverride).then((doc) => {
                  setRefineBusy(false)
                  // A skip reply makes no model draft: the skip panel stays, with what the server just reported.
                  if (doc.mode === 'skipped') {
                    setRefinePreview({ ...refinePreview, mode: 'skipped', calls: 0, override_calls: refinePreview.windows, rule: doc.rule, outline: doc.outline })
                    setRefineOverride(false)
                    return
                  }
                  setRefineResult(doc); setRefineOpen(false); lib.refresh()
                }, (err) => {
                  const code = err instanceof RuntimeHttpError ? String(err.code || 'failed') : 'failed'
                  setRefineError(code); setRefineBusy(false)
                })
              }}>{t('library.src.refineSend')}</Button>
            <Button variant="text" onClick={() => setRefineOpen(false)} disabled={refineBusy}>{t('library.cancel')}</Button>
          </div>
        </div>
      )}
      {refineResult?.stale && (
        <div className="lstale" data-testid="v85-refined-stale">
          <p role="status">{t('library.src.refineStale')}</p>
          <div className="opts">
            <Button data-testid="v85-refined-again" disabled={refineBusy} onClick={openRefine}>{t('library.src.reRefine')}</Button>
            <RemoveRefined id={refineResult.id} onRemoved={(now) => { setRefineResult(now); lib.refresh() }} />
          </div>
        </div>
      )}
      {refineResult?.partial && <p className="why" role="status">{t('library.src.refinePartial')}</p>}
      {run && !page.active && (
        <section className="sec" data-testid="v85-activate">
          <h3>{page.active ? t('library.src.grow') : t('library.src.activate')}</h3>
          {!page.active && <p className="lnone">{t('library.src.stagedNote')}</p>}
          {consentOpen
            ? <ActivateConsent runIds={[run]} busy={growBusy} growOnly={page.active}
              onConfirm={(grantId) => { if (page.active && !grantId) setConsentOpen(false); else void activate(grantId) }} onCancel={() => setConsentOpen(false)} />
            : <div className="opts"><Button data-testid="v85-activate-open" disabled={growBusy} onClick={() => { setGrowNote(null); setConsentOpen(true) }}>
              {page.active ? t('library.src.growFrom') : t('library.src.activateThis')}</Button></div>}
          {growNote?.kind === 'activated' && <p className="why" role="status">{t('library.src.activatedNoGrow')}</p>}
          {growNote?.kind === 'done' && <p className="why" role="status">{t('growthConsent.grown')}</p>}
          {growNote?.kind === 'none' && <p className="why" role="status">{t('growthConsent.notGrown', { reason: growNote.reason })}</p>}
          {growNote?.kind === 'failed' && <p className="lerr" role="alert">{t('growthConsent.growFailed')}</p>}
        </section>
      )}
      {summary && (
        <section className="sec" data-n="lsum">
          <h3>{t('library.summary')}</h3>
          <p className="ess">{summary}</p>
        </section>
      )}
      <section className="sec" data-n="lorig">
        <h3>{t('library.originalFile')}</h3>
        <OriginalBody id={page.id} markdown={page.original.markdown} />
        {page.original.uri && <p className="lpath">{page.original.uri}</p>}
        {page.figures.map((figure, i) => figure.src
          ? <img key={`${figure.src}:${i}`} className="lfig" src={figure.src} alt="" />
          : figure.path ? <p key={`${figure.path}:${i}`} className="lpath">{figure.path}</p> : null)}
      </section>
      <section className="sec" data-n="lgrow">
        <h3>{t('library.src.grown')}</h3>
        {page.concepts.length || page.candidates.length
          ? <div className="lchips">
            {page.concepts.map((c) => <Badge key={c.id} tone="accent">{c.title}</Badge>)}
            {page.candidates.map((c) => <Badge key={c.id} dashed>{grownLabel(c, t)}</Badge>)}
          </div>
          : <p className="lnone">{t('library.src.noConcepts')}</p>}
      </section>
      {run && page.active && (
        <section className="sec" data-testid="v85-activate">
          <h3>{page.active ? t('library.src.grow') : t('library.src.activate')}</h3>
          {!page.active && <p className="lnone">{t('library.src.stagedNote')}</p>}
          {consentOpen
            ? <ActivateConsent runIds={[run]} busy={growBusy} growOnly={page.active}
              onConfirm={(grantId) => { if (page.active && !grantId) setConsentOpen(false); else void activate(grantId) }} onCancel={() => setConsentOpen(false)} />
            : <div className="opts"><Button data-testid="v85-activate-open" disabled={growBusy} onClick={() => { setGrowNote(null); setConsentOpen(true) }}>
              {page.active ? t('library.src.growFrom') : t('library.src.activateThis')}</Button></div>}
          {growNote?.kind === 'activated' && <p className="why" role="status">{t('library.src.activatedNoGrow')}</p>}
          {growNote?.kind === 'done' && <p className="why" role="status">{t('growthConsent.grown')}</p>}
          {growNote?.kind === 'none' && <p className="why" role="status">{t('growthConsent.notGrown', { reason: growNote.reason })}</p>}
          {growNote?.kind === 'failed' && <p className="lerr" role="alert">{t('growthConsent.growFailed')}</p>}
        </section>
      )}
      <section className="sec" data-n="lrev">
        <h3>{t('library.src.versions')}</h3>
        {revisions.length > 1
          ? <ol className="lrev">{revisions.map((r) => (
            <li key={r.id} className={r.current ? 'cur' : ''}>
              {r.current ? <b>{t('library.versionN', { n: r.revision })}</b> : <Link data-go={`src:${routeKey(r.id)}`}>{t('library.versionN', { n: r.revision })}</Link>}
              <span>{monthDay(r.imported_at)}{r.current ? ` · ${t('library.current')}` : ''}</span>
            </li>
          ))}</ol>
          : <ol className="lrev"><li className="cur"><b>{t('library.versionN', { n: 1 })}</b><span>{day}{day && ' · '}{t('library.current')}</span></li></ol>}
        {revisions.length > 1 && <p className="why">{t('library.src.oldKept')}</p>}
        {page.restored_from && <p className="why">{t('library.restored', { n: page.revisions?.find((r) => r.id === page.restored_from)?.revision ?? '?' })}</p>}
        {page.same_bytes_as && <p className="why">{t('library.sameBytes')} <Link data-go={`src:${routeKey(page.same_bytes_as)}`}>{t('library.openSameBytes')}</Link></p>}
        {(page.same_content ?? []).length > 0 && (
          <p className="why">{t('library.sameContent')} {page.same_content?.map((c) => <Link key={c.id} title={c.path} data-go={`src:${routeKey(c.id)}`}>{c.path || c.title} </Link>)}</p>
        )}
      </section>
      <section className="sec" data-n="lcite">
        <h3>{t('library.src.citedBy', { count: page.citation_count })}</h3>
        {page.citation_count > 0
          ? <CitedBy rows={page.cited_by ?? []} total={page.citation_count} onOpen={ctx.onOpenAnswer} />
          : <p className="lnone">{t('library.citedEmpty')}</p>}
      </section>
      <section className="sec" data-n="lalias">
        <h3>{t('library.aliases')}</h3>
        <div className="lchips">
          {(page.aliases ?? []).map((a) => <Badge key={a}>{a}</Badge>)}
          {aliasing
            ? <form onSubmit={(e) => { e.preventDefault(); void addAlias() }}>
              <Input data-testid="v85-alias-input" aria-label={t('library.aliases')} placeholder={t('library.src.aliasPlaceholder')} value={alias} autoFocus
                onChange={(e) => setAlias(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setAliasing(false) } }} />
            </form>
            : <Button variant="text" data-testid="v85-alias-add" onClick={() => setAliasing(true)}>{t('library.src.addAlias')}</Button>}
        </div>
        {aliasError && <p className="lerr" role="alert">{t('library.aliasFailed')}</p>}
        <p className="why">{t('library.src.aliasHint')}</p>
      </section>
      <section className="sec">
        <h3>{t('library.src.siblings')}</h3>
        {siblings.length ? <div className="lrows">{siblings.slice(0, 4).map((s) => <SourceRow key={s.id} s={s} />)}</div> : <p className="lnone">{t('library.src.noSiblings')}</p>}
      </section>
    </div>
  )
}

/* ───────── 提煉稿 ───────── */

/**
 * 提煉稿 deleted while this page is open, with their source id. A delete restarts the star map, which mounts this
 * screen again, and the server no longer returns a deleted draft, so the screen reads 「已刪除」 from here.
 */
const removedRefined = new Map<string, string>()

function RefinedScreen({ refinedId }: { refinedId: string | null }) {
  const { t } = useTranslation('saiShell')
  const [doc, setDoc] = useState<RefinedDocument | null>(null)
  const [failed, setFailed] = useState(false)
  const [openRef, setOpenRef] = useState<number | null>(null)
  const [, setRemoved] = useState(false)

  useEffect(() => {
    if (!refinedId || removedRefined.has(refinedId)) return
    let live = true
    setFailed(false)
    runtimeLibraryRefined(refinedId).then((next) => { if (live) setDoc(next) }, () => { if (live) setFailed(true) })
    return () => { live = false }
  }, [refinedId])

  if (!refinedId) return <p className="lnone" role="alert">{t('library.src.refinedNotFound')}</p>
  const removedFrom = removedRefined.get(refinedId)
  if (removedFrom !== undefined) {
    return (
      <div data-testid="v85-refined-removed">
        <div className="over">{t('library.paneLibrary')} · {t('library.crumb.refined')}</div>
        <p className="why" role="status">{t('library.src.removedRefined')}</p>
        {removedFrom && <div className="opts"><Button data-go={`src:${routeKey(removedFrom)}`}>{t('library.src.seeOriginal')}</Button></div>}
      </div>
    )
  }
  if (failed) return <p className="lnone" role="alert">{t('library.failed')}</p>
  if (!doc) return <p className="lnone" role="status">{t('library.src.refinedLoading')}</p>

  const sourceId = doc.sources?.[0]?.id || doc.source_id || ''
  const sections = doc.body?.sections ?? []
  const paras = doc.body?.paragraphs ?? []  // a refine/1 draft (stale) still reads
  const points = doc.key_points ?? []
  const refs = doc.references ?? []
  const omitted = doc.omitted ?? []
  const cite = (n: number) => (
    <Link key={`c${n}`} data-testid={`v85-cite-${n}`} onClick={() => setOpenRef(n)}>[{n}]</Link>
  )
  const marked = (text: string) => text.split(/(\[\d+\])/g).map((part, j) => {
    const m = /^\[(\d+)\]$/.exec(part)
    return m ? <span key={j}>{cite(Number(m[1]))}</span> : <span key={j}>{part}</span>
  })
  const insuf = (label?: string) => label === 'INSUFFICIENT' && <em> {t('library.src.insufficient')}</em>
  const unit = (u: RefinedParagraph, key: number) => (
    <li key={key} className={u.label === 'INSUFFICIENT' ? 'insuf' : undefined}>{u.text} {u.citations.map(cite)}{insuf(u.label)}</li>
  )

  return (
    <div data-testid="v85-refined-page" data-refined-id={doc.id}>
      <div className="over">{t('library.paneLibrary')} · {t('library.crumb.refined')}</div>
      <h1 className="ttl">{t('library.src.refinedTitle')}</h1>
      <div className="meta">
        {doc.provider}{doc.model ? ` · ${doc.model}` : ''}{doc.at ? ` · ${monthDay(doc.at)}` : ''}
        {doc.stale ? ` · ${t('library.src.refineStale')}` : ''}
        {doc.partial ? ` · ${t('library.src.refinePartial')}` : ''}
      </div>
      {doc.mode === 'as_is' && <p className="why" data-testid="v85-refined-as-is">{t('library.src.asIsNote')}</p>}
      {doc.stale && (
        <div className="opts" data-testid="v85-refined-stale">
          {sourceId && <Button data-testid="v85-refined-again" data-go={`src:${routeKey(sourceId)}`}>{t('library.src.reRefine')}</Button>}
          <RemoveRefined id={doc.id} onRemoved={() => { removedRefined.set(refinedId, sourceId); setRemoved(true) }} />
        </div>
      )}
      <div className="libacts">
        {sourceId && (
          <Button variant="primary" data-testid="v85-refined-see-original" data-go={`src:${routeKey(sourceId)}`}>
            {t('library.src.seeOriginal')}
          </Button>
        )}
      </div>
      {points.length > 0 && (
        <section className="sec" data-testid="v85-refined-points">
          <h3>{t('library.src.keyPoints')}</h3>
          <ul className="rlist">{points.map(unit)}</ul>
        </section>
      )}
      <section className="sec" data-testid="v85-refined-body">
        <h3>{t('library.src.refinedBody')}</h3>
        {!sections.length && !paras.length && <p className="lnone">{t('library.src.refinedEmpty')}</p>}
        {sections.map((s, i) => (
          <div key={i} className="rsec" data-testid="v85-refined-section">
            {s.heading && <h4>{s.heading}{insuf(s.label)}</h4>}
            {s.blocks.map((b, j) => {
              if (b.kind === 'list') {
                const items = b.items.map(unit)
                return b.ordered
                  ? <ol key={j} className="rlist" data-testid="v85-refined-list">{items}</ol>
                  : <ul key={j} className="rlist" data-testid="v85-refined-list">{items}</ul>
              }
              if (b.kind === 'table') {
                const row = (r: (typeof b.rows)[number], k: number, Cell: 'th' | 'td') => (
                  <tr key={k} className={r.label === 'INSUFFICIENT' ? 'insuf' : undefined}>
                    {r.cells.map((c, x) => <Cell key={x}>{c}{x === r.cells.length - 1 && <> {r.citations.map(cite)}{insuf(r.label)}</>}</Cell>)}
                  </tr>
                )
                return (
                  <div key={j} className="rtable">
                    <table data-testid="v85-refined-table">
                      {b.header_rows > 0 && <thead>{b.rows.slice(0, b.header_rows).map((r, k) => row(r, k, 'th'))}</thead>}
                      <tbody>{b.rows.slice(b.header_rows).map((r, k) => row(r, k, 'td'))}</tbody>
                    </table>
                  </div>
                )
              }
              return <p key={j} className={b.label === 'INSUFFICIENT' ? 'ess insuf' : 'ess'}>{marked(b.text)}{insuf(b.label)}</p>
            })}
          </div>
        ))}
        {paras.map((p, i) => (
          <p key={i} className={p.label === 'INSUFFICIENT' ? 'ess insuf' : 'ess'}>{marked(p.text)}{insuf(p.label)}</p>
        ))}
      </section>
      <section className="sec" data-testid="v85-refined-notes">
        <h3>{t('library.src.editorNotes')}</h3>
        <p className="lnone">{t('library.src.noEditorNotes')}</p>
      </section>
      <section className="sec" data-testid="v85-refined-refs">
        <h3>{t('library.src.references')}</h3>
        <ol className="lrev">
          {refs.map((r) => (
            <li key={r.n} className={openRef === r.n ? 'cur' : ''} id={`ref-${r.n}`}>
              <b>[{r.n}]</b> <span>{r.text}</span>
            </li>
          ))}
        </ol>
      </section>
      <section className="sec" data-testid="v85-refined-omitted">
        <h3>{t('library.src.omitted')}</h3>
        {omitted.length
          ? <ul className="lrev">{omitted.map((o) => <li key={o.segment_id}><span>{o.text}</span></li>)}</ul>
          : <p className="lnone">{t('library.src.noOmitted')}</p>}
      </section>
    </div>
  )
}

/* ───────── 新進來源 ───────── */

function IntakeScreen({ ctx }: { ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib } = ctx
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<{ grown: boolean; failed: number } | null>(null)
  const [asking, setAsking] = useState(true)
  if (!lib.sources) return <Loading failed={lib.failed} onRetry={lib.refresh} />
  const staged = lib.sources.filter((s) => !s.active)
  const runs = staged.map((s) => stagedRunId(s.id)).filter((r): r is string => r !== null)

  const activate = async (grantId?: string) => {
    setBusy(true)
    let failed = 0
    for (const run of runs) {
      try { await runtimeActivateStaged(run, grantId) } catch { failed += 1 }
    }
    setDone({ grown: Boolean(grantId), failed })
    setBusy(false)
    lib.refresh()
  }

  return (
    <div data-testid="v85-lib-intake">
      <div className="dateline">{t('library.paneLibrary')} · {t('library.crumb.intake')}</div>
      <h1 className="greet">{staged.length ? t('library.intake.title', { count: staged.length }) : t('library.intake.allSet')}</h1>
      <p className="sub">{staged.length ? t('library.intake.sub') : t('library.intake.subNone')}</p>
      <div className="libstats"><span>{t('library.intake.statStaged')} <b>{staged.length}</b> {t('library.intake.statUnit', { count: staged.length })}</span><span>{t('library.intake.statHere')} <b>{runs.length}</b> {t('library.intake.statUnit', { count: runs.length })}</span><span>{t('library.intake.localOnly')}</span></div>
      {staged.length > 0 && <>
        <h3 className="sh">{t('library.staged')}</h3>
        <div className="lrows">{staged.map((s) => <SourceRow key={s.id} s={s} />)}</div>
      </>}
      {done && (
        <div className="lconsent done" role="status">
          <small>{t('library.active')}</small>
          <p>{done.grown ? t('library.intake.doneGrown') : t('library.intake.doneNone')}{done.failed > 0 && ` ${t('library.intake.failedSome', { count: done.failed })}`}</p>
        </div>
      )}
      {runs.length > 0 && !done && (
        <div className="lconsent" data-n="lgrowc" data-testid="v85-intake-consent">
          <small>{t('library.intake.ask', { count: runs.length })}</small>
          {asking
            ? <ActivateConsent runIds={runs} busy={busy} onConfirm={(grantId) => void activate(grantId)} onCancel={() => setAsking(false)} />
            : <div className="opts"><Button onClick={() => setAsking(true)}>{t('library.intake.again')}</Button></div>}
        </div>
      )}
    </div>
  )
}

/* ───────── 整理提議 ───────── */

function ReorgScreen({ ctx }: { ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib } = ctx
  const { setProposals, refresh } = lib
  const [preview, setPreview] = useState<ReorgPreview | null>(null)
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<'failed' | 'none' | 'consent' | 'changed' | 'nomodel' | null>(null)
  const [job, setJob] = useState<LibraryJob | null>(null)
  const [joined, setJoined] = useState(false)
  const [blocked, setBlocked] = useState<Record<string, string>>({})
  const [decided, setDecided] = useState<{ p: LibraryProposal; v: 'accept' | 'reject' }[]>([])
  const proposals = lib.proposals

  const loadPreview = useCallback(async () => {
    setConsent(false)
    try {
      const next = await runtimeLibraryReorgPreview()
      setPreview(next)
      if (!next.provider && next.count > 0) setNote('nomodel')
    } catch {
      setPreview(null)
      setNote('failed')
    }
  }, [])
  useEffect(() => { void loadPreview() }, [loadPreview])
  // The latest organise run comes back when the page opens (for example after a reload). Older one-call jobs do not.
  useEffect(() => {
    let gone = false
    runtimeLibraryJobs()
      .then((jobs) => {
        const last = jobs.find((j) => j.v === 2)
        if (!gone && last && (jobActive(last) || sourcesWithoutSuggestion(last).length > 0)) setJob(last)
      })
      .catch(() => undefined)
    return () => { gone = true }
  }, [])
  // Follow a moving run. Each finished batch shows its suggestions; when the run ends, the next press covers the rest.
  const finished = job ? batchProgress(job).done : 0
  useEffect(() => {
    if (!job || finished === 0) return
    runtimeLibraryProposals().then(setProposals).catch(() => undefined)
  }, [job?.id, finished, setProposals]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!job || !jobActive(job)) return
    const id = window.setTimeout(() => {
      runtimeLibraryJob(job.id).then(async (next) => {
        setJob(next)
        if (jobActive(next)) return
        const rows = await runtimeLibraryProposals()
        setProposals(rows)
        setBlocked({})
        if (rows.length === 0 && next.state === 'SUCCEEDED') setNote('none')
        await loadPreview()
      }).catch(() => setNote('failed'))
    }, 800)
    return () => window.clearTimeout(id)
  }, [job, setProposals, loadPreview])

  const reorganize = async () => {
    if (!consent || !preview) { setNote('consent'); return }
    setBusy(true); setNote(null); setJoined(false)
    try {
      const grant = await runtimeLibraryGrant(preview)
      const started = await runtimeLibraryJobStart(grant.id)
      // The server hands back a run that already moves (another tab pressed first). That run pays under its own
      // grant, so this press's grant would only wait to expire: revoke it now.
      const join = started.grant_id !== grant.id
      setJoined(join)
      setJob(started)
      if (join) await runtimeLibraryGrantRevoke(grant.id).catch((err) => console.warn('organise: revoking the unused grant failed', err))
    } catch (err) {
      if (err instanceof RuntimeHttpError && err.code === 'consent_mismatch') { setNote('changed'); await loadPreview() } else setNote('failed')
    } finally { setBusy(false) }
  }
  const askAgain = async (id: string) => {
    try { await runtimeLibraryAskAgain(id); await loadPreview() } catch { setNote('failed') }
  }
  const cancel = async () => {
    if (!job) return
    try { setJob(await runtimeLibraryJobCancel(job.id)) } catch { setNote('failed') }
  }
  const decide = async (p: LibraryProposal, v: 'accept' | 'reject') => {
    try {
      await runtimeLibraryDecide(p.id, v)
      setProposals(proposals.filter((x) => x.id !== p.id))
      setDecided((list) => [...list, { p, v }])
      if (v === 'accept') refresh()
    } catch (err) {
      // 409: the source changed after the suggestion, or the region cap is full; the server applied nothing.
      const why = err instanceof RuntimeHttpError && err.code === 'region_full' ? err.code : 'stale'
      setBlocked((prev) => ({ ...prev, [p.id]: why }))
    }
  }
  const acceptAll = async () => {
    setBusy(true)
    try {
      const result = await runtimeLibraryAcceptAll()
      const left: Record<string, string> = { ...(result.over_cap ?? {}) }
      for (const id of result.stale) left[id] = 'stale'
      setBlocked(left)
      setDecided((list) => [...list, ...proposals.filter((x) => !(x.id in left)).map((p) => ({ p, v: 'accept' as const }))])
      setProposals(proposals.filter((x) => x.id in left))
      refresh()
    } catch { setNote('failed') } finally { setBusy(false) }
  }

  const engine = preview?.provider
    ? preview.chain?.length ? t('library.reorgChain', { provider: preview.provider, chain: preview.chain.join(' → ') })
      : preview.model ? `${preview.provider} · ${preview.model}` : preview.provider
    : ''
  const disclosure = preview && preview.provider && preview.count > 0 ? t('library.reorgDisclosure', { count: preview.count, provider: engine }) : null
  const plan = preview && preview.provider && preview.count > 0
    ? t('library.reorgPlan', { batches: preview.batches, size: preview.batch_size, calls: preview.max_calls, retries: preview.retries_per_batch })
    : null
  const active = jobActive(job)
  const progress = job ? batchProgress(job) : null
  const without = job && !active ? sourcesWithoutSuggestion(job) : []
  const excluded = preview?.excluded_ids ?? []
  const start = (
    <div className="lconsent" data-testid="v85-reorg-consent">
      <small>{t('library.consentLeaves')}</small>
      <h4>{t('library.rp.askTitle')}</h4>
      {preview === null && note !== 'failed' && <p>{t('library.rp.checking')}</p>}
      {preview && preview.count === 0 && <p>{t('library.reorgNone')}</p>}
      {disclosure && <p data-testid="v85-reorg-disclosure" data-provider={preview?.provider ?? ''} data-count={preview?.count ?? 0}>{disclosure}</p>}
      {plan && <p data-testid="v85-reorg-plan" data-max-calls={preview?.max_calls ?? 0}>{plan}</p>}
      <label className="tg"><Checkbox data-testid="v85-reorg-agree" checked={consent} disabled={!preview?.provider || !preview.count}
        onChange={(on) => { setConsent(on); setNote(null) }} /> {t('library.reorgConsent')}</label>
      {preview && preview.count > 0 && !active && <p className="why">{t('library.job.grantNote', { calls: preview.max_calls })}</p>}
      <div className="opts">
        <Button variant="primary" data-testid="v85-reorg-go" disabled={busy || active || !consent || !preview?.provider || !preview.count}
          onClick={() => void reorganize()}>{busy ? t('library.reorgRunning') : without.length ? t('library.job.rest') : t('library.reorgStart')}</Button>
      </div>
    </div>
  )

  return (
    <div data-testid="v85-lib-reorg">
      <div className="dateline">{t('library.paneLibrary')} · {t('library.crumb.reorg')}</div>
      <h1 className="greet">{t('library.rp.title')}</h1>
      <p className="sub">{proposals.length ? t('library.rp.subPending') : decided.length ? t('library.rp.subDecided') : t('library.rp.subNone')}</p>
      {job && progress && (
        <div className="ljob" data-n="ljob" data-testid="v85-reorg-job" data-state={job.state} data-reason={job.reason ?? ''}
          data-done={progress.done} data-total={progress.total}>
          <span className="lphase"><span className={`ph ${active ? 'run' : 'done'}`}><i />{t('library.job.progress', progress)}</span></span>
          <em>{t(`library.job.state.${job.state}`)}</em>
          {joined && active && <span data-testid="v85-reorg-joined">{t('library.job.joined')}</span>}
        </div>
      )}
      {job && !active && job.state !== 'SUCCEEDED' && (
        <p className={job.state === 'CANCELLED' ? 'why' : 'lerr'} data-testid="v85-reorg-job-reason">{t(`library.job.reason.${jobReasonKey(job.reason)}`)}</p>
      )}
      {without.length > 0 && (
        <div className="lerr" data-testid="v85-reorg-without">
          <p>{t('library.job.without', { count: without.length })}</p>
          <ul>
            {without.map(({ id, reason, code }) => (
              <li key={id} data-source-id={id} data-reason={reason} data-code={code ?? ''}>{lib.source(id)?.title ?? id}：{reason === 'provider_error'
                ? t('library.job.why.provider_error', { detail: t(`library.job.errorCode.${providerErrorKey(code)}`), code: code || '—' })
                : t(`library.job.why.${reason}`, { defaultValue: t('library.job.why.other') })}</li>
            ))}
          </ul>
          {without.some((w) => needsSettings(w.code)) && <p data-testid="v85-reorg-settings-hint">{t('library.job.settingsHint')}</p>}
        </div>
      )}
      {active && <div className="opts opts--before"><Button onClick={() => void cancel()}>{t('library.job.cancel')}</Button></div>}
      {job?.state === 'SUCCEEDED' && (job.result?.counts?.region_full ?? 0) > 0 && (
        <p className="lerr">{t('library.reorgOverLimit', { count: job.result?.counts?.region_full })}</p>
      )}
      {job && disclosure && <details className="lsent2"><summary>{t('library.rp.sent')}</summary><p>{disclosure} {plan}</p></details>}
      {note === 'failed' && <p className="lerr" role="alert">{t('library.reorgFailed')}</p>}
      {note === 'consent' && <p className="lerr" role="alert">{t('library.reorgConsentNeeded')}</p>}
      {note === 'changed' && <p className="lerr" role="alert">{t('library.reorgChanged')}</p>}
      {note === 'nomodel' && <p className="lerr" role="alert">{t('library.reorgNoModel')}</p>}
      {note === 'none' && <p className="why">{t('library.reorgNone')}</p>}
      {proposals.length === 0 || without.length > 0
        ? start
        : <details className="lsent2"><summary>{t('library.rp.again')}</summary>{start}</details>}
      {excluded.length > 0 && (
        <details className="lsent2" data-testid="v85-reorg-excluded">
          <summary>{t('library.rp.excluded', { count: excluded.length })}</summary>
          <ul>
            {excluded.map((id) => (
              <li key={id} data-source-id={id}>{lib.source(id)?.title ?? id}{' '}
                <Button variant="text" data-testid="v85-reorg-ask-again" disabled={active}
                  onClick={() => void askAgain(id)}>{t('library.rp.askAgain')}</Button></li>
            ))}
          </ul>
        </details>
      )}
      {(proposals.length > 0 || decided.length > 0) && <h3 className="sh">{t('library.rp.heading', { count: proposals.length })}</h3>}
      {proposals.map((p) => <Proposal key={p.id} p={p} blocked={blocked[p.id]} onDecide={(v) => void decide(p, v)} />)}
      {decided.map(({ p, v }) => <Proposal key={p.id} p={p} done={v} />)}
      {proposals.length > 1 && <div className="opts opts--after"><Button data-testid="v85-reorg-accept-all" disabled={busy} onClick={() => void acceptAll()}>{t('library.reorgAcceptAll')}</Button></div>}
    </div>
  )
}

function Proposal({ p, blocked, done, onDecide }: { p: LibraryProposal; blocked?: string; done?: 'accept' | 'reject'; onDecide?: (v: 'accept' | 'reject') => void }) {
  const { t } = useTranslation('saiShell')
  const changes = proposalChanges(p)
  return (
    <div className={`prop${done ? ' done' : ''}`} data-testid="v85-proposal" data-proposal-id={p.id}>
      <div className="pt">
        <b>{changes.title ? t('library.rp.renamed', { from: p.from.title, to: p.to.title }) : p.from.title}</b>
        <p className="pmv" data-testid="v85-proposal-target">
          {changes.region
            ? <><span>{p.from.region_name ?? t('library.rp.unplaced')}</span><i>→</i><span className="to">{p.to.new_region ? t('library.rp.newRegion', { name: p.to.new_region }) : p.to.region_name}</span></>
            : !p.to.region_id && <span>{t('library.rp.noFit')}</span>}
        </p>
        {p.reason && <small>{t('library.reorgReason', { reason: p.reason })}</small>}
        {blocked && <p className="lerr" data-testid="v85-proposal-blocked" data-reason={blocked}>{t(blocked === 'stale' ? 'library.reorgStale' : `library.noCode.${blocked}`)}</p>}
      </div>
      {done
        ? <Badge dot tone={done === 'accept' ? 'accent' : 'neutral'}>{done === 'accept' ? t('library.rp.accepted') : t('library.rp.skipped')}</Badge>
        : <div className="opts">
          <Button variant="primary" data-testid="v85-proposal-accept" disabled={Boolean(blocked)} onClick={() => onDecide?.('accept')}>{t('library.reorgAccept')}</Button>
          <Button variant="text" data-testid="v85-proposal-skip" onClick={() => onDecide?.('reject')}>{t('library.reorgSkip')}</Button>
        </div>}
    </div>
  )
}
