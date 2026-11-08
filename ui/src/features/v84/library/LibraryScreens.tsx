import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { Select } from '../../../components/Listbox'
import {
  RuntimeHttpError, runtimeActivateStaged, runtimeEssence, runtimeEssenceSaved, runtimeLibraryAcceptAll, runtimeLibraryAlias,
  runtimeLibraryDecide, runtimeLibraryGrant, runtimeLibraryJob, runtimeLibraryJobCancel, runtimeLibraryJobRetry, runtimeLibraryJobs,
  runtimeLibraryJobStart, runtimeLibraryOriginal, runtimeLibraryProposals, runtimeLibraryRename, runtimeLibraryReorgPreview,
  runtimeLibraryShelf, runtimeLibrarySource, runtimeLibrarySources, type EssenceResult, type LibrarySearchMeta, type ReorgPreview,
} from '../../../lib/runtimeApi'
import { ActivateConsent } from '../../sai-home/collection/ActivateConsent'
import {
  JOB_PHASES, grownLabel, jobActive, jobNeedsNewRun, jobPhase, jobReasonKey, jobRetryable, proposalChanges, providerErrorKey,
  quoteLocator, reasonKey, searchQuery, shelfDomains, shelfMove, shelfTopics,
  type LibraryJob, type LibraryPage, type LibraryProposal, type LibrarySource,
} from '../../sai-home/knowledge/library/model'
import {
  ESSENCE_TAG, EVIDENCE, catalog, codeLabel, essenceState, findShelf, monthDay, needs, onShelf, recent, searchLine,
  shelfOfSource, sourceIdOf, sourceKey, stagedRunId, totals, type LibraryRoute, type Shelf, type Spine,
} from './model'
import type { LibraryStore } from './useLibraryData'
import { MockBlock } from '../mock'
import { SummaryVersions, TopicClaims } from './TopicReview'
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

const MOVE_ERRORS = ['name_too_long', 'no_free_domain_code', 'no_free_topic_code']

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
    : route.view === 'intake' ? <IntakeScreen ctx={ctx} />
    : route.view === 'reorg' ? <ReorgScreen ctx={ctx} />
    : <HomeScreen ctx={ctx} domain={route.domain} />
  return createPortal(screen, host)
}

function Loading({ failed, onRetry }: { failed: boolean; onRetry: () => void }) {
  const { t } = useTranslation('saiShell')
  return failed
    ? <p className="lnone" role="alert">{t('library.failed')} <button type="button" className="lnk" onClick={onRetry}>{t('library.retry')}</button></p>
    : <p className="lnone" role="status">正在讀取圖書館⋯</p>
}

function SourceRow({ s }: { s: LibrarySource }) {
  const { t } = useTranslation('saiShell')
  const day = monthDay(s.imported_at)
  return (
    <button type="button" className="lrow" data-go={`src:${sourceKey(s.id)}`} data-testid="v85-source-row" data-source-id={s.id}>
      {s.code && <span className="code">{s.code}</span>}
      <span className="lt"><b>{s.title}</b><small>{kindLabel(t, s.source_kind)}{day && ` · ${day} 匯入`}{s.citation_count > 0 && ` · 被引用 ${s.citation_count} 次`}</small></span>
      <span className={`lst ${s.active ? 'on' : 'stg'}`}>{s.active ? '已啟用' : '尚未啟用'}</span>
    </button>
  )
}

function Spines({ list }: { list: Spine[] }) {
  return <span className="spines" aria-hidden="true">{list.map((s, i) => <i key={i} className={s.active ? '' : 'stg'} style={{ height: `${s.h}px` }} />)}</span>
}

function EssenceTag({ essence }: { essence: EssenceResult | null | undefined }) {
  if (essence === undefined) return <span className="etag none" aria-hidden="true">…</span>
  const [label, tone] = ESSENCE_TAG[essenceState(essence)]
  return <span className={`etag ${tone}`}>{label}</span>
}

/* ───────── 圖書館首頁 ───────── */

