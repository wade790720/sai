import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import {
  RuntimeHttpError, runtimeActivateStaged, runtimeEssence, runtimeEssenceSaved, runtimeLibraryAcceptAll, runtimeLibraryAlias,
  runtimeLibraryDecide, runtimeLibraryGrant, runtimeLibraryJob, runtimeLibraryJobCancel, runtimeLibraryJobRetry, runtimeLibraryJobs,
  runtimeLibraryJobStart, runtimeLibraryOrder, runtimeLibraryOriginal, runtimeLibraryProposals, runtimeLibraryRefine,
  runtimeLibraryRefineGet, runtimeLibraryRefined, runtimeLibraryRename, runtimeLibraryReorgPreview,
  runtimeLibraryShelf, runtimeLibrarySource, runtimeLibrarySources, type EssenceResult, type LibrarySearchMeta,
  type RefinePreview, type RefinedDocument, type ReorgPreview,
} from '../../../lib/runtimeApi'
import { ActivateConsent } from '../../sai-home/collection/ActivateConsent'
import {
  JOB_PHASES, grownLabel, jobActive, jobNeedsNewRun, jobPhase, jobReasonKey, jobRetryable, proposalChanges, providerErrorKey,
  quoteLocator, reasonKey, searchQuery,
  type LibraryJob, type LibraryPage, type LibraryProposal, type LibrarySource,
} from '../../sai-home/knowledge/library/model'
import { OriginalBody } from '../../sai-home/knowledge/library/OriginalMarkdown'
import { OrderGrip } from '../../sai-home/knowledge/library/OrderGrip'
import { dropTarget, moved, placeErrorKey, useDraftRows } from '../../sai-home/knowledge/library/shelfGesture'
import {
  ESSENCE_TAG, EVIDENCE, catalog, essenceCallCeiling, essenceState, findShelf, monthDay, needs, onShelf, recent, searchLine,
  shelfKey, shelfOfSource, sourceIdOf, sourceKey, stagedRunId, totals, type LibraryRoute, type Shelf, type ShelfRow, type Spine,
} from './model'
import type { LibraryStore } from './useLibraryData'
import { MockBlock } from '../mock'
import { LibraryClaims, SummaryVersions, TopicClaims } from './TopicReview'
import { RetrievalConsent } from './RetrievalConsent'
import './library.css'

type Ask = (source: { id: string; title: string; summary: string }) => void

export interface LibraryContext {
  lib: LibraryStore
  /** Star-map domain names, so a shelf can link to the same domain there. */
  atlas: ReadonlySet<string>
  onAsk: Ask
}

const kindLabel = (t: TFunction, kind: string | null) =>
  t(kind ? `library.kind.${kind}` : 'library.kind.FILE', { defaultValue: t('library.kind.FILE') })

/** The library screen for one route, drawn into the element the engine gave. */
export function LibraryHost({ host, route, ctx, onDrawn }: { host: HTMLElement; route: LibraryRoute; ctx: LibraryContext; onDrawn: () => void }) {
  // Screens load their own data, so any change under the host moves the margin notes and the breadcrumb (one frame later).
  useEffect(() => {
    let frame = requestAnimationFrame(onDrawn)
    const watch = new MutationObserver(() => { cancelAnimationFrame(frame); frame = requestAnimationFrame(onDrawn) })
    watch.observe(host, { childList: true, subtree: true })
    return () => { watch.disconnect(); cancelAnimationFrame(frame) }
  }, [host, onDrawn])
  const screen = route.view === 'shelf' ? <ShelfScreen key={route.shelf ?? ''} shelfKey={route.shelf} ctx={ctx} />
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
    ? <p className="lnone" role="alert">{t('library.failed')} <button type="button" className="lnk" onClick={onRetry}>{t('library.retry')}</button></p>
    : <p className="lnone" role="status">{t('library.home.loading')}</p>
}

function SourceRow({ s }: { s: LibrarySource }) {
  const { t } = useTranslation('saiShell')
  const day = monthDay(s.imported_at)
  const refined = s.refined
  return (
    <button type="button" className="lrow" data-go={`src:${sourceKey(s.id)}`} data-testid="v85-source-row" data-source-id={s.id}>
      <span className="lt">
        <b>{s.title}</b>
        <small>
          {kindLabel(t, s.source_kind)}
          {day && ` · ${t('library.src.importedOn', { day })}`}
          {s.citation_count > 0 && ` · ${t('library.src.citedTimes', { count: s.citation_count })}`}
          {refined && !refined.stale
            ? ` · ${t('library.src.refined')}`
            : ` · ${t('library.src.unrevised')}`}
        </small>
      </span>
      <span className={`lst ${s.active ? 'on' : 'stg'}`}>{s.active ? t('library.active') : t('library.staged')}</span>
    </button>
  )
}

function Spines({ list }: { list: Spine[] }) {
  return <span className="spines" aria-hidden="true">{list.map((s, i) => <i key={i} className={s.active ? '' : 'stg'} style={{ height: `${s.h}px` }} />)}</span>
}

function EssenceTag({ essence }: { essence: EssenceResult | null | undefined }) {
  const { t } = useTranslation('saiShell')
  if (essence === undefined) return <span className="etag none" aria-hidden="true">…</span>
  const [label, tone] = ESSENCE_TAG[essenceState(essence)]
  return <span className={`etag ${tone}`}>{t(label)}</span>
}

/* ───────── 圖書館首頁 ───────── */

