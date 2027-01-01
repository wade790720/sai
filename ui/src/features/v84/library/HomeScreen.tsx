import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight, Search } from 'lucide-react'
import { Card } from '../../../components/Card'
import { EmptyState } from '../../../components/EmptyState'
import { IconButton } from '../../../components/IconButton'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { Tooltip } from '../../../components/Tooltip'
import { runtimeLibrarySources, type EssenceResult, type LibrarySearchMeta } from '../../../lib/runtimeApi'
import { searchQuery, type LibrarySource } from '../../sai-home/knowledge/library/model'
import { DriveButton, ImportButton, ImportReport, ImportZone } from './LibraryImport'
import { openAtEssence } from './arrival'
import { UNPLACED_KEY, byFolder, essenceState, inPlace, needs, recent, routeKey, searchLine, totals } from './model'
import { LibraryClaims } from './TopicReview'
import { RetrievalConsent } from './RetrievalConsent'
import type { LibraryContext } from './LibraryScreens'
import { EssenceTag, Loading, SourceRows } from './rows'

const ROWS_PER_BLOCK = 8
const CLAIMS_SHOWN = 3

export function HomeScreen({ ctx, domain }: { ctx: LibraryContext; domain: string | null }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib, atlas } = ctx
  const root = useRef<HTMLDivElement>(null)

  const ready = lib.tree !== null && lib.sources !== null
  useLayoutEffect(() => {
    if (!ready || !domain) return
    root.current?.querySelector(`[data-dom="${CSS.escape(domain)}"]`)?.scrollIntoView({ block: 'start' })
  }, [ready, domain])

  if (!lib.tree || !lib.sources) return <div ref={root}><Header /><Loading failed={lib.failed} onRetry={lib.refresh} /></div>
  const tree = lib.tree
  const sources = lib.sources
  const all = totals(tree, sources)
  const need = needs({
    essences: tree.regions.filter((g) => lib.essences.has(g.region.id))
      .map((g) => ({ place: { key: routeKey(g.region.id), name: g.region.name }, essence: lib.essences.get(g.region.id) ?? null })),
  }, t)
  const unplaced = inPlace(sources, null, new Set(tree.regions.map((g) => g.region.id)))

  return (
    <ImportZone ref={root} data-testid="v85-lib-home" imp={lib.imports}>
      <Header />
      {sources.length > 0 && <div className="limport-bar"><ImportButton /><DriveButton /><span className="lnone">{t('library.import.dropHint')}</span></div>}
      <ImportReport />
      {tree.unreadFiles && (
        <div className="libneed" role="status" data-testid="v85-lib-unread">
          <div className="pin c-attn"><p>{t('library.home.unreadFiles', { files: tree.unreadFiles.join(t('library.listSep')) })}</p></div>
        </div>
      )}
      <div className="libstats" data-testid="v85-lib-stats">
        <span><b>{all.sources}</b> {t('library.home.stat.sources', { count: all.sources })}</span>
        <span><b>{all.regions}</b> {t('library.home.stat.regions', { count: all.regions })}</span>
        <span><b>{all.unplaced}</b> {t('library.home.stat.unplaced', { count: all.unplaced })}</span>
        <span><b>{all.cited.toLocaleString(i18n.language)}</b> {t('library.home.stat.cited', { count: all.cited })}</span>
      </div>
      {sources.length === 0
        ? <Card data-testid="v85-lib-empty"><EmptyState title={t(tree.unreadFiles ? 'library.home.emptyWaiting' : 'library.home.emptyTitle')} action={<div className="limport-bar"><ImportButton /><DriveButton /></div>}>{t('library.home.empty')}</EmptyState></Card>
        : <LibrarySearch />}
      {need.length > 0 && <>
        <h3 className="sh">{t('library.home.needHeading')}</h3>
        <div className="libneed" data-n="libneed" data-testid="v85-lib-need">
          {need.map(({ essenceOf, ...n }) => <div key={n.go + n.text} className={`pin c-${n.tone}`}><p>{n.text}</p><Link data-go={n.go} onClick={essenceOf ? () => openAtEssence(essenceOf) : undefined}>{n.action}</Link></div>)}
        </div>
      </>}
      {sources.length > 0 && <h3 className="sh" data-n="lshelves">{t('library.home.regions')}</h3>}
      {tree.regions.length === 0 && sources.length > 0 && <p className="lnone">{t('library.home.noRegions')}</p>}
      {tree.regions.map((g) => {
        const key = routeKey(g.region.id)
        const list = inPlace(sources, g.region)
        return (
          <RegionBlock key={g.region.id} dom={key} name={g.region.name} count={g.count} testId="v85-lib-region" regionId={g.region.id}
            actions={<>
              <RegionEssenceTag essence={lib.essences.get(g.region.id)} placeKey={key} title={(id) => lib.source(id)?.title} />
              {atlas.has(g.region.id) && <Link data-go={`district:${g.region.id}`}>{t('library.home.onMap')}</Link>}
            </>}>
            {list.length
              ? <SourceRows list={list.slice(0, ROWS_PER_BLOCK)} />
              : <p className="lnone">{t('library.region.noSources')}</p>}
            {list.length > ROWS_PER_BLOCK && <Link data-go={`shelf:${key}`}>{t('library.home.allSources', { count: list.length })}</Link>}
          </RegionBlock>
        )
      })}
      {unplaced.length > 0 && (
        <RegionBlock dom={UNPLACED_KEY} name={t('library.unplaced')} count={unplaced.length} testId="v85-lib-unplaced"
          actions={<Link data-testid="v85-lib-reorg-open" data-go="doc:reorg">{t('library.reorg')}</Link>}>
          <p className="why">{t('library.home.unplacedNote')}</p>
          {byFolder(unplaced).map(({ folder, sources: rows }) => (
            <div key={folder} className="lfolder" data-testid="v85-lib-folder" data-folder={folder}>
              <p className="dom">{folder || t('library.noFolder')} <span className="n">{t('library.count.sources', { count: rows.length })}</span></p>
              <SourceRows list={rows.slice(0, ROWS_PER_BLOCK)} />
            </div>
          ))}
          {unplaced.length > ROWS_PER_BLOCK && <Link data-go={`shelf:${UNPLACED_KEY}`}>{t('library.home.allSources', { count: unplaced.length })}</Link>}
        </RegionBlock>
      )}
      {sources.length > 0 && <>
        <h3 className="sh">{t('library.home.recent')}</h3>
        <SourceRows list={recent(sources)} />
      </>}
      <RetrievalConsent />
      <LibraryClaims title={(id) => lib.source(id)?.title ?? id} limit={CLAIMS_SHOWN} />
    </ImportZone>
  )
}