function HomeScreen({ ctx, domain }: { ctx: LibraryContext; domain: string | null }) {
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
  })

  return (
    <div ref={root} data-testid="v85-lib-home">
      <Header />
      <div className="libstats" data-testid="v85-lib-stats">
        <span><b>{all.sources}</b> 份來源</span><span><b>{all.domains}</b> 個領域</span><span><b>{all.shelves}</b> 個主題</span>
        <span><b>{all.cited.toLocaleString('zh-TW')}</b> 次被回答引用</span>
      </div>
      <div className="libsearch" data-n="libsearch">
        <svg className="i" viewBox="0 0 16 16"><circle cx="7" cy="7" r="4.5" /><path d="M10.5 10.5 14 14" /></svg>
        <input id="libq" data-testid="v85-lib-search" placeholder="搜尋標題與全文…" aria-label="搜尋標題與全文" autoComplete="off" value={query}
          onChange={(e) => setQuery(e.target.value)} />
      </div>
      {q && hits !== null && (
        <div className="lres" data-testid="v85-lib-results">
          {hits === 'failed'
            ? <p className="lnone" role="alert">搜尋沒有完成。請確認 Sai 已啟動。</p>
            : <>
              <p className="meta" data-testid="v85-lib-search-meta" data-fallback={hits.search?.fallback ?? ''}>{searchLine(hits.sources.length, hits.search)}</p>
              {hits.sources.length
                ? <div className="lrows">{hits.sources.slice(0, 8).map((s) => <SourceRow key={s.id} s={s} />)}</div>
                : <p className="lnone">沒有符合的來源。試試別的字，或用全文裡的一句話。</p>}
            </>}
        </div>
      )}
      <h3 className="sh">需要你</h3>
      <div className="libneed" data-n="libneed" data-testid="v85-lib-need">
        {need.length
          ? need.map((n) => <div key={n.go + n.text} className={`pin c-${n.tone}`} data-go={n.go}><p>{n.text}</p></div>)
          : <p className="lnone">現在沒有需要你決定的事。</p>}
      </div>
      <RetrievalConsent />
      <h3 className="sh" data-n="lshelves">書架</h3>
      {rows.length === 0 && <p className="lnone">架上還沒有來源。到首頁，用輸入框旁的「檔案」或「資料夾」加入來源。</p>}
      {rows.map((d) => (
        <section key={d.key} className="ldom" data-dom={d.key} data-testid="v85-lib-domain">
          <div className="ldh">
            <span className="code">{d.code ?? '—'}</span><b>{d.domain}</b><span className="n">{d.count} 份</span>
            {atlas.has(d.domain) && <a className="lnk" data-go={`atlas:${encodeURIComponent(d.domain)}`}>在星圖上 →</a>}
          </div>
          {d.shelves.map((s) => (
            <button key={s.key} type="button" className="ltop" data-go={`shelf:${s.key}`} data-testid="v85-lib-shelf" data-topic={s.topic}>
              <span className="code">{s.code ?? ''}</span><span className="nm">{s.topic || d.domain}</span>
              <Spines list={s.spines} /><EssenceTag essence={lib.essences.get(s.topic)} /><span className="cnt">{s.count} 份</span>
            </button>
          ))}
          {d.direct.map((x) => (
            <button key={x.id} type="button" className="ltop" data-go={`src:${sourceKey(x.id)}`}>
              <span className="code">{x.code ?? ''}</span><span className="nm">{x.title}</span><span /><span /><span className="cnt">來源 →</span>
            </button>
          ))}
        </section>
      ))}
      <h3 className="sh">最近加入</h3>
      <div className="lrows">{recent(sources).map((s) => <SourceRow key={s.id} s={s} />)}</div>
    </div>
  )
}

function Header() {
  return <>
    <div className="dateline">圖書館</div>
    <h1 className="greet">你的原件，都在這裡。</h1>
    <p className="sub">我讀過、整理過，但從不改動原件。書架照「領域 › 主題」排，每個位置有固定的編號。</p>
  </>
}

/* ───────── 書架 ───────── */

