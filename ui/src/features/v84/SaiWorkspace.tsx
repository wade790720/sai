import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'
import i18n from '../../i18n'
import { Button } from '../../components/Button'
import { DEV_MODE } from '../../lib/devMode'
import { runtimeActivityYear, runtimeChanges, runtimeLetter, runtimeLibraryClaims, runtimeLibrarySources, runtimeProviderCheckAll, runtimeRejectCandidate, runtimeSetDomainAutomation, runtimeTogether, runtimeUniverse, runtimeWeeklyReview, runtimeWorldDistricts, runtimeWorldGraph, runtimeWorldHistory, runtimeWorldLinks, runtimeWorldUnknowns, runtimeWriteWeeklySummary, watchJobEvents, CLAIMS_CHANGED_EVENT, type JobEnded, type Together, type TopicClaim, type WorldDistrict, type WorldLink, type WorldSnapshot, type WorldUnknown } from '../../lib/runtimeApi'
import { useConversation } from '../home/useConversation'
import { AttachmentsProvider } from '../home/attachments/useAttachments'
import { ResearchProvider } from '../home/ResearchPanel'
import { ChatView } from '../sai-home/chat/ChatView'
import { HighlightProvider, useHighlights } from '../sai-home/highlight/HighlightStore'
import { HighlightInspector } from '../sai-home/highlight/Inspector'
import { buildKnowledgeIndex, sourceNames, UNPLACED, type KnowledgeIndex, type KSource } from '../sai-home/knowledge/model'
import { SettingsView } from '../sai-home/settings/SettingsView'
import { ReviewView } from '../sai-home/self/ReviewView'
import { AboutYouView } from '../sai-home/self/AboutYouView'
import { loadYouClaims, type YouClaim } from '../sai-home/self/claims'
import { FirstRun } from '../sai-home/onboarding/FirstRun'
import { useFirstRun } from '../sai-home/onboarding/useFirstRun'
import { ToastProvider } from '../../components/Toast'
import { localDate } from '../sai-home/daily/model'
import { isKnowledge } from '../sai-home/shell/useHomeLive'
import { openGlobalSearch } from '../search/openGlobalSearch'
import { aggregateDomainStock, conceptsForStock, type StockGraphNode } from './replica/domainStock'
import { conceptLinks, regionConcepts } from './replica/conceptLinks'
import { conceptRoute } from './conceptActions'
import { ConceptPanel } from './ConceptPanel'
import { startReplica, storedTheme, type LibraryRoute, type ReplicaAdapter, type ReplicaHandle, type ReplicaPanel } from './replica/engine'
import { LibraryHost, type LibraryContext } from './library/LibraryScreens'
import { DataVolumeSwitch } from './DataVolumeSwitch'
import { around, crumbs, mapSkeleton, pickConceptsForMap, placeOf, refIndex, regionSignature, routeId, routeKey } from './library/model'
import { useLibraryData, type LibraryStore } from './library/useLibraryData'
import { MARKUP } from './replica/markup'
import { resolveChanges } from './timeline'
import { togetherLabel } from './together'
import { basisHTML, renderLetter, submitAnswer, type LetterState } from './letter'
import { canOpen, markSeen, onJobScreen, orbLine, orbState, readSeen, unseenOf, writeSeen, type Place } from './orbState'
import '../sai-home/shell/sai-home-next.css'
import './replica/replica.css'
import './workspace.css'

const T = (key: string, vars?: Record<string, unknown>) => i18n.t(`saiWorkspace:${key}`, vars ?? {}) as string
const shellT = i18n.getFixedT(null, 'saiShell')
const currentLanguage = () => i18n.language
const PANEL_TITLE: Record<ReplicaPanel, string> = { review: 'nav.pendingReview' }
const TOPICS_PER_DOMAIN = 6
/** The timeline first loads this many local days, today included. */
const TIMELINE_DAYS = 30
const SEEN_AFTER_MS = 1000
/** Engine pages whose body is a React screen: the five Library screens, 關於你, the conversation and settings. */
const REACT_PAGES = new Set(['lib', 'shelf', 'src', 'intake', 'reorg', 'refined', 'self', 'chats', 'settings'])
/** The engine pages drawn by the Library screens. */
const LIBRARY_PAGES: ReadonlySet<string> = new Set(['lib', 'shelf', 'src', 'intake', 'reorg', 'refined'])

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] ?? c)