function HomeScreen({ ctx, domain }: { ctx: LibraryContext; domain: string | null }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib, atlas } = ctx
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<{ sources: LibrarySource[]; search: LibrarySearchMeta | null } | 'failed' | null>(null)
  const root = useRef<HTMLDivElement>(null)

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
  // From the star map: open on that domain's shelves.
  useLayoutEffect(() => {
    if (!ready || !domain) return
    root.current?.querySelector(`[data-dom="${CSS.escape(domain)}"]`)?.scrollIntoView({ block: 'start' })
  }, [ready, domain])

  if (!lib.tree || !lib.sources) return <div ref={root}><Header /><Loading failed={lib.failed} onRetry={lib.refresh} /></div>
  const tree = lib.tree
  const sources = lib.sources
  const all = totals(tree, sources)
  const rows = catalog(tree, sources)
  const staged = sources.filter((s) => !s.active).length
  const shelves = rows.flatMap((d) => d.shelves)
  const need = needs({
    staged,
    proposals: lib.proposals.length,
    essences: shelves.filter((s) => lib.essences.has(s.topic)).map((s) => ({ shelf: s, essence: lib.essences.get(s.topic) ?? null })),
  }, t)

  return (
    <div ref={root} data-testid="v85-lib-home">
      <Header />
      <div className="libstats" data-testid="v85-lib-stats">
        <span><b>{all.sources}</b> {t('library.home.stat.sources', { count: all.sources })}</span><span><b>{all.domains}</b> {t('library.home.stat.domains', { count: all.domains })}</span><span><b>{all.shelves}</b> {t('library.home.stat.topics', { count: all.shelves })}</span>
        <span><b>{all.cited.toLocaleString(i18n.language)}</b> {t('library.home.stat.cited', { count: all.cited })}</span>
      </div>
      <div className="libsearch" data-n="libsearch">
        <svg className="i" viewBox="0 0 16 16"><circle cx="7" cy="7" r="4.5" /><path d="M10.5 10.5 14 14" /></svg>
        <input id="libq" data-testid="v85-lib-search" placeholder={t('library.home.searchPlaceholder')} aria-label={t('library.search')} autoComplete="off" value={query}
          onChange={(e) => setQuery(e.target.value)} />
      </div>
      {q && hits !== null && (
        <div className="lres" data-testid="v85-lib-results">
          {hits === 'failed'
            ? <p className="lnone" role="alert">{t('library.home.searchFailed')}</p>
            : <>
              <p className="meta" data-testid="v85-lib-search-meta" data-fallback={hits.search?.fallback ?? ''}>{searchLine(hits.sources.length, hits.search, t)}</p>
              {hits.sources.length
                ? <div className="lrows">{hits.sources.slice(0, 8).map((s) => <SourceRow key={s.id} s={s} />)}</div>
                : <p className="lnone">{t('library.home.noHits')}</p>}
            </>}
        </div>
      )}
      <h3 className="sh">{t('library.home.needHeading')}</h3>
      <div className="libneed" data-n="libneed" data-testid="v85-lib-need">
        {need.length
          ? need.map((n) => <div key={n.go + n.text} className={`pin c-${n.tone}`} data-go={n.go}><p>{n.text}</p></div>)
          : <p className="lnone">{t('library.home.needNone')}</p>}
      </div>
      <RetrievalConsent />
      <LibraryClaims title={(id) => lib.source(id)?.title ?? id} />
      <h3 className="sh" data-n="lshelves">{t('library.home.shelves')}</h3>
      {rows.length === 0 && <p className="lnone">{t('library.home.emptyShelves')}</p>}
      {rows.map((d) => (
        <section key={d.key} className="ldom" data-dom={d.key} data-testid="v85-lib-domain">
          <div className="ldh">
            <b>{d.domain}</b><span className="n">{t('library.count.sources', { count: d.count })}</span>
            {atlas.has(d.domain) && <a className="lnk" data-go={`atlas:${encodeURIComponent(d.domain)}`}>{t('library.home.onMap')}</a>}
          </div>
          <TopicList domain={d.domain} shelves={d.shelves} essences={lib.essences} refresh={lib.refresh} />
          {d.direct.map((x) => (
            <button key={x.id} type="button" className="ltop" data-go={`src:${sourceKey(x.id)}`}>
              <span className="nm">{x.title}</span><span /><span /><span className="cnt">{t('library.home.sourceArrow')}</span>
            </button>
          ))}
        </section>
      ))}
      <h3 className="sh">{t('library.home.recent')}</h3>
      <div className="lrows">{recent(sources).map((s) => <SourceRow key={s.id} s={s} />)}</div>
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

function TopicList({ domain, shelves, essences, refresh }: {
  domain: string
  shelves: ShelfRow[]
  essences: LibraryStore['essences']
  refresh: () => void
}) {
  const { t } = useTranslation('saiShell')
  const [failed, setFailed] = useState(false)
  const sig = shelves.map((s) => `${s.key}:${s.count}`).join('\0')
  const draft = useDraftRows(shelves, sig)
  const rows = draft.rows

  const move = async (from: number, to: number) => {
    const next = moved(rows, from, to)
    if (!next) return
    draft.replace(next)
    setFailed(false)
    try {
      await runtimeLibraryOrder({ kind: 'topics', domain, ids: next.map((s) => s.topic) })
    } catch {
      draft.revert()
      setFailed(true)
      return
    }
    refresh()
  }

  const drag = (from: number, x: number, y: number) => {
    const hit = dropTarget(x, y, 'topics')
    if (hit?.kind === 'index' && hit.domain === domain) void move(from, hit.index)
  }

  return (
    <>
      {rows.map((s, i) => (
        <div key={s.key} className="ltop-row" data-order-index={i} data-order-kind="topics" data-order-domain={domain}>
          <OrderGrip index={i} count={rows.length} label={t('library.reorder')} testId="v85-topic-grip" onMove={move} onDrag={drag} />
          <button type="button" className="ltop" data-go={`shelf:${s.key}`} data-testid="v85-lib-shelf" data-topic={s.topic}>
            <span className="nm">{s.topic || domain}</span>
            <Spines list={s.spines} /><EssenceTag essence={essences.get(s.topic)} /><span className="cnt">{t('library.count.sources', { count: s.count })}</span>
          </button>
        </div>
      ))}
      {failed && <p className="lerr" role="alert">{t('library.orderFailed')}</p>}
    </>
  )
}

/* ───────── 書架 ───────── */

function ShelfScreen({ shelfKey, ctx }: { shelfKey: string | null; ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib, atlas } = ctx
  const [picked, setPicked] = useState<string | null>(null)
  const [orderError, setOrderError] = useState(false)
  const [placeError, setPlaceError] = useState<string | false>(false)
  if (!lib.tree || !lib.sources) return <Loading failed={lib.failed} onRetry={lib.refresh} />
  const shelf = findShelf(lib.tree, shelfKey)
  if (!shelf) return <><div className="over">{t('library.paneLibrary')}</div><p className="lnone" role="alert">{t('library.shelf.notFound')}</p><a className="lnk" data-go="doc:lib">{t('library.shelf.back')}</a></>
  const domain = lib.tree.domains.find((d) => d.domain === shelf.domain)
  const list = onShelf(lib.sources, shelf)
  const active = list.filter((s) => s.active).length
  const cited = list.reduce((n, s) => n + s.citation_count, 0)

  const place = async (id: string, nextDomain: string, nextTopic: string) => {
    const source = lib.sources?.find((s) => s.id === id)
    if (!source || (source.domain === nextDomain && (source.topic ?? '') === nextTopic)) {
      setPicked(null)
      return
    }
    setPlaceError(false)
    try {
      await runtimeLibraryShelf(id, { domain: nextDomain, topic: nextTopic })
      setPicked(null)
      lib.refresh()
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code : null
      setPlaceError(placeErrorKey(code))
    }
  }

  return (
    <div data-testid="v85-lib-shelf-page" data-topic={shelf.topic}>
      <div className="over">{t('library.paneLibrary')} · {shelf.domain}</div>
      <h1 className="ttl">{shelf.topic || shelf.domain}</h1>
      <div className="meta">{t('library.count.sourcesFull', { count: list.length })} · {active === list.length ? t('library.shelf.allActive') : t('library.shelf.someActive', { count: active })} · {t('library.shelf.cited', { count: cited })}</div>
      {atlas.has(shelf.domain) && <div className="libacts"><a className="lnk" data-go={`atlas:${encodeURIComponent(shelf.domain)}`}>{t('library.shelf.onMap')}</a></div>}
      {shelf.topic && <Essence shelf={shelf} count={list.length} ctx={ctx} />}
      {shelf.topic && <TopicRecord shelf={shelf} topicId={domain?.topics.find((row) => row.topic === shelf.topic)?.topic_id ?? null} ctx={ctx} />}
      <section className="sec" data-n="lsrcs">
        <h3>{t('library.shelf.sourcesHeading')}</h3>
        <p className="why">{t('library.reorderHint')}</p>
        {picked && <p className="why" role="status">{t('library.picked')}</p>}
        <ShelfSources shelf={shelf} list={list} picked={picked} onPick={setPicked} onPlace={place} refresh={lib.refresh} onOrderError={setOrderError} />
        {orderError && <p className="lerr" role="alert">{t('library.orderFailed')}</p>}
        {placeError && <p className="lerr" role="alert">{t(placeError)}</p>}
        <Directory tree={lib.tree} current={shelf} picked={picked} onPlace={place} />
      </section>
    </div>
  )
}

function ShelfSources({ shelf, list, picked, onPick, onPlace, refresh, onOrderError }: {
  shelf: Shelf
  list: LibrarySource[]
  picked: string | null
  onPick: (id: string | null) => void
  onPlace: (id: string, domain: string, topic: string) => void
  refresh: () => void
  onOrderError: (failed: boolean) => void
}) {
  const { t } = useTranslation('saiShell')
  const sig = list.map((s) => `${s.id}:${s.title}`).join('\0')
  const draft = useDraftRows(list, sig)
  const rows = draft.rows

  const move = async (from: number, to: number) => {
    const next = moved(rows, from, to)
    if (!next) return
    draft.replace(next)
    onOrderError(false)
    try {
      await runtimeLibraryOrder({ kind: 'sources', domain: shelf.domain, topic: shelf.topic, ids: next.map((s) => s.id) })
    } catch {
      draft.revert()
      onOrderError(true)
      return
    }
    refresh()
  }

  const drag = (from: number, x: number, y: number) => {
    const hit = dropTarget(x, y, 'sources')
    if (!hit) return
    if (hit.kind === 'shelf') {
      const id = rows[from]?.id
      if (id) onPlace(id, hit.domain, hit.topic)
      return
    }
    if (hit.domain === shelf.domain) void move(from, hit.index)
  }

  if (!rows.length) return <p className="lnone">{t('library.shelf.noSources')}</p>
  return (
    <div className="lrows">
      {rows.map((s, i) => (
        <div key={s.id} className={`lrow-line${picked === s.id ? ' is-picked' : ''}`} data-order-index={i} data-order-kind="sources" data-order-domain={shelf.domain}>
          <OrderGrip index={i} count={rows.length} label={t('library.reorder')} testId="v85-source-grip" sourceId={s.id} pressed={picked === s.id}
            onMove={move} onPick={() => onPick(picked === s.id ? null : s.id)} onDrag={drag} />
          <SourceRow s={s} />
        </div>
      ))}
    </div>
  )
}

function Directory({ tree, current, picked, onPlace }: {
  tree: NonNullable<LibraryStore['tree']>
  current: Shelf
  picked: string | null
  onPlace: (id: string, domain: string, topic: string) => void
}) {
  const { t } = useTranslation('saiShell')
  return (
    <nav className="ldir" aria-label={t('library.tree')} data-testid="v85-lib-directory">
      <p className="why">{t('library.directory')}</p>
      {tree.domains.map((item) => (
        <div key={item.domain}>
          <p className="dom">{item.domain}</p>
          {item.topics.map((row) => {
            const here = item.domain === current.domain && row.topic === current.topic
            return (
              <button key={row.topic} type="button" data-testid="v85-drop-topic" data-drop-domain={item.domain} data-drop-topic={row.topic}
                data-go={picked || here ? undefined : `shelf:${shelfKey(item.domain, row.topic)}`}
                disabled={here}
                onClick={() => { if (picked && !here) onPlace(picked, item.domain, row.topic) }}>
                {row.topic}
              </button>
            )
          })}
          <button type="button" data-testid="v85-drop-direct" data-domain={item.domain} data-drop-domain={item.domain} data-drop-topic=""
            onClick={() => { if (picked) onPlace(picked, item.domain, '') }}>
            {t('library.noTopic')}
          </button>
        </div>
      ))}
    </nav>
  )
}

/** A new essence run writes a version and may propose claims, so both reload when its time changes. */
function TopicRecord({ shelf, topicId, ctx }: { shelf: Shelf; topicId: string | null; ctx: LibraryContext }) {
  const { i18n } = useTranslation('saiShell')
  const stamp = ctx.lib.essences.get(shelf.topic)?.at ?? undefined
  const seen = useRef(stamp)
  const { refresh } = ctx.lib
  useEffect(() => {
    // The first claims of a topic give it a topic_id, which only a fresh library tree carries.
    if (stamp === seen.current) return
    seen.current = stamp
    if (!topicId) refresh()
  }, [stamp, topicId, refresh])
  return <>
    <SummaryVersions topic={shelf.topic} language={i18n.language} stamp={stamp} />
    <TopicClaims topicId={topicId} title={(id) => ctx.lib.source(id)?.title ?? id} stamp={stamp} />
  </>
}

type Ess = EssenceResult | null

function Essence({ shelf, count, ctx }: { shelf: Shelf; count: number; ctx: LibraryContext }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib } = ctx
  const saved = lib.essences.get(shelf.topic)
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
    runtimeEssenceSaved({ topic: shelf.topic, language: i18n.language })
      .then((found) => { if (live) setEssence(found) }, () => { if (live) setEssence((prev) => prev ?? null) })
    return () => { live = false }
  }, [shelf.topic, i18n.language])

  const title = (id: string) => lib.source(id)?.title ?? id
  const run = async () => {
    if (!agree) { setNeedAgree(true); return }
    setBusy(true); setError(null); setAsking(false)
    try {
      // Same call and messages as the library panel: the answer follows the screen language.
      const result = await runtimeEssence({ topic: shelf.topic, language: i18n.language })
      setLeft(result.unread ?? [])
      if (!result.ok || !Array.isArray(result.logic) || result.logic.length === 0) { setError(result.error || 'failed'); return }
      const next = { ...result, stale: false }
      setEssence(next)
      lib.setEssence(shelf.topic, next)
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
      <MockBlock as="p" className="why" label="萃取的預估量與費用：萃取還沒有預覽 API">預估 token 與費用：還沒有預覽，這裡先不寫數字。</MockBlock>
      <label className="tg"><input type="checkbox" data-testid="v85-essence-agree" checked={agree} onChange={(e) => { setAgree(e.target.checked); setNeedAgree(false) }} /> {t('library.ess.agree')}</label>
      {needAgree && <p className="lerr" role="alert">{t('library.ess.needAgree')}</p>}
      <div className="opts">
        <button type="button" className="opt pri" data-testid="v85-essence-go" onClick={() => void run()}>{t('library.ess.send')}</button>
        <button type="button" className="opt quiet" onClick={() => { setAsking(false); setAgree(false); setNeedAgree(false) }}>{t('library.cancel')}</button>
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
      {asking ? consent : count > 0 && <div className="opts"><button type="button" className="opt" data-testid="v85-essence-ask" onClick={() => setAsking(true)}>{t('library.ess.extract', { count })}</button></div>}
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
          <button type="button" className="opt" onClick={() => setAsking(true)}>{t('library.ess.again')}</button>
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
              <p>{look && <span className="lev">{t(look.labelKey)}</span>}{sentence.text}</p>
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
      {!stale && !asking && <div className="opts opts--after"><button type="button" className="opt quiet" data-testid="v85-essence-again" onClick={() => setAsking(true)}>{t('library.ess.again')}</button></div>}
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

function SourceScreen({ sourceKey: key, ctx }: { sourceKey: string | null; ctx: LibraryContext }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib } = ctx
  const id = key ? sourceIdOf(key) : null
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
  const { notePage } = lib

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

  if (!id) return <p className="lnone" role="alert">{t('library.src.notFound')}</p>
  if (failed) return <><div className="over">{t('library.paneLibrary')}</div><p className="lnone" role="alert">{t('library.failed')} <button type="button" className="lnk" onClick={() => setRevision((n) => n + 1)}>{t('library.retry')}</button></p></>
  if (!page) return <p className="lnone" role="status">{t('library.src.loading')}</p>

  const shelf = shelfOfSource(lib.tree, page)
  const run = stagedRunId(page.id)
  const revisions = [...(page.revisions ?? [])].reverse()
  const current = page.revisions?.find((r) => r.current)?.revision ?? 1
  const where = page.original.location === 'WEB' ? t('library.src.whereWeb') : page.original.location === 'LOCAL_FILE' ? t('library.localFile') : page.by === 'chat' ? t('library.src.whereChat') : t('library.localFile')
  const day = monthDay(page.imported_at)
  const siblings = lib.sources && page.domain ? onShelf(lib.sources, { domain: page.domain, topic: page.topic ?? '' }).filter((s) => s.id !== page.id) : []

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
      <div className="over">{t('library.paneLibrary')}{shelf && ` · ${shelf.topic || shelf.domain}`}</div>
      {renaming !== null
        ? (
          <form onSubmit={(e) => { e.preventDefault(); void rename() }}>
            <h1 className="ttl"><input className="lrn" data-testid="v85-rename-input" aria-label={t('library.renameLabel')} value={renaming} maxLength={80} autoFocus
              onChange={(e) => setRenaming(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setRenaming(null) } }} /></h1>
            <div className="opts opts--under-title">
              <button type="submit" className="opt pri" data-testid="v85-rename-save" disabled={!renaming.trim()}>{t('library.renameSave')}</button>
              <button type="button" className="opt quiet" onClick={() => setRenaming(null)}>{t('library.cancel')}</button>
            </div>
          </form>
        )
        : (
          <h1 className="ttl">
            {page.title}
            <button type="button" className="lrename" data-testid="v85-rename" aria-label={t('library.rename')} title={t('library.rename')}
              onClick={() => setRenaming(page.title)}>
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M11.5 1.8 14.2 4.5 5.2 13.5H2.5V10.8zM2 14.5h12" /></svg>
            </button>
          </h1>
        )}
      {renameError && <p className="lerr" role="alert">{t('library.renameFailed')}</p>}
      {page.original_title && page.original_title !== page.title && <div className="meta">{t('library.originalTitle', { title: page.original_title })}</div>}
      <div className="meta">
        {kindLabel(t, page.source_kind)} · {where}{day && ` · ${t('library.src.importedOn', { day })}`} · {t('library.versionN', { n: current })} · {t('library.src.citedTimes', { count: page.citation_count })} · {page.active ? t('library.active') : t('library.staged')}
      </div>
      <div className="libacts" data-n="lacts">
        <button type="button" className="opt pri" data-testid="v85-open-original" disabled={!page.original.uri && !page.original.file}
          title={!page.original.uri && !page.original.file ? t('library.src.originalLocal') : undefined} onClick={() => void openOriginal()}>{t('library.openOriginal')}</button>
        <button type="button" className="opt" data-testid="v85-ask" onClick={() => ctx.onAsk({ id: page.id, title: page.title, summary: page.summary })}>{t('library.ask')}</button>
        <button type="button" className="opt" data-testid="v85-refine-open" disabled={refineBusy}
          onClick={() => { setRefineOpen(true); setRefineAgree(false); setRefineError(null) }}>{t('library.src.refine')}</button>
        {refineResult && !refineResult.stale && (
          <button type="button" className="opt" data-testid="v85-open-refined" data-go={`refined:${refineResult.id}`}>{t('library.src.openRefined')}</button>
        )}
      </div>
      {originalFailed && <p className="lerr" role="alert">{t('library.originalFailed')}</p>}
      {refineOpen && refinePreview && (
        <div className="lconsent" data-testid="v85-refine-consent">
          <p>{t('library.src.refineConsent', {
            title: refinePreview.title || page.title,
            provider: refinePreview.provider || '—',
            chain: (refinePreview.chain || []).join(t('library.listSep')) || (refinePreview.model || '—'),
            calls: refinePreview.calls,
          })}</p>
          <label className="tg">
            <input type="checkbox" checked={refineAgree} onChange={(e) => setRefineAgree(e.target.checked)} data-testid="v85-refine-agree" />
            {t('library.src.refineAgree')}
          </label>
          {refineError && <p className="lerr" role="alert">{t(`library.src.refineError.${refineError}`, { defaultValue: t('library.src.refineFailed') })}</p>}
          <div className="opts">
            <button type="button" className="opt pri" data-testid="v85-refine-send" disabled={!refineAgree || refineBusy || !refinePreview.ok}
              onClick={() => {
                if (!id || !refinePreview) return
                setRefineBusy(true); setRefineError(null)
                void runtimeLibraryRefine(id, refinePreview).then((doc) => {
                  setRefineResult(doc); setRefineOpen(false); setRefineBusy(false); lib.refresh()
                }, (err) => {
                  const code = err instanceof RuntimeHttpError ? String(err.code || 'failed') : 'failed'
                  setRefineError(code); setRefineBusy(false)
                })
              }}>{t('library.src.refineSend')}</button>
            <button type="button" className="opt quiet" onClick={() => setRefineOpen(false)} disabled={refineBusy}>{t('library.cancel')}</button>
          </div>
        </div>
      )}
      {refineResult?.stale && <p className="why" role="status">{t('library.src.refineStale')}</p>}
      {refineResult?.partial && <p className="why" role="status">{t('library.src.refinePartial')}</p>}
      {run && !page.active && (
        <section className="sec" data-testid="v85-activate">
          <h3>{page.active ? t('library.src.grow') : t('library.src.activate')}</h3>
          {!page.active && <p className="lnone">{t('library.src.stagedNote')}</p>}
          {consentOpen
            ? <ActivateConsent runIds={[run]} busy={growBusy} growOnly={page.active}
              onConfirm={(grantId) => { if (page.active && !grantId) setConsentOpen(false); else void activate(grantId) }} onCancel={() => setConsentOpen(false)} />
            : <div className="opts"><button type="button" className="opt" data-testid="v85-activate-open" disabled={growBusy} onClick={() => { setGrowNote(null); setConsentOpen(true) }}>
              {page.active ? t('library.src.growFrom') : t('library.src.activateThis')}</button></div>}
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
            {page.concepts.map((c) => <span key={c.id} className="lc ok">{c.title}</span>)}
            {page.candidates.map((c) => <span key={c.id} className="lc pen">{grownLabel(c, t)}</span>)}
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
            : <div className="opts"><button type="button" className="opt" data-testid="v85-activate-open" disabled={growBusy} onClick={() => { setGrowNote(null); setConsentOpen(true) }}>
              {page.active ? t('library.src.growFrom') : t('library.src.activateThis')}</button></div>}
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
              {r.current ? <b>{t('library.versionN', { n: r.revision })}</b> : <a className="lnk" data-go={`src:${sourceKey(r.id)}`}>{t('library.versionN', { n: r.revision })}</a>}
              <span>{monthDay(r.imported_at)}{r.current ? ` · ${t('library.current')}` : ''}</span>
            </li>
          ))}</ol>
          : <ol className="lrev"><li className="cur"><b>{t('library.versionN', { n: 1 })}</b><span>{day}{day && ' · '}{t('library.current')}</span></li></ol>}
        {revisions.length > 1 && <p className="why">{t('library.src.oldKept')}</p>}
        {page.restored_from && <p className="why">{t('library.restored', { n: page.revisions?.find((r) => r.id === page.restored_from)?.revision ?? '?' })}</p>}
        {page.same_bytes_as && <p className="why">{t('library.sameBytes')} <a className="lnk" data-go={`src:${sourceKey(page.same_bytes_as)}`}>{t('library.openSameBytes')}</a></p>}
        {(page.same_content ?? []).length > 0 && (
          <p className="why">{t('library.sameContent')} {page.same_content?.map((c) => <a key={c.id} className="lnk" title={c.path} data-go={`src:${sourceKey(c.id)}`}>{c.path || c.title} </a>)}</p>
        )}
      </section>
      <section className="sec" data-n="lcite">
        <h3>{t('library.src.citedBy', { count: page.citation_count })}</h3>
        {page.citation_count > 0
          ? <MockBlock as="p" className="lnone" label="引用過它的回答列表：runtime 只給次數">回答的列表還沒接上，這裡只有次數。</MockBlock>
          : <p className="lnone">{t('library.citedEmpty')}</p>}
      </section>
      <section className="sec" data-n="lalias">
        <h3>{t('library.aliases')}</h3>
        <div className="lchips">
          {(page.aliases ?? []).map((a) => <span key={a} className="lc">{a}</span>)}
          {aliasing
            ? <form onSubmit={(e) => { e.preventDefault(); void addAlias() }}>
              <input className="lal" data-testid="v85-alias-input" aria-label={t('library.aliases')} placeholder={t('library.src.aliasPlaceholder')} value={alias} autoFocus
                onChange={(e) => setAlias(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setAliasing(false) } }} />
            </form>
            : <button type="button" className="lc add" data-testid="v85-alias-add" onClick={() => setAliasing(true)}>{t('library.src.addAlias')}</button>}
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