function ShelfScreen({ shelfKey, ctx }: { shelfKey: string | null; ctx: LibraryContext }) {
  const { lib, atlas } = ctx
  if (!lib.tree || !lib.sources) return <Loading failed={lib.failed} onRetry={lib.refresh} />
  const shelf = findShelf(lib.tree, shelfKey)
  if (!shelf) return <><div className="over">圖書館</div><p className="lnone" role="alert">找不到這個書架。它可能已經改名或移走了。</p><a className="lnk" data-go="doc:lib">回圖書館 →</a></>
  const domain = lib.tree.domains.find((d) => d.domain === shelf.domain)
  const list = onShelf(lib.sources, shelf)
  const active = list.filter((s) => s.active).length
  const cited = list.reduce((n, s) => n + s.citation_count, 0)
  return (
    <div data-testid="v85-lib-shelf-page" data-topic={shelf.topic}>
      <div className="over">圖書館 · {codeLabel(domain?.code, shelf.domain)}</div>
      <h1 className="ttl">{shelf.code && <span className="tcode">{shelf.code}</span>}{shelf.topic || shelf.domain}</h1>
      <div className="meta">{list.length} 份來源 · {active === list.length ? '全部已啟用' : `${active} 份已啟用`} · 被回答引用 {cited} 次</div>
      {atlas.has(shelf.domain) && <div className="libacts"><a className="lnk" data-go={`atlas:${encodeURIComponent(shelf.domain)}`}>在星圖上看「你的理解」 →</a></div>}
      {shelf.topic && <Essence shelf={shelf} count={list.length} ctx={ctx} />}
      {shelf.topic && <TopicRecord shelf={shelf} topicId={domain?.topics.find((t) => t.topic === shelf.topic)?.topic_id ?? null} ctx={ctx} />}
      <section className="sec" data-n="lsrcs">
        <h3>這個書架上的來源</h3>
        {list.length ? <div className="lrows">{list.map((s) => <SourceRow key={s.id} s={s} />)}</div> : <p className="lnone">這個書架上沒有來源。</p>}
      </section>
    </div>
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
      <small>要送出這台電腦</small>
      <p>Sai 會把這個書架 {count} 份來源的內容，送給你目前使用的模型服務。只用在這一次萃取，不會改用其他服務。</p>
      <MockBlock as="p" className="why" label="萃取的預估量與費用：萃取還沒有預覽 API">預估 token 與費用：還沒有預覽，這裡先不寫數字。</MockBlock>
      <label className="tg"><input type="checkbox" data-testid="v85-essence-agree" checked={agree} onChange={(e) => { setAgree(e.target.checked); setNeedAgree(false) }} /> 我同意把上面寫的內容送給模型</label>
      {needAgree && <p className="lerr" role="alert">要先勾選同意，我才會送出。</p>}
      <div className="opts">
        <button type="button" className="opt pri" data-testid="v85-essence-go" onClick={() => void run()}>送出並萃取</button>
        <button type="button" className="opt quiet" onClick={() => { setAsking(false); setAgree(false); setNeedAgree(false) }}>取消</button>
      </div>
    </div>
  )
  const err = error && <p className="lerr" data-testid="v85-essence-error" data-error={error} role="alert">{t([`library.essenceError.${error}`, 'library.essenceFailed'])}</p>
  const has = essence && essence.logic?.length > 0

  if (busy) return <section className="sec" data-n="less"><h3>精華</h3><p className="lnone" role="status">{t('library.essenceRunning')}</p></section>
  if (essence === undefined) return <section className="sec" data-n="less"><h3>精華</h3><p className="lnone" role="status">正在讀取精華⋯</p></section>
  if (!has) return (
    <section className="sec" data-n="less" data-testid="v85-essence">
      <h3>精華</h3>
      <p className="lnone">這個書架還沒萃取精華。萃取之後，每一句都會標出依據。</p>
      {err}
      {asking ? consent : count > 0 && <div className="opts"><button type="button" className="opt" data-testid="v85-essence-ask" onClick={() => setAsking(true)}>萃取精華（{count} 份）</button></div>}
    </section>
  )
  const stale = Boolean(essence.stale)
  const at = monthDay(essence.at)
  return (
    <section className="sec" data-n="less" data-testid="v85-essence">
      <h3>精華{at && ` · 萃取於 ${at}`}</h3>
      {essence.question && <p className="why">{t('library.essenceQuestion', { question: essence.question })}</p>}
      {stale && !asking && (
        <div className="lstale" data-testid="v85-essence-stale">
          <p>這個書架的來源在萃取之後變了，所以這份精華可能過時。</p>
          <button type="button" className="opt" onClick={() => setAsking(true)}>重新萃取</button>
        </div>
      )}
      {asking && consent}
      {err}
      {essence.summary && <p className={`ess${stale ? ' dim' : ''}`}>{essence.summary}</p>}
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
              <p>{look && <span className="lev">{look.label}</span>}{sentence.text}</p>
              {sentence.source_ids.length > 0 && <span className="lsrc">{sentence.source_ids.map(title).join(' · ')}</span>}
              <div className="lwhy">
                <small>依據</small>
                {ev && ev.checks.length > 0
                  ? ev.checks.map((check, j) => (
                    <blockquote key={`${check.source_id}:${j}`}>
                      <b>{title(check.source_id)}{quoteLocator(check, t) && ` · ${quoteLocator(check, t)}`}</b>
                      {check.quote ? `「${check.quote}」` : ''}
                      {/* An inference needs no quote, so a missing one is not shown as a failure. */}
                      {!check.ok && ev.label !== 'INFERRED' && <em>{t(`library.evidence.reason.${reasonKey(check.reason)}`)}</em>}
                    </blockquote>
                  ))
                  : <p>{ev ? '沒有引文。' : '這份精華沒有逐句的依據；重新萃取後才會有。'}</p>}
                {look && <em>{look.hint}</em>}
              </div>
            </div>
          )
        })}
      </div>
      {(essence.conflicts ?? []).map((c, i) => (
        <div key={`${i}:${c.about}`} className="lconf" data-n={i === 0 ? 'lconf' : undefined} data-testid="v85-essence-conflict" data-status={c.status}>
          <h4><i />{c.status === 'CONFLICTED' ? '來源之間的矛盾' : '可能矛盾，待確認'}：{c.about}</h4>
          {c.sides.map((side, j) => (
            <div key={`${side.source_id}:${j}`} className="lside">
              <b>{title(side.source_id)} · {side.position}</b>
              {side.quote && <blockquote>「{side.quote}」</blockquote>}
              {!side.ok && <p className="why">{t(`library.evidence.reason.${reasonKey(side.reason)}`)}</p>}
            </div>
          ))}
          <p className="why">{c.status === 'CONFLICTED' ? '雙方的引文都在各自的來源裡找得到。我不替你選邊，等你看過再決定。' : `${t('library.evidence.hintUNCONFIRMED')}我不替你選邊。`}</p>
        </div>
      ))}
      {!stale && !asking && <div className="opts" style={{ marginTop: 14 }}><button type="button" className="opt quiet" data-testid="v85-essence-again" onClick={() => setAsking(true)}>重新萃取</button></div>}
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
  const [moving, setMoving] = useState(false)
  const [moveDomain, setMoveDomain] = useState('')
  const [moveTopic, setMoveTopic] = useState('')
  const [moveBusy, setMoveBusy] = useState(false)
  const [moveError, setMoveError] = useState<string | false>(false)
  const [aliasing, setAliasing] = useState(false)
  const [alias, setAlias] = useState('')
  const [aliasError, setAliasError] = useState(false)
  const [originalFailed, setOriginalFailed] = useState(false)
  const [consentOpen, setConsentOpen] = useState(false)
  const [growBusy, setGrowBusy] = useState(false)
  const [growNote, setGrowNote] = useState<{ kind: 'done' | 'none' | 'failed' | 'activated'; reason?: string } | null>(null)
  const { notePage } = lib

  useEffect(() => {
    if (!id) return
    let live = true
    setFailed(false)
    runtimeLibrarySource(id).then((next) => {
      if (!live) return
      setPage(next)
      notePage(next)
      setMoveDomain(next.domain ?? '')
      setMoveTopic(next.topic ?? '')
    }, () => { if (live) { setPage(null); setFailed(true) } })
    // The narrative summary from an essence of this one source, when there is one.
    runtimeEssenceSaved({ source_ids: [id], language: i18n.language })
      .then((found) => { if (live) setSummary(found?.summary || null) }, () => undefined)
    return () => { live = false }
  }, [id, revision, i18n.language, notePage])

  const reload = useCallback(() => { setRevision((n) => n + 1); lib.refresh() }, [lib])

  if (!id) return <p className="lnone" role="alert">找不到這份來源。</p>
  if (failed) return <><div className="over">圖書館</div><p className="lnone" role="alert">{t('library.failed')} <button type="button" className="lnk" onClick={() => setRevision((n) => n + 1)}>{t('library.retry')}</button></p></>
  if (!page) return <p className="lnone" role="status">正在讀取來源⋯</p>

  const shelf = shelfOfSource(lib.tree, page)
  const run = stagedRunId(page.id)
  const revisions = [...(page.revisions ?? [])].reverse()
  const current = page.revisions?.find((r) => r.current)?.revision ?? 1
  const where = page.original.location === 'WEB' ? '網路上' : page.original.location === 'LOCAL_FILE' ? '在這台電腦上' : page.by === 'chat' ? 'Sai 記下的對話' : '在這台電腦上'
  const day = monthDay(page.imported_at)
  const siblings = lib.sources && page.domain ? onShelf(lib.sources, { domain: page.domain, topic: page.topic ?? '' }).filter((s) => s.id !== page.id) : []
  const domains = lib.tree ? shelfDomains(lib.tree) : []
  const domainOptions = page.domain && !domains.includes(page.domain) ? [page.domain, ...domains] : domains
  const topics = lib.tree ? shelfTopics(lib.tree, moveDomain) : []
  const topicOptions = page.topic && moveDomain === page.domain && !topics.includes(page.topic) ? [page.topic, ...topics] : topics
  const choice = shelfMove(page, { domain: moveDomain, topic: moveTopic })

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
  const move = async () => {
    if (!choice || moveBusy) return
    setMoveBusy(true); setMoveError(false)
    try { await runtimeLibraryShelf(page.id, choice); setMoving(false); reload() } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code : null
      setMoveError(code && MOVE_ERRORS.includes(code) ? code : 'failed')
    } finally { setMoveBusy(false) }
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
      <div className="over">圖書館{shelf && ` · ${codeLabel(shelf.code, shelf.topic || shelf.domain)}`}{page.code && ` · ${page.code}`}</div>
      {renaming !== null
        ? (
          <form onSubmit={(e) => { e.preventDefault(); void rename() }}>
            <h1 className="ttl"><input className="lrn" data-testid="v85-rename-input" aria-label={t('library.renameLabel')} value={renaming} maxLength={80} autoFocus
              onChange={(e) => setRenaming(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setRenaming(null) } }} /></h1>
            <div className="opts" style={{ margin: '-4px 0 12px' }}>
              <button type="submit" className="opt pri" data-testid="v85-rename-save" disabled={!renaming.trim()}>儲存</button>
              <button type="button" className="opt quiet" onClick={() => setRenaming(null)}>取消</button>
            </div>
          </form>
        )
        : <h1 className="ttl">{page.title}</h1>}
      {renameError && <p className="lerr" role="alert">{t('library.renameFailed')}</p>}
      {page.original_title && page.original_title !== page.title && <div className="meta">原名：{page.original_title}</div>}
      <div className="meta">
        {kindLabel(t, page.source_kind)} · {where}{day && ` · ${day} 匯入`} · 第 {current} 版 · 被引用 {page.citation_count} 次 · {page.active ? '已啟用' : '尚未啟用'}
      </div>
      <div className="libacts" data-n="lacts">
        <button type="button" className="opt pri" data-testid="v85-open-original" disabled={!page.original.uri && !page.original.file}
          title={!page.original.uri && !page.original.file ? '原件只在這台電腦上，這裡打不開。' : undefined} onClick={() => void openOriginal()}>開啟原件</button>
        <button type="button" className="opt" data-testid="v85-ask" onClick={() => ctx.onAsk({ id: page.id, title: page.title, summary: page.summary })}>問這份</button>
        <button type="button" className="opt" data-testid="v85-move" aria-expanded={moving} onClick={() => setMoving((v) => !v)}>移到…</button>
        <button type="button" className="opt quiet" data-testid="v85-rename" onClick={() => setRenaming(page.title)}>改名稱</button>
      </div>
      {originalFailed && <p className="lerr" role="alert">{t('library.originalFailed')}</p>}
      {moving && (
        <div className="lmove" data-testid="v85-move-form">
          <label>領域<Select testId="v85-move-domain" label={t('library.domain')} value={moveDomain} options={domainOptions.map((n) => ({ value: n, label: n }))}
            onChange={(name) => { setMoveDomain(name); const list = lib.tree ? shelfTopics(lib.tree, name) : []; setMoveTopic((prev) => (prev === '' || list.includes(prev) ? prev : list[0] ?? '')) }} /></label>
          <label>主題<Select testId="v85-move-topic" label={t('library.topic')} value={moveTopic}
            options={[{ value: '', label: t('library.noTopic') }, ...topicOptions.map((n) => ({ value: n, label: n }))]} onChange={setMoveTopic} /></label>
          <div className="opts">
            <button type="button" className="opt pri" data-testid="v85-move-go" disabled={!choice || moveBusy} onClick={() => void move()}>移到這裡</button>
            <button type="button" className="opt quiet" onClick={() => setMoving(false)}>取消</button>
          </div>
          <p className="why">移架只改位置，原件不動；這份的編號會換成新架位的編號。</p>
          {moveError && <p className="lerr" role="alert">{t(moveError === 'failed' ? 'library.moveFailed' : moveError === 'name_too_long' ? 'library.moveTooLong' : `library.noCode.${moveError}`)}</p>}
        </div>
      )}
      {run && !page.active && (
        <section className="sec" data-testid="v85-activate">
          <h3>{page.active ? '長出知識' : '啟用'}</h3>
          {!page.active && <p className="lnone">這份已經暫存，但我還不會在回答裡用它。啟用之後才會用。</p>}
          {consentOpen
            ? <ActivateConsent runIds={[run]} busy={growBusy} growOnly={page.active}
              onConfirm={(grantId) => { if (page.active && !grantId) setConsentOpen(false); else void activate(grantId) }} onCancel={() => setConsentOpen(false)} />
            : <div className="opts"><button type="button" className="opt" data-testid="v85-activate-open" disabled={growBusy} onClick={() => { setGrowNote(null); setConsentOpen(true) }}>
              {page.active ? '從這份長出知識…' : '啟用這份…'}</button></div>}
          {growNote?.kind === 'activated' && <p className="why" role="status">啟用了，沒有長出知識。之後可以在這裡再決定。</p>}
          {growNote?.kind === 'done' && <p className="why" role="status">{t('growthConsent.grown')}</p>}
          {growNote?.kind === 'none' && <p className="why" role="status">{t('growthConsent.notGrown', { reason: growNote.reason })}</p>}
          {growNote?.kind === 'failed' && <p className="lerr" role="alert">{t('growthConsent.growFailed')}</p>}
        </section>
      )}
      <section className="sec" data-n="lsum">
        <h3>{summary ? '摘要' : '開頭'}</h3>
        <p className="ess">{summary || page.summary || '還沒有摘要。'}</p>
        {!summary && page.summary && <p className="why">{t('library.openingHint')}</p>}
        {page.original.uri && <p className="lpath">{page.original.uri}</p>}
        {page.figures.map((figure, i) => figure.src
          ? <img key={`${figure.src}:${i}`} className="lfig" src={figure.src} alt="" />
          : figure.path ? <p key={`${figure.path}:${i}`} className="lpath">{figure.path}</p> : null)}
      </section>
      <section className="sec" data-n="lgrow">
        <h3>從這份長出的</h3>
        {page.concepts.length || page.candidates.length
          ? <div className="lchips">
            {page.concepts.map((c) => <span key={c.id} className="lc ok">{c.title}</span>)}
            {page.candidates.map((c) => <span key={c.id} className="lc pen">{grownLabel(c, t)}</span>)}
          </div>
          : <p className="lnone">還沒有長出概念。</p>}
      </section>
      {run && page.active && (
        <section className="sec" data-testid="v85-activate">
          <h3>{page.active ? '長出知識' : '啟用'}</h3>
          {!page.active && <p className="lnone">這份已經暫存，但我還不會在回答裡用它。啟用之後才會用。</p>}
          {consentOpen
            ? <ActivateConsent runIds={[run]} busy={growBusy} growOnly={page.active}
              onConfirm={(grantId) => { if (page.active && !grantId) setConsentOpen(false); else void activate(grantId) }} onCancel={() => setConsentOpen(false)} />
            : <div className="opts"><button type="button" className="opt" data-testid="v85-activate-open" disabled={growBusy} onClick={() => { setGrowNote(null); setConsentOpen(true) }}>
              {page.active ? '從這份長出知識…' : '啟用這份…'}</button></div>}
          {growNote?.kind === 'activated' && <p className="why" role="status">啟用了，沒有長出知識。之後可以在這裡再決定。</p>}
          {growNote?.kind === 'done' && <p className="why" role="status">{t('growthConsent.grown')}</p>}
          {growNote?.kind === 'none' && <p className="why" role="status">{t('growthConsent.notGrown', { reason: growNote.reason })}</p>}
          {growNote?.kind === 'failed' && <p className="lerr" role="alert">{t('growthConsent.growFailed')}</p>}
        </section>
      )}
      <section className="sec" data-n="lrev">
        <h3>版本</h3>
        {revisions.length > 1
          ? <ol className="lrev">{revisions.map((r) => (
            <li key={r.id} className={r.current ? 'cur' : ''}>
              {r.current ? <b>第 {r.revision} 版</b> : <a className="lnk" data-go={`src:${sourceKey(r.id)}`}>第 {r.revision} 版</a>}
              <span>{monthDay(r.imported_at)}{r.current ? ' · 目前' : ''}</span>
            </li>
          ))}</ol>
          : <ol className="lrev"><li className="cur"><b>第 1 版</b><span>{day}{day && ' · '}目前</span></li></ol>}
        {revisions.length > 1 && <p className="why">舊版本保留不動。回答引用的是當時那一版。</p>}
        {page.restored_from && <p className="why">{t('library.restored', { n: page.revisions?.find((r) => r.id === page.restored_from)?.revision ?? '?' })}</p>}
        {page.same_bytes_as && <p className="why">{t('library.sameBytes')} <a className="lnk" data-go={`src:${sourceKey(page.same_bytes_as)}`}>{t('library.openSameBytes')}</a></p>}
        {(page.same_content ?? []).length > 0 && (
          <p className="why">{t('library.sameContent')} {page.same_content?.map((c) => <a key={c.id} className="lnk" title={c.path} data-go={`src:${sourceKey(c.id)}`}>{c.path || c.title} </a>)}</p>
        )}
      </section>
      <section className="sec" data-n="lcite">
        <h3>引用過它的回答 · {page.citation_count} 則</h3>
        {page.citation_count > 0
          ? <MockBlock as="p" className="lnone" label="引用過它的回答列表：runtime 只給次數">回答的列表還沒接上，這裡只有次數。</MockBlock>
          : <p className="lnone">還沒有回答引用這份。</p>}
      </section>
      <section className="sec" data-n="lalias">
        <h3>別名</h3>
        <div className="lchips">
          {(page.aliases ?? []).map((a) => <span key={a} className="lc">{a}</span>)}
          {aliasing
            ? <form onSubmit={(e) => { e.preventDefault(); void addAlias() }}>
              <input className="lal" data-testid="v85-alias-input" aria-label={t('library.aliases')} placeholder="例如中文名稱或縮寫" value={alias} autoFocus
                onChange={(e) => setAlias(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setAliasing(false) } }} />
            </form>
            : <button type="button" className="lc add" data-testid="v85-alias-add" onClick={() => setAliasing(true)}>＋ 加上別名</button>}
        </div>
        {aliasError && <p className="lerr" role="alert">{t('library.aliasFailed')}</p>}
        <p className="why">搜尋認得別名。</p>
      </section>
      <section className="sec">
        <h3>同書架的其他來源</h3>
        {siblings.length ? <div className="lrows">{siblings.slice(0, 4).map((s) => <SourceRow key={s.id} s={s} />)}</div> : <p className="lnone">這個書架上沒有其他來源。</p>}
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
      <div className="dateline">圖書館 · 新進來源</div>
      <h1 className="greet">{staged.length ? `${staged.length} 份新來源，等你看一眼` : '都放好了。'}</h1>
      <p className="sub">{staged.length ? '這些來源已經讀過、暫存在圖書館，還沒啟用。啟用之前，我不會在回答裡用它們。' : '目前沒有尚未啟用的來源。'}</p>
      <div className="libstats"><span>尚未啟用 <b>{staged.length}</b> 份</span><span>可以在這裡啟用 <b>{runs.length}</b> 份</span><span>只在這台電腦上讀</span></div>
      {staged.length > 0 && <>
        <h3 className="sh">尚未啟用</h3>
        <div className="lrows">{staged.map((s) => <SourceRow key={s.id} s={s} />)}</div>
      </>}
      {done && (
        <div className="lconsent done" role="status">
          <small>已啟用</small>
          <p>{done.grown ? '啟用了，正在長出知識；長出的候選要你點頭才算數。' : '啟用了，沒有長出知識。之後可以在來源頁再決定。'}{done.failed > 0 && ` 有 ${done.failed} 份沒有啟用成功。`}</p>
        </div>
      )}
      {runs.length > 0 && !done && (
        <div className="lconsent" data-n="lgrowc" data-testid="v85-intake-consent">
          <small>Sai 想問你 · {runs.length} 份來源</small>
          {asking
            ? <ActivateConsent runIds={runs} busy={busy} onConfirm={(grantId) => void activate(grantId)} onCancel={() => setAsking(false)} />
            : <div className="opts"><button type="button" className="opt" onClick={() => setAsking(true)}>再看一次</button></div>}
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
      // 409: the shelf changed after the suggestion, or no code is left; the server applied nothing.
      const why = err instanceof RuntimeHttpError && err.code?.startsWith('no_free_') ? err.code : 'stale'
      setBlocked((prev) => ({ ...prev, [p.id]: why }))
    }
  }
  const acceptAll = async () => {
    setBusy(true)
    try {
      const result = await runtimeLibraryAcceptAll()
      const left: Record<string, string> = { ...(result.no_code ?? {}) }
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
      <small>要送出這台電腦</small>
      <h4>請 Sai 提出整理建議</h4>
      {preview === null && note !== 'failed' && <p>正在確認要送出什麼⋯</p>}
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
      <div className="dateline">圖書館 · 整理提議</div>
      <h1 className="greet">Sai 的整理提議</h1>
      <p className="sub">{proposals.length ? '什麼都還沒移動。你接受的才會動，原件不會改。' : decided.length ? '都決定好了。' : '現在沒有待決定的提議。'}</p>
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
        <div className="opts" style={{ marginBottom: 14 }}>
          {jobActive(job) && <button type="button" className="opt" onClick={() => void cancel()}>{t('library.job.cancel')}</button>}
          {jobRetryable(job) && <button type="button" className="opt" disabled={busy || !consent} onClick={() => void retry()}>{t('library.job.retry')}</button>}
        </div>
      )}
      {job?.state === 'SUCCEEDED' && (job.result?.counts?.over_limit ?? 0) > 0 && (
        <p className="lerr">{t('library.reorgOverLimit', { count: job.result?.counts?.over_limit })}</p>
      )}
      {job && disclosure && <details className="lsent2"><summary>這次送出了什麼</summary><p>{disclosure} {t('library.job.grantNote')}</p></details>}
      {note === 'failed' && <p className="lerr" role="alert">{t('library.reorgFailed')}</p>}
      {note === 'consent' && <p className="lerr" role="alert">{t('library.reorgConsentNeeded')}</p>}
      {note === 'changed' && <p className="lerr" role="alert">{t('library.reorgChanged')}</p>}
      {note === 'nomodel' && <p className="lerr" role="alert">{t('library.reorgNoModel')}</p>}
      {note === 'none' && <p className="why">{t('library.reorgNone')}</p>}
      {proposals.length === 0 || needsNewRun || jobRetryable(job)
        ? start
        : <details className="lsent2"><summary>請 Sai 再整理一次</summary>{start}</details>}
      {(proposals.length > 0 || decided.length > 0) && <h3 className="sh">提議 · {proposals.length} 筆待決定</h3>}
      {proposals.map((p) => <Proposal key={p.id} p={p} blocked={blocked[p.id]} onDecide={(v) => void decide(p, v)} />)}
      {decided.map(({ p, v }) => <Proposal key={p.id} p={p} done={v} />)}
      {proposals.length > 1 && <div className="opts" style={{ marginTop: 16 }}><button type="button" className="opt" data-testid="v85-reorg-accept-all" disabled={busy} onClick={() => void acceptAll()}>全部接受</button></div>}
      <p className="why" style={{ marginTop: 26 }}>編號用過就不會再給別的架位：領域最多 8 個，每個領域的主題最多 9 個。</p>
    </div>
  )
}