type Loaded = {
  ix: KnowledgeIndex | null
  week: Awaited<ReturnType<typeof runtimeActivityYear>> | null
  pending: { id: string; title: string }[] | null
  links: WorldLink[]
  unknowns: WorldUnknown[]
  districts: Record<string, WorldDistrict> | null
  history: WorldSnapshot[] | null
  together: Together | null
  you: YouClaim[] | null
  /** Library ClaimStore rows for this workspace. null when that read did not answer. */
  claims: TopicClaim[] | null
  /** World-graph knowledge nodes. null when that read did not answer. Wider than the universe list. */
  graphNodes: StockGraphNode[] | null
  /** A source key a concept cites → its library source id. */
  refs: Map<string, string>
  /** True only when the library answered and holds no source. */
  libraryEmpty: boolean
  /** A concept's store id and its payload id (concept.<slug>) → its store id. Highlights and search name a concept by either. */
  canon: Map<string, string>
  /** The reload this data came from (the reloadData counter it was read for). */
  seq: number
}

const dateline = (now: Date) => now.toLocaleDateString(i18n.language, { month: 'long', day: 'numeric', weekday: 'long' })

function claimStamp(rows: TopicClaim[] | null): string {
  if (!rows) return ''
  return rows.map((c) => [c.id, c.status, c.support_count, c.review, c.quote_only_count, (c.region_ids ?? []).join(',')].join('\t')).join('\n')
}

function greetingFor(hour: number) {
  return T(hour < 11 ? 'greeting.morning' : hour < 18 ? 'greeting.afternoon' : 'greeting.evening')
}