function LibrarySearch() {
  const { t } = useTranslation('saiShell')
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<{ sources: LibrarySource[]; search: LibrarySearchMeta | null } | 'failed' | null>(null)
  useEffect(() => {
    const id = window.setTimeout(() => {
      const next = searchQuery(query)
      setQ(next)
      if (!next) setHits(null)
    }, 200)
    return () => window.clearTimeout(id)
  }, [query])
  useEffect(() => {
    if (!q) return
    let live = true
    runtimeLibrarySources({ q }).then((body) => { if (live) setHits(body) }, () => { if (live) setHits('failed') })
    return () => { live = false }
  }, [q])
  return <>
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
  </>
}

/** 有矛盾 opens the region at its essence, where the conflicts come first; the tooltip names each pair. */
function RegionEssenceTag({ essence, placeKey, title }: { essence: EssenceResult | null | undefined; placeKey: string; title: (id: string) => string | undefined }) {
  const { t } = useTranslation('saiShell')
  if (essenceState(essence) !== 'conflict') return <EssenceTag essence={essence} />
  // shortcut: a title is cut at 24 characters so the tooltip stays a few lines; the region page shows it whole.
  const name = (id: string) => { const full = title(id); return !full ? t('library.reorgNoTitle') : full.length > 24 ? `${full.slice(0, 23)}…` : full }
  const pairs = (essence?.conflicts ?? []).filter((c) => c.status === 'CONFLICTED')
    .map((c) => t('library.ess.conflictPair', { a: name(c.sides[0]?.source_id ?? ''), b: name(c.sides[1]?.source_id ?? ''), about: c.about }))
  return (
    <Tooltip label={pairs.join(t('library.listSep'))}>
      <Link variant="plain" data-testid="v85-essence-conflict-link" data-go={`shelf:${placeKey}`} onClick={() => openAtEssence(placeKey)}>
        <EssenceTag essence={essence} />
      </Link>
    </Tooltip>
  )
}

function RegionBlock({ dom, name, count, testId, regionId, actions, children }: {
  dom: string
  name: string
  count: number
  testId: string
  regionId?: string
  actions?: ReactNode
  children: ReactNode
}) {
  const { t } = useTranslation('saiShell')
  const [open, setOpen] = useState(true)
  return (
    <section className="ldom" data-dom={dom} data-testid={testId} data-region-id={regionId}>
      <div className="ldh">
        <IconButton data-testid="v85-region-toggle" aria-expanded={open} label={t('library.src.regionToggle', { name })} onClick={() => setOpen(!open)}>
          {open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
        </IconButton>
        <Link variant="plain" data-testid="v85-region-name" data-go={`shelf:${dom}`}><b>{name}</b></Link><span className="n">{t('library.count.sources', { count })}</span>
        {actions}
      </div>
      {open && <div className="ldb" data-testid="v85-region-rows">{children}</div>}
    </section>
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