function Proposal({ p, blocked, done, onDecide }: { p: LibraryProposal; blocked?: string; done?: 'accept' | 'reject'; onDecide?: (v: 'accept' | 'reject') => void }) {
  const { t } = useTranslation('saiShell')
  const changes = proposalChanges(p)
  return (
    <div className={`prop${done ? ' done' : ''}`} data-testid="v85-proposal" data-proposal-id={p.id}>
      <div className="pt">
        <b>{changes.title ? `${p.from.title} 改名為「${p.to.title}」` : p.from.title}</b>
        {changes.shelf && <p className="pmv"><span>{p.from.domain} / {p.from.topic}</span><i>→</i><span className="to">{p.to.domain} / {p.to.topic}</span></p>}
        {p.reason && <small>理由：{p.reason}</small>}
        {blocked && <p className="lerr" data-testid="v85-proposal-blocked" data-reason={blocked}>{t(blocked === 'stale' ? 'library.reorgStale' : `library.noCode.${blocked}`)}</p>}
      </div>
      {done
        ? <span className={`lst${done === 'accept' ? ' on' : ''}`}>{done === 'accept' ? '已接受' : '已略過'}</span>
        : <div className="opts">
          <button type="button" className="opt pri" data-testid="v85-proposal-accept" disabled={Boolean(blocked)} onClick={() => onDecide?.('accept')}>接受</button>
          <button type="button" className="opt quiet" data-testid="v85-proposal-skip" onClick={() => onDecide?.('reject')}>略過</button>
        </div>}
    </div>
  )
}