function when(iso: string) {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(i18n.language, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

/** The real sections of today's letter, as escaped HTML in the prototype's own classes. */
function todayHTML(data: Loaded, topics: Set<string>) {
  const section = (title: string, inner: string) => `<h3 class="sh">${title}</h3>${inner}`
  const rows = (items: string[], empty: string, next = '') => items.length ? `<ul class="srcs">${items.join('')}</ul>` : `<p class="empty">${empty}</p>${next ? `<p class="empty">${next}</p>` : ''}`
  const failed = `<p class="empty">${T('letter.failed')}</p>`
  // Captures are the only week activity Sai still records; plans and reviews have no screen.
  const week = data.week === null ? failed : rows(
    data.week.filter((d) => d.captures).map((d) => `<li><b>${esc(T('today.captures', { count: d.captures }))}</b><span>${esc(d.date)}</span></li>`),
    T('today.noWeek'))
  const pending = data.pending === null ? failed : rows(
    data.pending.map((p) => topics.has(p.id)
      ? `<li><a data-go="topic:rc_${esc(p.id)}">${esc(p.title)}</a><span>${T('today.candidate')}</span></li>`
      : `<li><b>${esc(p.title)}</b><span>${T('today.candidate')}</span></li>`),
    T('today.noPending'))
  const importFirst = data.libraryEmpty ? `<p class="empty"><a class="d-link d-link-hover d-link-primary" data-go="doc:lib">${T('map.importFirst')}</a></p>` : ''
  return `<div class="v84r-real">${section(T('today.thisWeek'), week)}${section(T('today.pending'), pending)}${importFirst}</div>`
}

/** The Library regions a concept's sources sit in, once each; null until the Library has loaded. */
function conceptShelves(sourceIds: (string | undefined)[], lib: LibraryStore) {
  if (!lib.tree || !lib.sources) return null
  const regions = new Map<string, string>()
  for (const id of sourceIds) {
    const src = id ? lib.sources.find((x) => x.id === id) : undefined
    const place = src?.primary_region ? placeOf(lib.tree, src) : null
    if (place?.region) regions.set(place.key, place.region.name)
  }
  return [...regions].map(([key, label]) => ({ label, go: `shelf:${key}` }))
}

function Frame() {
  const { t, i18n } = useTranslation('saiKnowledge')
  const unplacedLabel = t('library.unplaced', { ns: 'saiShell' })
  const unplacedRef = useRef(unplacedLabel)
  unplacedRef.current = unplacedLabel
  const tRef = useRef(t)
  tRef.current = t


  const conv = useConversation()
  const { openThread, startNewThread, submit, threadId } = conv
  const rootRef = useRef<HTMLDivElement>(null)
  const drawn = useRef<ChildNode[]>([])
  const engine = useRef<ReplicaHandle | null>(null)
  const [data, setData] = useState<Loaded | null>(null)
  const [panel, setPanel] = useState<ReplicaPanel | null>(null)
  // The page the engine shows. The conversation and settings pages are React, drawn over the stage.
  const [page, setPage] = useState<string | null>(null)
  const [host, setHost] = useState<HTMLElement | null>(null)
  const shownPage = useRef<string | null>(null)
  const [firstRun, setFirstRun] = useFirstRun()
  // First run writes context and sources; bumping this reloads what 今天 shows.
  const [reloadData, setReloadData] = useState(0)
  // The letter may wait on a model, so it loads apart from the page and is patched in when it arrives.
  const [letter, setLetter] = useState<LetterState>('loading')
  const letterRef = useRef<LetterState>(letter)
  letterRef.current = letter
  const letterDrafts = useRef(new Map<number, string>())
  const lib = useLibraryData(i18n.language)
  // The engine reads the library synchronously (breadcrumb, ⌘ K, star map), so it reads the latest copy.
  const libRef = useRef<LibraryStore>(lib)
  libRef.current = lib
  // A finished 「匯入檔案」 result belongs to that visit: leaving 檔案庫 clears it. A running batch keeps going.
  // Left means another page on screen for a second: a data change remounts the engine, which draws today's page first.
  useEffect(() => {
    if (!page || LIBRARY_PAGES.has(page)) return
    const timer = setTimeout(() => {
      const imp = libRef.current.imports
      if (imp.phase === 'ready' || imp.phase === 'failed') imp.close()
    }, SEEN_AFTER_MS)
    return () => clearTimeout(timer)
  }, [page])
  // A new region, a moved source or a changed refined document restarts the map. Essence reads do not, because they leave both alone.
  const regionSig = regionSignature(lib.tree, lib.sources)
  const [libHost, setLibHost] = useState<HTMLElement | null>(null)
  const [libRoute, setLibRoute] = useState<LibraryRoute | null>(null)
  const [selfHost, setSelfHost] = useState<HTMLElement | null>(null)
  // Links the person rejected here; the universe drops them on its next read.
  const rejectedLinks = useRef(new Set<string>())
  // The concept page's actions. The engine redraws the page's HTML at will, so React draws into its own node and moves it into each new slot.
  const [conceptEl] = useState(() => document.createElement('div'))
  const [conceptId, setConceptId] = useState<string | null>(null)
  const [conceptNotice, setConceptNotice] = useState<{ id: string; text: string } | null>(null)
  // True while a concept action runs or its dialog is open: a restart then would drop the action with the page.
  const [conceptHeld, setConceptHeld] = useState(false)
  // After a concept action the map restarts from the data read after it (seq), draws this concept even where its 區域 is full,
  // opens its page and shows what the action did there (a merge opens the one kept).
  const openAfterStart = useRef<{ cid: string; seq: number; done: string } | null>(null)
  // The route that shows a concept on the map now drawn.
  const conceptRouteRef = useRef<(cid: string) => string>(() => 'city')

  // The orbs show one state, read from the conversation and from what is new. It lives here, not in a panel, so it holds on every page.
  const [seen, setSeen] = useState(readSeen)
  // Another tab may have seen something since: read it again when it writes and when this tab shows (R2-S1).
  useEffect(() => {
    const reread = () => { if (document.visibilityState !== 'hidden') setSeen(readSeen()) }
    window.addEventListener('storage', reread)
    document.addEventListener('visibilitychange', reread)
    return () => { window.removeEventListener('storage', reread); document.removeEventListener('visibilitychange', reread) }
  }, [])
  const [onToday, setOnToday] = useState(false)
  // Job endings the runtime pushed (SAI-474). The stream replays its latest ones on each connect, so ids repeat.
  const [ended, setEnded] = useState<JobEnded[]>([])
  const place: Place = { page, source: page === 'src' && libRoute?.source ? routeId(libRoute.source) : null, thread: threadId ?? null }
  const placeRef = useRef(place)
  placeRef.current = place
  useEffect(() => watchJobEvents((job) => {
    setEnded((prev) => prev.some((j) => j.id === job.id) ? prev : [...prev, job].slice(-20))
    // Ended on the screen that shows it: the person saw it happen, so there is nothing to remind.
    if (onJobScreen(job.open, placeRef.current)) {
      setSeen(writeSeen({ jobs: [job] }))
    }
  }), [])
  const threads = conv.threadsState.kind === 'ready' ? conv.threads : null
  const unseen = unseenOf(letter, data?.pending ?? null, seen, ended.filter((j) => canOpen(j.open, lib.sources, threads)))
  const orb = orbState(conv, unseen)
  const [orbKey, orbVars] = orbLine(orb, unseen)
  const orbText = T(`orb.${orbKey}`, orbVars)
  const orbRef = useRef({ orb, orbText })
  orbRef.current = { orb, orbText }
  useEffect(() => { engine.current?.setOrb(orb, orbText) }, [orb, orbText])
  // Today's page shows the letter and the pending knowledge; the review panel shows the pending knowledge.
  // Seen means on screen for a second: at start the engine draws today's page briefly before it opens the page in the URL.
  useEffect(() => {
    if (!data || (!onToday && panel !== 'review')) return
    const timer = setTimeout(() => {
      const what = { letter: onToday ? letter : undefined, pending: data.pending }
      if (JSON.stringify(markSeen(seen, what)) !== JSON.stringify(seen)) setSeen(writeSeen(what))
    }, SEEN_AFTER_MS)
    return () => clearTimeout(timer)
  }, [onToday, panel, letter, data, seen])
  // A job's screen on screen for a second sees its ending. The key keeps a re-render from restarting the second.
  const hereKey = unseen.jobs.filter((j) => onJobScreen(j.open, place)).map((j) => j.id).join(' ')
  useEffect(() => {
    if (!hereKey) return
    const ids = new Set(hereKey.split(' '))
    const timer = setTimeout(() => {
      setSeen(writeSeen({ jobs: ended.filter((j) => ids.has(j.id)) }))
    }, SEEN_AFTER_MS)
    return () => clearTimeout(timer)
  }, [hereKey, ended])

  // A restart redraws every page and so unmounts the React screen in it, with its state: a 已接受 row, the scroll, an open menu, typed text.
  // While such a screen shows, the map keeps the data it was started with and restarts once the person leaves it.
  // The first start never waits: before it there is no map, and a panel has no place to show.
  const [started, setStarted] = useState({ data, regionSig })
  const held = started.data !== null && (panel !== null || conceptHeld || (page !== null && REACT_PAGES.has(page)))
  // A move to the map, or to a region the map does not have yet, restarts it at once from this data (adapter stale/restart).
  const staleRef = useRef<typeof started | null>(null)
  staleRef.current = started.data === data && started.regionSig === regionSig ? null : { data, regionSig }
  useEffect(() => {
    if (held || (started.data === data && started.regionSig === regionSig)) return
    let alive = true
    // A page change still in progress has not reached the URL yet, and a restart opens the page in the URL.
    void (engine.current?.idle() ?? Promise.resolve()).then(() => { if (alive) setStarted({ data, regionSig }) })
    return () => { alive = false }
  }, [held, data, regionSig, started])

  useEffect(() => { void runtimeProviderCheckAll().catch(() => undefined) }, [])

  useEffect(() => {
    let alive = true
    // scope=library is this runtime's ClaimStore. Personal Context is a separate scope and is not read here.
    void Promise.allSettled([runtimeUniverse(), runtimeWorldGraph(), runtimeLibrarySources(), runtimeActivityYear(7), runtimeWorldLinks(), runtimeWorldUnknowns(), runtimeWorldDistricts(), runtimeWorldHistory(), runtimeTogether(), loadYouClaims(), runtimeLibraryClaims(true)]).then(([u, g, s, w, k, q, z, h, o, y, cl]) => {
      if (!alive) return
      const universe = u.status === 'fulfilled' ? u.value : null
      const graph = g.status === 'fulfilled' ? g.value : null
      const libSources = s.status === 'fulfilled' ? s.value.sources : []
      // The universe list stops at 200 rows. The world graph carries every knowledge node, so a heavy map still has
      // both ends of its links; a row the universe sent wins.
      const listed = new Set(universe?.candidates.map((c) => c.id))
      const wide = universe && graph ? { ...universe, candidates: [...universe.candidates, ...(graph.knowledge_nodes ?? []).filter((n) => !listed.has(n.id))] } : universe
      const ix = wide ? buildKnowledgeIndex({
        universe: wide, graph, highlights: [], unplacedLabel: '',
        sourceNames: sourceNames(libSources),
      }) : null
      setData({
        ix,
        week: w.status === 'fulfilled' ? w.value : null,
        links: k.status === 'fulfilled' ? k.value : [],
        unknowns: q.status === 'fulfilled' ? q.value : [],
        districts: z.status === 'fulfilled' ? z.value : null,
        history: h.status === 'fulfilled' ? h.value : null,
        together: o.status === 'fulfilled' ? o.value : null,
        you: y.status === 'fulfilled' ? y.value : null,
        claims: cl.status === 'fulfilled' && Array.isArray(cl.value.claims) ? cl.value.claims : null,
        refs: refIndex(libSources),
        graphNodes: graph && Array.isArray(graph.knowledge_nodes) ? graph.knowledge_nodes : null,
        libraryEmpty: s.status === 'fulfilled' && libSources.length === 0,
        canon: new Map((wide?.candidates ?? []).filter((c) => c.kind === 'CONCEPT').flatMap((c) => {
          const pid = typeof c.payload?.id === 'string' ? c.payload.id : ''
          return pid ? [[c.id, c.id], [pid, c.id]] as [string, string][] : [[c.id, c.id]] as [string, string][]
        })),
        seq: reloadData,
        pending: universe ? universe.candidates.filter((c) => isKnowledge(c) && c.status === 'PROPOSED').map((c) => ({ id: c.id, title: c.display_title || c.title })) : null,
      })
    })
    return () => { alive = false }
  }, [reloadData])

  useEffect(() => {
    let alive = true
    const refresh = () => {
      void runtimeLibraryClaims(true).then((body) => {
        if (!alive) return
        const next = Array.isArray(body.claims) ? body.claims : null
        setData((prev) => {
          if (!prev || claimStamp(prev.claims) === claimStamp(next)) return prev
          return { ...prev, claims: next }
        })
      }, () => {
        if (!alive) return
        setData((prev) => (prev && prev.claims !== null ? { ...prev, claims: null } : prev))
      })
    }
    window.addEventListener(CLAIMS_CHANGED_EVENT, refresh)
    window.addEventListener('sai:library', refresh)
    return () => {
      alive = false
      window.removeEventListener(CLAIMS_CHANGED_EVENT, refresh)
      window.removeEventListener('sai:library', refresh)
    }
  }, [])

  useLayoutEffect(() => { engine.current?.relabelDomain(UNPLACED, unplacedLabel); engine.current?.relabel() }, [unplacedLabel, i18n.language])
  useEffect(() => { engine.current?.redrawTimeline() }, [lib.sources, lib.proposals])

  const loadLetter = useCallback((retry: boolean) => {
    setLetter('loading')
    runtimeLetter(retry).then(setLetter, () => setLetter('error'))
  }, [])
  useEffect(() => { loadLetter(false) }, [loadLetter])
  useEffect(() => {
    const parts = renderLetter(letter, letterDrafts.current)
    const props = rootRef.current?.querySelector('#v84r-lprops')
    const body = rootRef.current?.querySelector('#v84r-letter')
    if (props) props.innerHTML = parts.props
    if (body) body.innerHTML = parts.html
  }, [letter])

  // Text typed in the prototype's composer is sent once the new, empty conversation is in place, so it never lands in the previous thread.
  const [pendingSend, setPendingSend] = useState<string | null>(null)
  useEffect(() => {
    if (pendingSend === null || threadId !== null) return
    setPendingSend(null)
    void submit(pendingSend)
  }, [pendingSend, threadId, submit])

  const actions = useRef({ openThread, startNewThread })
  actions.current = { openThread, startNewThread }

  useLayoutEffect(() => {
    const root = rootRef.current
    const { data } = started
    if (!data || !root) return
    // The engine changes its markup as it runs, so every start begins from a fresh copy. Only the engine's own
    // nodes are replaced: layers React portals into the root (first run, notices, open lists) stay.
    drawn.current.forEach((node) => node.remove())
    const fresh = document.createElement('template')
    fresh.innerHTML = MARKUP
    drawn.current = [...fresh.content.childNodes]
    root.prepend(fresh.content)
    // ?view=settings (older links, the About you page without a shell) opens the settings page.
    const query = new URLSearchParams(location.search)
    if (query.get('view') === 'settings') {
      query.delete('view')
      const rest = query.toString()
      history.replaceState(history.state, '', location.pathname + (rest ? `?${rest}` : '') + '#/settings')
    }
    if (!location.hash) {
      const hash = location.pathname === '/chats' ? '#/conversations' : location.pathname === '/map' ? '#/atlas' : '#/today'
      history.replaceState(history.state, '', location.pathname + location.search + hash)
    }
    const ix = data.ix
    const tree = libRef.current.tree
    const links = ix ? conceptLinks(ix, rejectedLinks.current) : []
    // Link ends are drawn first, cross-region ends before the rest, so the links have both ends on the map.
    const linked = new Map<string, number>()
    for (const l of links) for (const id of [l.from, l.to]) linked.set(id, Math.max(linked.get(id) ?? 0, l.cross ? 2 : 1))
    // Data read before the action does not show its result yet: an earlier restart leaves the pending page for the next one.
    const after = openAfterStart.current && data.seq >= openAfterStart.current.seq ? openAfterStart.current : null
    if (after) linked.set(after.cid, 3)
    const perRegion = ix ? regionConcepts(ix) : null
    const domains = mapSkeleton((ix?.domains ?? []).map((d) => {
      const all = perRegion?.get(d.id) ?? []
      return {
        id: d.id, label: d.label, unplaced: d.unplaced, count: all.length,
        concepts: pickConceptsForMap(all, TOPICS_PER_DOMAIN, linked).map((c) => ({
          id: c.id, label: c.label, n: c.sources.length, home: c.domainId === d.id,
          alsoIn: c.placements.filter((p) => p.domainId !== d.id).flatMap((p) => ix?.domain.get(p.domainId)?.label ?? []),
        })),
      }
    }), tree, libRef.current.sources, unplacedRef.current)
    const sourceGo = (s: KSource) => {
      const id = data.refs.get(s.id)
      return id ? { label: s.label, go: `src:${routeKey(id)}` } : { label: s.label }
    }
    const indexConcepts = ix ? ix.domains.flatMap((d) => d.concepts.map((c) => ({ id: c.id, domainId: d.id, lifecycle: c.lifecycle }))) : null
    const stock = aggregateDomainStock(domains, {
      concepts: conceptsForStock(indexConcepts, data.graphNodes, new Set(domains.map((d) => d.id)), Boolean(ix?.capped.knowledge)),
      claims: data.claims,
      sources: libRef.current.sources?.map((s) => ({ id: s.id, domain: s.primary_region?.id ?? '' })) ?? null,
    })
    const stocked = domains.map((d, i) => ({ ...d, ...stock[i] }))
    const topics = new Set(stocked.flatMap((d) => d.concepts.flatMap((c) => (c.kind === 'concept' ? [c.id] : []))))
    const now = new Date()
    const adapter: ReplicaAdapter = {
      dev: DEV_MODE,
      text: T,
      get dateline() { return dateline(now) },
      get greeting() { return greetingFor(now.getHours()) },
      get todayHTML() { return todayHTML(data, topics) },
      letter: () => {
        const parts = renderLetter(letterRef.current, letterDrafts.current)
        return { props: `<div id="v84r-lprops">${parts.props}</div>`, html: `<div id="v84r-letter">${parts.html}</div>` }
      },
      domains: stocked,
      conceptLinks: links.map((l) => ({ ...l, sources: l.sources.map(sourceGo) })),
      rejectLink: async (id) => {
        await runtimeRejectCandidate(id, 'rejected on the star map')
        rejectedLinks.current.add(id)
      },
      links: data.links,
      unknowns: data.unknowns,
      districts: data.districts,
      get together() { return togetherLabel(data.together, tRef.current) },
      setAutomation: runtimeSetDomainAutomation,
      history: data.history,
      concept: (id) => {
        const c = ix?.concept.get(id)
        return c && {
          label: c.label, description: c.description, confirmed: c.lifecycle === 'CONFIRMED',
          sources: c.sources.map(sourceGo),
          shelves: conceptShelves(c.sources.map((s) => data.refs.get(s.id)), libRef.current),
        }
      },
      mountConcept: (el, id) => {
        if (el && id) el.appendChild(conceptEl)
        else conceptEl.remove()
        setConceptId(el && id ? id : null)
      },
      openChat: (id) => { void actions.current.openThread(id); void engine.current?.go('doc:chats') },
      newChat: () => actions.current.startNewThread(),
      send: (text) => {
        void engine.current?.go('doc:chats').then(() => {
          actions.current.startNewThread()
          setPendingSend(text)
        })
      },
      search: openGlobalSearch,
      startTour: () => setFirstRun(true),
      openPanel: (kind) => setPanel(kind),
      stale: () => staleRef.current !== null,
      restart: () => { const next = staleRef.current; if (next) setStarted(next) },
      // The engine reports every redraw, also of the page already showing (data arriving, a restart).
      // Only a change of page closes the panel, so a panel opened by a link or ?view= stays open.
      onView: (shown) => {
        setPage(shown)
        setOnToday(shown === 'letter')
        const crumbs = root.querySelector('#ladder')?.textContent ?? ''
        if (crumbs !== shownPage.current) setPanel(null)
        shownPage.current = crumbs
      },
      onTheme: () => undefined,
      weekly: { load: (week) => runtimeWeeklyReview(week), write: runtimeWriteWeeklySummary },
      library: {
        mount: (el, route) => { setLibHost(el); setLibRoute(route) },
        crumbs: (route) => crumbs(route, { tree: libRef.current.tree, source: libRef.current.source }, shellT),
        around: (route) => around(route, { tree: libRef.current.tree, sources: libRef.current.sources, failed: libRef.current.failed }),
        palette: () => (libRef.current.sources ?? []).map((x) => ({
          go: `src:${routeKey(x.id)}`, label: x.title, meta: T('pal.source', { where: x.primary_region?.name ?? shellT('library.unplaced') }),
        })),
        staged: () => (libRef.current.sources ?? []).filter((x) => !x.active).length,
        proposals: () => libRef.current.proposals.length,
        reorgLabel: () => shellT('library.reorg'),
      },
      self: { mount: setSelfHost },
      you: data.you,
      timeline: {
        load: (part) => {
          const day = (ago: number) => { const d = new Date(); d.setDate(d.getDate() - ago); return localDate(d) }
          return part === 'recent' ? runtimeChanges({ since: day(TIMELINE_DAYS - 1) }) : runtimeChanges({ until: day(TIMELINE_DAYS) })
        },
        resolve: (rows) => resolveChanges(rows, {
          concept: (id) => {
            const c = ix?.concept.get(id)
            return c && { name: c.label, go: topics.has(id) ? `topic:rc_${id}` : null }
          },
          domain: (id) => {
            const d = ix?.domain.get(id)
            return d && !d.unplaced ? { name: d.label, go: `district:${id}` } : undefined
          },
          source: (ref) => {
            const id = data.refs.get(ref)
            const src = id ? libRef.current.sources?.find((x) => x.id === id) : undefined
            return id ? { name: src?.title ?? '', go: `src:${routeKey(id)}` } : undefined
          },
        }),
        text: (key, vars) => tRef.current(`timeline.${key}`, vars) as string,
        lang: () => currentLanguage(),
      },
    }
    const handle = startReplica(root, adapter)
    const onLetterClick = (e: Event) => {
      const target = e.target as HTMLElement
      if (target.closest('[data-letter-retry]')) { loadLetter(true); return }
      const sent = target.closest<HTMLElement>('.v84r-lsent')
      const state = letterRef.current
      const answer = target.closest<HTMLButtonElement>('[data-letter-answer]')
      if (answer && typeof state !== 'string') { void submitAnswer(answer, state.date).then((next) => { if (next) setLetter(next) }); return }
      if (!sent || typeof state === 'string') return
      const holder = sent.closest('.para, .insight, .ask')
      const basis = holder?.matches('.para') ? holder.nextElementSibling : holder?.querySelector('.v84r-basis')
      if (!(basis instanceof HTMLElement)) return
      const refs = sent.dataset.refs ?? ''
      // The panel closes only when the same sentence is clicked again; another sentence swaps its basis in.
      const same = !basis.hidden && basis.dataset.refs === refs
      basis.dataset.refs = refs
      basis.innerHTML = basisHTML(refs.split(' ').filter(Boolean), state.evidence, when)
      basis.hidden = same || basis.innerHTML === ''
    }
    const onLetterDraft = (e: Event) => {
      const box = e.target as HTMLTextAreaElement
      if (box.dataset?.letterDraft) letterDrafts.current.set(Number(box.dataset.letterDraft), box.value)
    }
    const onLetterKey = (e: KeyboardEvent) => {
      if ((e.key === 'Enter' || e.key === ' ') && (e.target as HTMLElement).closest('.v84r-lsent')) { e.preventDefault(); onLetterClick(e) }
    }
    root.addEventListener('click', onLetterClick)
    root.addEventListener('keydown', onLetterKey)
    root.addEventListener('input', onLetterDraft)
    engine.current = handle
    handle.setOrb(orbRef.current.orb, orbRef.current.orbText)
    conceptRouteRef.current = (cid) => conceptRoute(ix, topics, cid)
    if (after) {
      openAfterStart.current = null
      setConceptNotice({ id: after.cid, text: after.done })
      void handle.go(conceptRoute(ix, topics, after.cid))
    }
    setHost(root.querySelector<HTMLElement>('#v84r-panel'))

    // The engine does not redraw when its page is already showing, so a click on its own navigation closes the panel here.
    const closeOnNav = (e: Event) => {
      const target = e.target as HTMLElement
      if (target.closest('#side .navs .nav, #ladder button, #v84history button')) setPanel(null)
    }
    root.addEventListener('click', closeOnNav, true)
    return () => {
      root.removeEventListener('click', closeOnNav, true)
      root.removeEventListener('click', onLetterClick)
      root.removeEventListener('keydown', onLetterKey)
      root.removeEventListener('input', onLetterDraft)
      handle.destroy()
      engine.current = null
      setHost(null)
      setLibHost(null)
      setSelfHost(null)
      setConceptId(null)
    }
  }, [started, loadLetter, setFirstRun, conceptEl])

  const onPage = page === 'chats' || page === 'settings'
  useEffect(() => {
    if (host) host.hidden = panel === null && !onPage
  }, [host, panel, onPage])

  const openChatPage = useCallback(() => { void engine.current?.go('doc:chats') }, [])
  const openFromHighlight = useCallback(async (id: string) => {
    openChatPage()
    return openThread(id)
  }, [openThread, openChatPage])
  const askSource = (source: { id: string; title: string; summary: string }) => {
    conv.askAbout({ type: 'source', id: source.id, label: source.title, summary: source.summary }, source.title)
    openChatPage()
  }
  // Region ids drawn on the star map, so a region page links there only when the map has it.
  const atlas = new Set(mapSkeleton((data?.ix?.domains ?? []).filter((d) => !d.unplaced).map((d) => ({ id: d.id, label: d.label, count: 0, concepts: [] })), lib.tree, null, '').filter((d) => !d.unplaced).map((d) => d.id))
  const libraryDrawn = useCallback(() => engine.current?.libraryDrawn(), [])

  const panelBody = panel === 'review' ? <ReviewView /> : null
  const conceptChanged = useCallback((next: string, done: string) => {
    setReloadData((n) => {
      openAfterStart.current = { cid: next, seq: n + 1, done }
      return n + 1
    })
  }, [])
  // The result line belongs to one visit of the concept page: once it was on screen, leaving the page clears it.
  const noticeShown = useRef(false)
  useEffect(() => {
    if (!conceptNotice) { noticeShown.current = false; return }
    if (page === 'topic' && conceptId === conceptNotice.id) noticeShown.current = true
    else if (noticeShown.current) setConceptNotice(null)
  }, [conceptNotice, page, conceptId])
  // ?go=concept:<id> (global search) names a concept by its store id or its payload id.
  const goRoute = (route: string) => {
    if (!route.startsWith('concept:')) return route
    const id = route.slice('concept:'.length)
    return conceptRouteRef.current(started.data?.canon.get(id) ?? id)
  }
  const pageBody = page === 'chats' ? <ChatView conv={conv} onComposerFocusChange={() => undefined} />
    : page === 'settings' ? <SettingsView onReplayFirstRun={() => setFirstRun(true)} />
    : null

  return <HighlightProvider openThread={openFromHighlight}><AttachmentsProvider value={conv.attachments}><ResearchProvider value={conv.research}>
    {data
      // data-map: the Library or a reload of the map data is still being read (either can restart the map), the map runs
      // on the latest data, holds older data under a screen it must not remount, or restarts soon.
      ? <div ref={rootRef} className="v84r v84-workspace" data-map={(!lib.tree && !lib.failed) || data.seq !== reloadData ? 'loading' : staleRef.current === null ? 'current' : held ? 'held' : 'restarting'} />
      : <div className="v84r v84-workspace v84r-loading" data-theme={storedTheme()}><span className="orbx m"><i className="core" /></span><p role="status">{T('workspace.loading')}</p></div>}
    {host && panel && createPortal(
      <div className="v84r-panelwrap" onKeyDown={(e) => { if (e.key === 'Escape') setPanel(null) }}>
        <div className="v84r-panelbar"><b>{T(PANEL_TITLE[panel])}</b><Button variant="text" onClick={() => setPanel(null)}>{T('workspace.close')}</Button></div>
        <div className="v84r-panelbody">{panelBody}</div>
      </div>, host)}
    {host && !panel && pageBody && createPortal(<div className="v84r-panelwrap"><div className="v84r-panelbody">{pageBody}</div></div>, host)}
    {selfHost && createPortal(<AboutYouView onStart={() => setFirstRun(true)} onOpenSettings={() => { void engine.current?.go('doc:settings') }} />, selfHost)}
    {libHost && libRoute && <Library host={libHost} route={libRoute} ctx={{ lib, atlas, onAsk: askSource }} onDrawn={libraryDrawn} />}
    {firstRun && <FirstRun onDone={(review) => { setFirstRun(false); setReloadData((n) => n + 1); lib.refresh(); if (review) setPanel('review') }} />}
    {/* host sits in the drawn workspace root; its root, not one read at render, takes the inspector. */}
    <HighlightInspector root={host?.closest<HTMLElement>('.v84-workspace') ?? null} />
    {conceptId && started.data?.ix && createPortal(<ConceptPanel key={conceptId} cid={conceptId} ix={started.data.ix} canon={started.data.canon} notice={conceptNotice?.id === conceptId ? conceptNotice.text : null} onChanged={conceptChanged} onHold={setConceptHeld} />, conceptEl)}
    {host && <DeepLinks onThread={(id) => { void openThread(id).then((ok) => { if (ok) openChatPage() }) }} onGo={(route) => { void engine.current?.go(goRoute(route)) }} />}
    {DEV_MODE && <DataVolumeSwitch />}
  </ResearchProvider></AttachmentsProvider></HighlightProvider>
}

/**
 * ?thread=<id>, ?highlight=<id> and ?go=<engine route> (global search, older links) open here once the workspace is drawn.
 * ?view=knowledge (the retired knowledge map) opens the star map.
 * A ?go= route names a region by its own id, so the engine opens it even after the map redraws from newer data.
 * The parameter is dropped so a reload does not reopen it; the engine's history state and hash stay.
 */
function DeepLinks({ onThread, onGo }: { onThread: (id: string) => void; onGo: (route: string) => void }) {
  const { key } = useLocation()
  const { inspect } = useHighlights()
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const thread = params.get('thread')
    const highlight = params.get('highlight')
    const knowledge = params.get('view') === 'knowledge'
    const go = params.get('go')
    if (!thread && !highlight && !knowledge && !go) return
    params.delete('thread')
    params.delete('highlight')
    params.delete('go')
    if (knowledge) params.delete('view')
    const rest = params.toString()
    history.replaceState(history.state, '', window.location.pathname + (rest ? `?${rest}` : '') + window.location.hash)
    if (thread) onThread(thread)
    if (highlight) inspect(highlight)
    if (go) onGo(go)
    else if (knowledge) onGo('city')
    // Each navigation (a new key) is read once; the callbacks change every render and are left out on purpose.
  }, [key, inspect])
  return null
}

/** The library inside the highlight store, so a citing answer opens through the same path as a highlight. */
function Library({ ctx, ...rest }: Omit<Parameters<typeof LibraryHost>[0], 'ctx'> & { ctx: Omit<LibraryContext, 'onOpenAnswer'> }) {
  const { openSource } = useHighlights()
  return <LibraryHost {...rest} ctx={{ ...ctx, onOpenAnswer: (threadId, messageId) => openSource({ thread_id: threadId, message_id: messageId }) }} />
}


export function SaiWorkspace() { return <ToastProvider><Frame /></ToastProvider> }