function RefinedScreen({ refinedId }: { refinedId: string | null }) {
  const { t } = useTranslation('saiShell')
  const [doc, setDoc] = useState<RefinedDocument | null>(null)
  const [failed, setFailed] = useState(false)
  const [openRef, setOpenRef] = useState<number | null>(null)

  useEffect(() => {
    if (!refinedId) return
    let live = true
    setFailed(false)
    runtimeLibraryRefined(refinedId).then((next) => { if (live) setDoc(next) }, () => { if (live) setFailed(true) })
    return () => { live = false }
  }, [refinedId])

  if (!refinedId) return <p className="lnone" role="alert">{t('library.src.refinedNotFound')}</p>
  if (failed) return <p className="lnone" role="alert">{t('library.failed')}</p>
  if (!doc) return <p className="lnone" role="status">{t('library.src.refinedLoading')}</p>

  const sourceId = doc.sources?.[0]?.id || doc.source_id || ''
  const paras = doc.body?.paragraphs ?? []
  const refs = doc.references ?? []
  const omitted = doc.omitted ?? []

  return (
    <div data-testid="v85-refined-page" data-refined-id={doc.id}>
      <div className="over">{t('library.paneLibrary')} · {t('library.crumb.refined')}</div>
      <h1 className="ttl">{t('library.src.refinedTitle')}</h1>
      <div className="meta">
        {doc.provider}{doc.model ? ` · ${doc.model}` : ''}{doc.at ? ` · ${monthDay(doc.at)}` : ''}
        {doc.stale ? ` · ${t('library.src.refineStale')}` : ''}
        {doc.partial ? ` · ${t('library.src.refinePartial')}` : ''}
      </div>
      <div className="libacts">
        {sourceId && (
          <button type="button" className="opt pri" data-testid="v85-refined-see-original" data-go={`src:${sourceKey(sourceId)}`}>
            {t('library.src.seeOriginal')}
          </button>
        )}
      </div>
      <section className="sec" data-testid="v85-refined-body">
        <h3>{t('library.src.refinedBody')}</h3>
        {paras.map((p, i) => (
          <p key={i} className={p.label === 'INSUFFICIENT' ? 'ess insuf' : 'ess'}>
            {p.text.split(/(\[\d+\])/g).map((part, j) => {
              const m = /^\[(\d+)\]$/.exec(part)
              if (!m) return <span key={j}>{part}</span>
              const n = Number(m[1])
              return (
                <button key={j} type="button" className="lnk" data-testid={`v85-cite-${n}`}
                  onClick={() => setOpenRef(n)}>{part}</button>
              )
            })}
            {p.label === 'INSUFFICIENT' && <em> {t('library.src.insufficient')}</em>}
          </p>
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

const MOCK_INTAKE: { id: string; title: string; kind: string; sug: ReactNode; why: string; k: 'k' | 'you' | 'bad' }[] = [
  { id: 'a11y', title: '可及性設計指引.pdf', kind: '論文 · 42 頁', sug: <>建議放在 <b>2.3 動態</b></>, why: '和「減少動態」的筆記講同一件事。', k: 'k' },
  { id: 'motion', title: 'Material motion 筆記.md', kind: '筆記', sug: <>建議放在 <b>2.3 動態</b></>, why: '整份在講動畫時長和緩動。', k: 'k' },
  { id: 'health', title: '年度體檢報告.pdf', kind: '檔案', sug: <>建議放到 <b>「你」那一側 · 健康</b>，不上書架</>, why: '第一人稱，而且有你的個人數據。', k: 'you' },
  { id: 'scan', title: '掃描_報名表.pdf', kind: '檔案', sug: '讀不到：掃描檔，需要 OCR', why: '原件留在原處，我沒有複製。', k: 'bad' },
]

function IntakeScreen({ ctx }: { ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib } = ctx
  const [picks, setPicks] = useState<Record<string, 'ok' | 'alt' | null>>({})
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
            : <div className="opts"><button type="button" className="opt" onClick={() => setAsking(true)}>{t('library.intake.again')}</button></div>}
        </div>
      )}
      <MockBlock className="v84r-mockblock" label="架位建議、分流到「你」那一側、讀不到的原因：runtime 還沒有" testId="v85-intake-mock">
        <h3 className="sh">放到哪裡</h3>
        <div className="libstats"><span>可讀 <b>3</b> 份</span><span>附圖 <b>1</b></span><span>讀不到 <b>1</b></span><span>只在這台電腦上讀</span></div>
        {MOCK_INTAKE.map((row) => {
          const v = picks[row.id]
          return (
            <div key={row.id} className={`irow k-${row.k}${v ? ' done' : ''}`} data-n={`i_${row.id}`}>
              <div className="it"><b>{row.title}</b><small>{row.kind}</small></div>
              <div className="isug"><p>{row.sug}</p><small>{row.why}</small></div>
              {row.k === 'bad'
                ? <span className="lst stg">讀不到</span>
                : <div className="opts">
                  <button type="button" className={`opt${v === 'ok' ? ' pri' : ''}`} onClick={() => setPicks((p) => ({ ...p, [row.id]: p[row.id] === 'ok' ? null : 'ok' }))}>照建議</button>
                  <button type="button" className={`opt quiet${v === 'alt' ? ' pri' : ''}`} onClick={() => setPicks((p) => ({ ...p, [row.id]: p[row.id] === 'alt' ? null : 'alt' }))}>{row.k === 'you' ? '當成知識' : '換個地方'}</button>
                </div>}
            </div>
          )
        })}
      </MockBlock>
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
  // The latest job comes back when the page opens (for example after a reload).
  useEffect(() => {
    let gone = false
    runtimeLibraryJobs()
      .then((jobs) => { if (!gone && jobs[0] && (jobActive(jobs[0]) || jobRetryable(jobs[0]) || jobNeedsNewRun(jobs[0]))) setJob(jobs[0]) })
      .catch(() => undefined)
    return () => { gone = true }
  }, [])
  const needsNewRun = jobNeedsNewRun(job)
  useEffect(() => { if (needsNewRun) void loadPreview() }, [needsNewRun, loadPreview])
  // Follow a moving job; when it finishes, show its suggestions.
  useEffect(() => {
    if (!job || !jobActive(job)) return
    const id = window.setTimeout(() => {
      runtimeLibraryJob(job.id).then(async (next) => {
        setJob(next)
        if (next.state === 'SUCCEEDED') {
          const rows = await runtimeLibraryProposals()
          setProposals(rows)
          setBlocked({})
          if (rows.length === 0) setNote('none')
        }
      }).catch(() => setNote('failed'))
    }, 800)
    return () => window.clearTimeout(id)
  }, [job, setProposals])

  const consentMismatch = async (err: unknown) => {
    if (err instanceof RuntimeHttpError && err.code === 'consent_mismatch') { setNote('changed'); await loadPreview() } else setNote('failed')
  }
  const reorganize = async () => {
    if (!consent || !preview) { setNote('consent'); return }
    setBusy(true); setNote(null)
    try { const grant = await runtimeLibraryGrant(preview); setJob(await runtimeLibraryJobStart(grant.id)) } catch (err) { await consentMismatch(err) } finally { setBusy(false) }
  }
  const retry = async () => {
    if (!job || !consent || !preview) { setNote('consent'); return }
    setBusy(true)
    try { const grant = await runtimeLibraryGrant(preview); setJob(await runtimeLibraryJobRetry(job.id, grant.id)) } catch (err) { await consentMismatch(err) } finally { setBusy(false) }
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
  const phase = job && jobActive(job) ? jobPhase(job) : null
  const start = (
    <div className="lconsent" data-testid="v85-reorg-consent">
      <small>{t('library.consentLeaves')}</small>
      <h4>{t('library.rp.askTitle')}</h4>
      {preview === null && note !== 'failed' && <p>{t('library.rp.checking')}</p>}
      {preview && preview.count === 0 && <p>{t('library.reorgNone')}</p>}
      {disclosure && <p data-testid="v85-reorg-disclosure" data-provider={preview?.provider ?? ''} data-count={preview?.count ?? 0}>{disclosure}</p>}
      <label className="tg"><input type="checkbox" data-testid="v85-reorg-agree" checked={consent} disabled={!preview?.provider || !preview.count}
        onChange={(e) => { setConsent(e.target.checked); setNote(null) }} /> {t('library.reorgConsent')}</label>
      {preview && preview.count > 0 && !job && <p className="why">{t('library.job.grantNote')}</p>}
      <div className="opts">
        <button type="button" className="opt pri" data-testid="v85-reorg-go" disabled={busy || jobActive(job) || !consent || !preview?.provider || !preview.count}
          onClick={() => void reorganize()}>{busy ? t('library.reorgRunning') : needsNewRun ? t('library.job.newRun') : t('library.reorgStart')}</button>
      </div>
    </div>
  )

  return (
    <div data-testid="v85-lib-reorg">
      <div className="dateline">{t('library.paneLibrary')} · {t('library.crumb.reorg')}</div>
      <h1 className="greet">{t('library.rp.title')}</h1>
      <p className="sub">{proposals.length ? t('library.rp.subPending') : decided.length ? t('library.rp.subDecided') : t('library.rp.subNone')}</p>
      {job && (
        <div className="ljob" data-n="ljob" data-testid="v85-reorg-job" data-state={job.state} data-reason={job.reason ?? ''}>
          {JOB_PHASES.map((name, i) => {
            const status = job.phases?.[name]?.status
            const cls = status === 'SUCCEEDED' ? 'done' : name === phase ? 'run' : 'wait'
            return <span key={name} className="lphase">{i > 0 && <b />}<span className={`ph ${cls}`}><i />{t(`library.job.phase.${name}`)}</span></span>
          })}
          <em>{t(`library.job.state.${job.state}`)}{job.provider_call?.status === 'answered' && job.provider_call.model ? ` · ${[job.provider_call.provider, job.provider_call.model].join(' · ')}` : ''}</em>
        </div>
      )}
      {job && !jobActive(job) && job.state !== 'SUCCEEDED' && (
        <p className={job.state === 'CANCELLED' ? 'why' : 'lerr'} data-testid="v85-reorg-job-reason">
          {jobReasonKey(job) === 'provider_error'
            ? t('library.job.providerError', {
              engine: [job.provider_call?.provider, job.provider_call?.model].filter(Boolean).join(' · '),
              detail: t(`library.job.errorCode.${providerErrorKey(job.phases?.provider_call?.error ?? null)}`),
              code: job.phases?.provider_call?.error || '—',
            })
            : t(`library.job.reason.${jobReasonKey(job)}`)}
        </p>
      )}
      {job && (jobActive(job) || jobRetryable(job)) && (
        <div className="opts opts--before">
          {jobActive(job) && <button type="button" className="opt" onClick={() => void cancel()}>{t('library.job.cancel')}</button>}
          {jobRetryable(job) && <button type="button" className="opt" disabled={busy || !consent} onClick={() => void retry()}>{t('library.job.retry')}</button>}
        </div>
      )}
      {job?.state === 'SUCCEEDED' && (job.result?.counts?.region_full ?? 0) > 0 && (
        <p className="lerr">{t('library.reorgOverLimit', { count: job.result?.counts?.region_full })}</p>
      )}
      {job && disclosure && <details className="lsent2"><summary>{t('library.rp.sent')}</summary><p>{disclosure} {t('library.job.grantNote')}</p></details>}
      {note === 'failed' && <p className="lerr" role="alert">{t('library.reorgFailed')}</p>}
      {note === 'consent' && <p className="lerr" role="alert">{t('library.reorgConsentNeeded')}</p>}
      {note === 'changed' && <p className="lerr" role="alert">{t('library.reorgChanged')}</p>}
      {note === 'nomodel' && <p className="lerr" role="alert">{t('library.reorgNoModel')}</p>}
      {note === 'none' && <p className="why">{t('library.reorgNone')}</p>}
      {proposals.length === 0 || needsNewRun || jobRetryable(job)
        ? start
        : <details className="lsent2"><summary>{t('library.rp.again')}</summary>{start}</details>}
      {(proposals.length > 0 || decided.length > 0) && <h3 className="sh">{t('library.rp.heading', { count: proposals.length })}</h3>}
      {proposals.map((p) => <Proposal key={p.id} p={p} blocked={blocked[p.id]} onDecide={(v) => void decide(p, v)} />)}
      {decided.map(({ p, v }) => <Proposal key={p.id} p={p} done={v} />)}
      {proposals.length > 1 && <div className="opts opts--after"><button type="button" className="opt" data-testid="v85-reorg-accept-all" disabled={busy} onClick={() => void acceptAll()}>{t('library.reorgAcceptAll')}</button></div>}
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
        ? <span className={`lst${done === 'accept' ? ' on' : ''}`}>{done === 'accept' ? t('library.rp.accepted') : t('library.rp.skipped')}</span>
        : <div className="opts">
          <button type="button" className="opt pri" data-testid="v85-proposal-accept" disabled={Boolean(blocked)} onClick={() => onDecide?.('accept')}>{t('library.reorgAccept')}</button>
          <button type="button" className="opt quiet" data-testid="v85-proposal-skip" onClick={() => onDecide?.('reject')}>{t('library.reorgSkip')}</button>
        </div>}
    </div>
  )
}
