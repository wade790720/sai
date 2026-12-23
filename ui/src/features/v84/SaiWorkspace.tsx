import { Suspense, lazy, memo, useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'
import i18n from '../../i18n'
import { DEV_MODE } from '../../lib/devMode'
import { runtimeChanges, runtimeConfirmCandidate, runtimeDetachPlacement, runtimeLetter, runtimeLibraryAcceptGroup, runtimeLibraryClaims, runtimeLibrarySources, runtimeProviderCheckAll, runtimeRejectCandidate, runtimeRejectRegion, runtimeTogether, runtimeUniverse, runtimeWeeklyReview, runtimeWorldDistricts, runtimeWorldGraph, runtimeWorldLinks, runtimeWorldUnknowns, runtimeWriteWeeklySummary, watchJobEvents, CLAIMS_CHANGED_EVENT, type ChangeRow, type JobEnded, type PersonalUniverseView, type PersonalWorldGraph, type Together, type StandingState, type TopicClaim, type WorldDistrict, type WorldLink, type WorldUnknown } from '../../lib/runtimeApi'
import { useConversation } from '../home/useConversation'
import { AttachmentsProvider } from '../home/attachments/attachmentsContext'
import { ResearchProvider } from '../home/useResearch'
import { ChatView } from '../sai-home/chat/ChatView'
import { OpenAnswerProvider } from '../sai-home/chat/OpenAnswerProvider'
import { useOpenAnswer } from '../sai-home/chat/openAnswer'
import { buildKnowledgeIndex, sourceNames, UNPLACED, type KnowledgeIndex, type KSource } from '../sai-home/knowledge/model'
import { SettingsView } from '../sai-home/settings/SettingsView'
import { loadYouClaims, type YouClaim } from '../sai-home/self/claims'
import { FirstRun } from '../sai-home/onboarding/FirstRun'
import { useFirstRun } from '../sai-home/onboarding/useFirstRun'
import { Button } from '../../components/Button'
import { ToastProvider } from '../../components/Toast'
import { useToast } from '../../components/useToast'
import { openGlobalSearch } from '../search/openGlobalSearch'
import { aggregateDomainStock, conceptsForStock, type StockGraphNode } from './replica/domainStock'
import { conceptLinks, regionConcepts } from './replica/conceptLinks'
import { conceptRoute } from './conceptActions'
import { ConceptPanel } from './ConceptPanel'
import { startReplica, storedTheme, type LibraryRoute, type ReplicaAdapter, type ReplicaHandle, type ReplicaTrail } from './replica/engine'
import { LibraryHost, type LibraryContext } from './library/LibraryScreens'
import { DataVolumeSwitch } from './DataVolumeSwitch'
import { subjectContext } from './askSubject'
import { around, crumbs, gone, mapSkeleton, pickConceptsForMap, placeOf, refIndex, regionSignature, routeId, routeKey } from './library/model'
import type { LibrarySource } from '../sai-home/knowledge/library/model'
import { LibrarySourceContext } from '../home/citationTitle'
import { useLibraryData, type LibraryStore } from './library/useLibraryData'
import { MARKUP } from './replica/markup'
import { resolveChanges } from './timeline'
import { togetherLabel } from './together'
import { basisHTML, renderLetter, submitAnswer, type LetterState } from './letter'
import { importFirstHTML, pausedBlock, weekBlock } from './todayMoves'
import { useStanding } from './library/useStanding'
import { canOpen, markSeen, onJobScreen, orbGo, orbLine, orbState, readSeen, unseenOf, writeSeen, type Place } from './orbState'
import '../sai-home/shell/sai-home-next.css'
import './replica/replica.css'
import './workspace.css'

const AboutYouView = lazy(() => import('../sai-home/self/AboutYouView').then((m) => ({ default: m.AboutYouView })))

const T = (key: string, vars?: Record<string, unknown>) => i18n.t(`saiWorkspace:${key}`, vars ?? {}) as string
const shellT = i18n.getFixedT(null, 'saiShell')
const TOPICS_PER_DOMAIN = 6
const SEEN_AFTER_MS = 1000
const REACT_PAGES = new Set(['lib', 'shelf', 'src', 'intake', 'reorg', 'refined', 'self', 'chats', 'settings'])
const KNOWLEDGE_JOBS = new Set<JobEnded['job']>(['grow', 'import', 'reorganise', 'handbook'])
const LIBRARY_PAGES: ReadonlySet<string> = new Set(['lib', 'shelf', 'src', 'intake', 'reorg', 'refined'])

type Loaded = {
  ix: KnowledgeIndex | null
  links: WorldLink[]
  unknowns: WorldUnknown[]
  districts: Record<string, WorldDistrict> | null
  together: Together | null
  you: YouClaim[] | null
  claims: TopicClaim[] | null
  graphNodes: StockGraphNode[] | null
  refs: Map<string, string>
  libraryEmpty: boolean
  canon: Map<string, string>
  seq: number
}

/** The last answer of each read behind the map. */
type Reads = {
  universe: PersonalUniverseView | null
  graph: PersonalWorldGraph | null
  sources: LibrarySource[] | null
} & Pick<Loaded, 'links' | 'unknowns' | 'districts' | 'together' | 'you' | 'claims'>
const NO_READS: Reads = { universe: null, graph: null, sources: null, links: [], unknowns: [], districts: null, together: null, you: null, claims: null }

function settled<T, U>(read: PromiseSettledResult<T>, before: U): T | U {
  return read.status === 'fulfilled' ? read.value : before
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

function moveLookup(data: Loaded, topics: Set<string>, lib: LibraryStore) {
  return {
    concept: (id: string) => {
      const c = data.ix?.concept.get(id)
      return c && { name: c.label, go: topics.has(id) ? `topic:rc_${id}` : null }
    },
    domain: (id: string) => {
      const d = data.ix?.domain.get(id)
      return d && !d.unplaced ? { name: d.label, go: `district:${id}` } : undefined
    },
    source: (ref: string) => {
      const id = data.refs.get(ref)
      const src = id ? lib.sources?.find((x) => x.id === id) : undefined
      return id ? { name: src?.title ?? '', go: `src:${routeKey(id)}` } : undefined
    },
  }
}

function todayHTML(letter: LetterState, moves: ChangeRow[] | null, data: Loaded, topics: Set<string>, lib: LibraryStore, standing: StandingState | null) {
  const linked = moves ? resolveChanges(moves, moveLookup(data, topics, lib)) : null
  const importFirst = data.libraryEmpty ? importFirstHTML() : ''
  return `<div id="v84r-today" class="v84r-real">${pausedBlock(standing)}${weekBlock(letter, linked)}${importFirst}</div>`
}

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
  const tRef = useRef(t)
  useLayoutEffect(() => {
    unplacedRef.current = unplacedLabel
    tRef.current = t
  })

  const conv = useConversation()
  const toast = useToast()
  const { openThread, startNewThread, submit, threadId, askAbout } = conv
  const rootRef = useRef<HTMLDivElement>(null)
  const drawn = useRef<ChildNode[]>([])
  const engine = useRef<ReplicaHandle | null>(null)
  const trail = useRef<ReplicaTrail | undefined>(undefined)
  const [data, setData] = useState<Loaded | null>(null)
  const [page, setPage] = useState<string | null>(null)
  const [host, setHost] = useState<HTMLElement | null>(null)
  const panelRef = useRef<HTMLElement | null>(null)
  const [firstRun, setFirstRun] = useFirstRun()
  const [reloadData, setReloadData] = useState(0)
  // A re-read that fails leaves its part of the map as it was.
  const reads = useRef<Reads>(NO_READS)
  // The first read of the knowledge failed: the map would be drawn from nothing, so the loading screen turns into an error.
  const [loadFailed, setLoadFailed] = useState(false)
  const [letter, setLetter] = useState<LetterState>('loading')
  const letterRef = useRef<LetterState>(letter)
  useLayoutEffect(() => { letterRef.current = letter })
  // Rows for this letter object only. A different letter, or a read that has not settled, shows nothing so the page does not invent an empty week.
  const [fetchedMoves, setFetchedMoves] = useState<{ letter: LetterState; rows: ChangeRow[] } | null>(null)
  const moves = fetchedMoves?.letter === letter ? fetchedMoves.rows : null
  const movesRef = useRef<ChangeRow[] | null>(null)
  useLayoutEffect(() => { movesRef.current = moves })
  const standing = useStanding()
  const standingRef = useRef<StandingState | null>(null)
  useLayoutEffect(() => { standingRef.current = standing })
  useEffect(() => {
    if (typeof letter === 'string' || !letter.through) return
    let cancel = false
    void runtimeChanges({ since: letter.since || undefined, until: letter.through }).then(
      (rows) => { if (!cancel) setFetchedMoves({ letter, rows }) },
      () => { if (!cancel) setFetchedMoves(null) },
    )
    return () => { cancel = true }
  }, [letter])
  const letterDrafts = useRef(new Map<number, string>())
  const lib = useLibraryData(i18n.language)
  const libRef = useRef<LibraryStore>(lib)
  useLayoutEffect(() => { libRef.current = lib })
  useEffect(() => {
    if (!page || LIBRARY_PAGES.has(page)) return
    const timer = setTimeout(() => {
      const imp = libRef.current.imports
      if (imp.phase === 'ready' || imp.phase === 'failed') imp.close()
    }, SEEN_AFTER_MS)
    return () => clearTimeout(timer)
  }, [page])
  const regionSig = regionSignature(lib.tree, lib.sources)
  const [libHost, setLibHost] = useState<HTMLElement | null>(null)
  const [libRoute, setLibRoute] = useState<LibraryRoute | null>(null)
  const [selfHost, setSelfHost] = useState<HTMLElement | null>(null)
  const rejectedLinks = useRef(new Set<string>())
  const [conceptEl] = useState(() => document.createElement('div'))
  const [conceptId, setConceptId] = useState<string | null>(null)
  const [conceptNotice, setConceptNotice] = useState<{ id: string; text: string } | null>(null)
  const [conceptHeld, setConceptHeld] = useState(false)
  // What to open once the data read at `seq` has started: a concept (with its done line, and where to go if it is gone) or a link.
  const openAfterStart = useRef<{ seq: number; cid?: string; done?: string; gone?: string; link?: string } | null>(null)
  const reloadRef = useRef(reloadData)
  useLayoutEffect(() => { reloadRef.current = reloadData })
  const reloadThenOpen = useCallback((what: { cid?: string; done?: string; gone?: string; link?: string }) => {
    const seq = reloadRef.current + 1
    reloadRef.current = seq
    openAfterStart.current = { ...what, seq }
    setReloadData(seq)
  }, [])
  const conceptRouteRef = useRef<(cid: string) => string>(() => 'city')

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
  const place: Place = { page, source: page === 'src' && libRoute?.source ? routeId(libRoute.source) : null, region: page === 'shelf' && libRoute?.shelf ? routeId(libRoute.shelf) : null, thread: threadId ?? null }
  const placeRef = useRef(place)
  useLayoutEffect(() => { placeRef.current = place })
  useEffect(() => {
    // shortcut: compares the runtime's clock with this browser's; send the runtime's time with the replay once the
    // runtime runs on another machine.
    const since = Math.floor(Date.now() / 1000) * 1000
    const heard = new Set<string>()
    // A growing turn names the star map once per page load (SAI-567): the first growth ending that would show a
    // note keeps it, later ones refresh the map without one and count as seen, so a reload's replay stays quiet.
    let growNote = ''
    return watchJobEvents((job) => {
      const growth = job.job === 'grow' && job.result === 'done'
      const quiet = growth && growNote !== '' && growNote !== job.id
      if (growth && !growNote && !onJobScreen(job.open, placeRef.current) && !readSeen().jobs.includes(job.id)) growNote = job.id
      if (!quiet) setEnded((prev) => prev.some((j) => j.id === job.id) ? prev : [...prev, job].slice(-20))
      if (quiet || onJobScreen(job.open, placeRef.current)) {
        setSeen(writeSeen({ jobs: [job] }))
      }
      if (job.result === 'done' && KNOWLEDGE_JOBS.has(job.job) && !heard.has(job.id) && Date.parse(job.at) >= since) {
        heard.add(job.id)
        // The Library too: an organise run's proposals decide whether its ending can still be opened.
        window.dispatchEvent(new Event('sai:library'))
      }
    })
  }, [])
  const threads = conv.threadsState.kind === 'ready' ? conv.threads : null
  const unseen = unseenOf(letter, seen, ended.filter((j) => canOpen(j.open, lib.sources, threads, j.result === 'done' && lib.sources ? lib.proposals : null)))
  const orb = orbState(conv, unseen)
  const [orbKey, orbVars] = orbLine(orb, unseen)
  const orbText = T(`orb.${orbKey}`, orbVars)
  const orbTo = orbGo(orb, unseen)
  const orbRef = useRef({ orb, orbText, orbTo })
  useLayoutEffect(() => { orbRef.current = { orb, orbText, orbTo } })
  useEffect(() => { engine.current?.setOrb(orb, orbText, orbTo) }, [orb, orbText, orbTo])
  useEffect(() => {
    if (!data || !onToday) return
    const timer = setTimeout(() => {
      const what = { letter: onToday ? letter : undefined }
      if (JSON.stringify(markSeen(seen, what)) !== JSON.stringify(seen)) setSeen(writeSeen(what))
    }, SEEN_AFTER_MS)
    return () => clearTimeout(timer)
  }, [onToday, letter, data, seen])
  const hereKey = unseen.jobs.filter((j) => onJobScreen(j.open, place)).map((j) => j.id).join(' ')
  useEffect(() => {
    if (!hereKey) return
    const ids = new Set(hereKey.split(' '))
    const timer = setTimeout(() => {
      setSeen(writeSeen({ jobs: ended.filter((j) => ids.has(j.id)) }))
    }, SEEN_AFTER_MS)
    return () => clearTimeout(timer)
  }, [hereKey, ended])

  const [started, setStarted] = useState({ data, regionSig })
  const held = started.data !== null && (conceptHeld || (page !== null && REACT_PAGES.has(page)))
  const stale = started.data === data && started.regionSig === regionSig ? null : { data, regionSig }
  const staleRef = useRef(stale)
  useLayoutEffect(() => { staleRef.current = stale })
  // The first drawing also waits for the Library read: a map drawn without it is drawn a second time when it arrives.
  const libRead = lib.tree !== null || lib.failed
  useEffect(() => {
    if (held || (started.data === null && !libRead) || (started.data === data && started.regionSig === regionSig)) return
    let alive = true
    void (engine.current?.idle() ?? Promise.resolve()).then(() => { if (alive) setStarted({ data, regionSig }) })
    return () => { alive = false }
  }, [held, libRead, data, regionSig, started])

  useEffect(() => { void runtimeProviderCheckAll().catch(() => undefined) }, [])

  useEffect(() => {
    let alive = true
    void Promise.allSettled([runtimeUniverse(), runtimeWorldGraph(), runtimeLibrarySources(), runtimeWorldLinks(), runtimeWorldUnknowns(), runtimeWorldDistricts(), runtimeTogether(), loadYouClaims(), runtimeLibraryClaims(true)]).then(([u, g, s, k, q, z, o, y, cl]) => {
      if (!alive) return
      const last = reads.current
      const got: Reads = {
        universe: settled(u, last.universe), graph: settled(g, last.graph),
        sources: s.status === 'fulfilled' ? s.value.sources : last.sources,
        links: settled(k, last.links), unknowns: settled(q, last.unknowns), districts: settled(z, last.districts),
        together: settled(o, last.together), you: settled(y, last.you),
        claims: cl.status === 'rejected' ? last.claims : Array.isArray(cl.value.claims) ? cl.value.claims : null,
      }
      reads.current = got
      setLoadFailed(u.status === 'rejected')
      const { universe, graph } = got
      const libSources = got.sources ?? []
      const listed = new Set(universe?.candidates.map((c) => c.id))
      const wide = universe && graph ? { ...universe, candidates: [...universe.candidates, ...(graph.knowledge_nodes ?? []).filter((n) => !listed.has(n.id))] } : universe
      const ix = wide ? buildKnowledgeIndex({
        universe: wide, graph, unplacedLabel: '',
        sourceNames: sourceNames(libSources),
      }) : null
      const next: Loaded = {
        ix,
        links: got.links,
        unknowns: got.unknowns,
        districts: got.districts,
        together: got.together,
        you: got.you,
        claims: got.claims,
        refs: refIndex(libSources),
        graphNodes: graph && Array.isArray(graph.knowledge_nodes) ? graph.knowledge_nodes : null,
        libraryEmpty: got.sources?.length === 0,
        canon: new Map((wide?.candidates ?? []).filter((c) => c.kind === 'CONCEPT').flatMap((c) => {
          const pid = typeof c.payload?.id === 'string' ? c.payload.id : ''
          return pid ? [[c.id, c.id], [pid, c.id]] as [string, string][] : [[c.id, c.id]] as [string, string][]
        })),
        seq: reloadData,
      }
      setData(universe ? next : null)
    })
    return () => { alive = false }
  }, [reloadData])

  useEffect(() => {
    let alive = true
    const refresh = () => {
      void runtimeLibraryClaims(true).then((body) => {
        if (!alive) return
        const next = Array.isArray(body.claims) ? body.claims : null
        reads.current = { ...reads.current, claims: next }
        setData((prev) => {
          if (!prev || claimStamp(prev.claims) === claimStamp(next)) return prev
          return { ...prev, claims: next }
        })
      }, () => undefined)
    }
    const reread = () => setReloadData((n) => n + 1)
    window.addEventListener(CLAIMS_CHANGED_EVENT, refresh)
    window.addEventListener('sai:library', reread)
    return () => {
      alive = false
      window.removeEventListener(CLAIMS_CHANGED_EVENT, refresh)
      window.removeEventListener('sai:library', reread)
    }
  }, [])

  useLayoutEffect(() => { engine.current?.relabelDomain(UNPLACED, unplacedLabel); engine.current?.relabel() }, [unplacedLabel, i18n.language])
  useEffect(() => { engine.current?.redrawTimeline() }, [lib.sources, lib.proposals])

  const fetchLetter = useCallback((retry: boolean) => runtimeLetter(retry).then(setLetter, () => setLetter('error')), [])
  const loadLetter = useCallback((retry: boolean) => {
    setLetter('loading')
    void fetchLetter(retry)
  }, [fetchLetter])
  useEffect(() => { void fetchLetter(false) }, [fetchLetter])
  const topicsRef = useRef(new Set<string>())
  useEffect(() => {
    const parts = renderLetter(letter, letterDrafts.current)
    const props = rootRef.current?.querySelector('#v84r-lprops')
    const body = rootRef.current?.querySelector('#v84r-letter')
    if (props) props.innerHTML = parts.props
    if (body) body.innerHTML = parts.html
    const today = rootRef.current?.querySelector('#v84r-today')
    const shown = data
    if (today && shown) today.outerHTML = todayHTML(letter, moves, shown, topicsRef.current, libRef.current, standing)
  }, [letter, moves, data, lib.sources, standing])

  const [pendingSend, setPendingSend] = useState<{ text: string } | null>(null)
  const sentRef = useRef<{ text: string } | null>(null)
  useEffect(() => {
    if (pendingSend === null || threadId !== null || sentRef.current === pendingSend) return
    sentRef.current = pendingSend
    void submit(pendingSend.text)
  }, [pendingSend, threadId, submit])

  const actions = useRef({ openThread, startNewThread, askAbout })
  useLayoutEffect(() => { actions.current = { openThread, startNewThread, askAbout } })

  useLayoutEffect(() => {
    const root = rootRef.current
    const { data } = started
    if (!data || !root) return
    drawn.current.forEach((node) => node.remove())
    const fresh = document.createElement('template')
    fresh.innerHTML = MARKUP
    drawn.current = [...fresh.content.childNodes]
    root.prepend(fresh.content)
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
    const linked = new Map<string, number>()
    for (const l of links) for (const id of [l.from, l.to]) linked.set(id, Math.max(linked.get(id) ?? 0, l.cross ? 2 : 1))
    const after = openAfterStart.current && data.seq >= openAfterStart.current.seq ? openAfterStart.current : null
    const afterCid = after?.cid === undefined ? null : data.canon.get(after.cid) ?? after.cid
    if (afterCid) linked.set(afterCid, 3)
    const perRegion = ix ? regionConcepts(ix) : null
    const domains = mapSkeleton((ix?.domains ?? []).map((d) => {
      const all = perRegion?.get(d.id) ?? []
      const ranked = pickConceptsForMap(all, all.length, linked).map((c) => ({
        id: c.id, label: c.label, n: c.sources.length, home: c.domainId === d.id,
        alsoIn: c.regions.filter((id) => id !== d.id).flatMap((id) => ix?.domain.get(id)?.label ?? []),
      }))
      return {
        id: d.id, label: d.label, unplaced: d.unplaced, count: all.length,
        concepts: ranked.slice(0, TOPICS_PER_DOMAIN), more: ranked.slice(TOPICS_PER_DOMAIN),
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
    const topics = new Set(stocked.flatMap((d) => [...d.concepts, ...d.more].flatMap((c) => (c.kind === 'concept' ? [c.id] : []))))
    topicsRef.current = topics
    const now = new Date()
    const adapter: ReplicaAdapter = {
      dev: DEV_MODE,
      text: T,
      get dateline() { return dateline(now) },
      get greeting() { return greetingFor(now.getHours()) },
      get todayHTML() { return todayHTML(letterRef.current, movesRef.current, data, topics, libRef.current, standingRef.current) },
      letter: () => {
        const parts = renderLetter(letterRef.current, letterDrafts.current)
        return { props: `<div id="v84r-lprops">${parts.props}</div>`, html: `<div id="v84r-letter">${parts.html}</div>` }
      },
      domains: stocked,
      conceptLinks: links.map((l) => ({ ...l, sources: l.sources.map(sourceGo) })),
      rejectLink: async (id) => {
        try {
          await runtimeRejectCandidate(id, 'rejected on the star map')
        } catch (error) {
          // Decided elsewhere: read the map again and show the link as it is now, since a retry would fail the same way.
          if ((error as { code?: string }).code !== 'already_decided') throw error
          reloadThenOpen({ link: id })
          return
        }
        rejectedLinks.current.add(id)
      },
      confirmLink: async (id, revision) => {
        try {
          await runtimeConfirmCandidate(id, revision)
        } catch (error) {
          if ((error as { code?: string }).code !== 'already_decided' && (error as { code?: string }).code !== 'revision_conflict') throw error
          reloadThenOpen({ link: id })
        }
      },
      rejectRegion: async (id) => {
        await runtimeRejectRegion(id, 'rejected on the star map')
        window.dispatchEvent(new Event('sai:library'))
      },
      decideLearned: async (item, action) => {
        if (item.kind === 'region') {
          if (action === 'reject') await runtimeRejectRegion(item.id, 'rejected on the weekly review')
        } else if (action === 'confirm') await runtimeConfirmCandidate(item.id, item.revision)
        else await runtimeRejectCandidate(item.id, 'rejected on the weekly review')
        window.dispatchEvent(new Event('sai:library'))
      },
      placements: {
        moveOut: async (placementId) => {
          await runtimeDetachPlacement(placementId, 'moved out on the weekly review')
          window.dispatchEvent(new Event('sai:library'))
        },
        acceptGroup: async (name) => {
          await runtimeLibraryAcceptGroup(name)
          window.dispatchEvent(new Event('sai:library'))
        },
      },
      links: data.links,
      unknowns: data.unknowns,
      districts: data.districts,
      get together() { return togetherLabel(data.together, tRef.current) },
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
      openConcept: (id) => { void engine.current?.go(conceptRouteRef.current(data.canon.get(id) ?? id)) },
      newChat: () => actions.current.startNewThread(),
      send: (text, subject) => {
        const about = subjectContext(subject, libRef.current, (id) => ix?.concept.get(id)?.sources.flatMap((s) => data.refs.get(s.id) ?? []))
        void engine.current?.go('doc:chats').then(() => {
          actions.current.startNewThread()
          if (about) actions.current.askAbout(about, '')
          setPendingSend({ text })
        })
      },
      search: openGlobalSearch,
      startTour: () => setFirstRun(true),
      stale: () => staleRef.current !== null,
      restart: () => { const next = staleRef.current; if (next) setStarted(next) },
      onView: (shown) => {
        setPage(shown)
        setOnToday(shown === 'letter')
      },
      onTheme: () => undefined,
      weekly: { load: (week) => runtimeWeeklyReview(week), write: runtimeWriteWeeklySummary },
      library: {
        mount: (el, route) => { setLibHost(el); setLibRoute(route) },
        crumbs: (route) => crumbs(route, { tree: libRef.current.tree, source: libRef.current.source }, shellT),
        gone: (route) => gone(route, libRef.current),
        around: (route) => around(route, { tree: libRef.current.tree, sources: libRef.current.sources, failed: libRef.current.failed }),
        staged: () => (libRef.current.sources ?? []).filter((x) => !x.active).length,
        proposals: () => libRef.current.proposals.length,
        reorgLabel: () => shellT('library.reorg'),
      },
      self: { mount: setSelfHost },
      you: data.you,
      // Weekly review lists openable change rows through the same resolve path.
      timeline: {
        resolve: (rows) => resolveChanges(rows, moveLookup(data, topics, libRef.current)),
      },
    }
    const handle = startReplica(root, adapter, trail.current)
    const onLetterClick = (e: Event) => {
      const target = e.target as HTMLElement
      const state = letterRef.current
      if (target.closest('[data-letter-retry]')) { loadLetter(state !== 'error'); return }
      const sent = target.closest<HTMLElement>('.v84r-lsent')
      const answer = target.closest<HTMLButtonElement>('[data-letter-answer]')
      if (answer && typeof state !== 'string') { void submitAnswer(answer, state.date).then((next) => { if (next) setLetter(next) }); return }
      if (!sent || typeof state === 'string') return
      const holder = sent.closest('.para, .insight, .ask')
      const basis = holder?.matches('.para') ? holder.nextElementSibling : holder?.querySelector('.v84r-basis')
      if (!(basis instanceof HTMLElement)) return
      const refs = sent.dataset.refs ?? ''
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
    handle.setOrb(orbRef.current.orb, orbRef.current.orbText, orbRef.current.orbTo)
    conceptRouteRef.current = (cid) => conceptRoute(ix, topics, cid)
    if (after) {
      openAfterStart.current = null
      if (after.link) void handle.go(`link:${after.link}`)
      else if (afterCid && ix?.concept.has(afterCid)) {
        if (after.done) setConceptNotice({ id: afterCid, text: after.done })
        void handle.go(conceptRoute(ix, topics, afterCid))
      } else {
        if (after.done) toast(after.done)
        void handle.go(after.gone ?? 'city')
      }
    }
    panelRef.current = root.querySelector<HTMLElement>('#v84r-panel')
    setHost(panelRef.current)

    return () => {
      root.removeEventListener('click', onLetterClick)
      root.removeEventListener('keydown', onLetterKey)
      root.removeEventListener('input', onLetterDraft)
      trail.current = handle.destroy()
      engine.current = null
      panelRef.current = null
      setHost(null)
      setLibHost(null)
      setSelfHost(null)
      setConceptId(null)
    }
  }, [started, loadLetter, setFirstRun, conceptEl, reloadThenOpen, toast])

  const onPage = page === 'chats' || page === 'settings'
  useEffect(() => {
    if (panelRef.current) panelRef.current.hidden = !onPage
  }, [host, onPage])

  const openChatPage = useCallback(() => { void engine.current?.go('doc:chats') }, [])
  const openChatThread = useCallback(async (id: string) => {
    openChatPage()
    return openThread(id)
  }, [openThread, openChatPage])
  const askSource = useCallback((source: { id: string; title: string; summary: string }) => {
    askAbout({ type: 'source', id: source.id, label: source.title, summary: source.summary }, source.title)
    openChatPage()
  }, [askAbout, openChatPage])
  const atlas = useMemo(() => new Set(mapSkeleton((data?.ix?.domains ?? []).filter((d) => !d.unplaced).map((d) => ({ id: d.id, label: d.label, count: 0, concepts: [] })), lib.tree, null, '').filter((d) => !d.unplaced).map((d) => d.id)), [data?.ix, lib.tree])
  const libCtx = useMemo(() => ({ lib, atlas, onAsk: askSource }), [lib, atlas, askSource])
  const libraryDrawn = useCallback(() => engine.current?.libraryDrawn(), [])

  const conceptChanged = useCallback((cid: string, done: string, gone?: string) => reloadThenOpen({ cid, done, gone }), [reloadThenOpen])
  const noticeShown = useRef(false)
  useEffect(() => {
    if (!conceptNotice) { noticeShown.current = false; return }
    if (page === 'topic' && conceptId === conceptNotice.id) noticeShown.current = true
    else if (noticeShown.current) setConceptNotice(null)
  }, [conceptNotice, page, conceptId])
  const goRoute = (route: string) => {
    const cut = route.indexOf(':')
    const [kind, id] = [route.slice(0, cut), route.slice(cut + 1)]
    if (kind !== 'concept' && kind !== 'link') return route
    const known = kind === 'link' ? started.data?.ix?.relations.some((r) => r.id === id) : started.data?.canon.has(id)
    // A proposal made after the data was read (another tab, a job): read again, then open it on the new map.
    if (!known) { reloadThenOpen(kind === 'link' ? { link: id } : { cid: id }); return 'city' }
    return kind === 'link' ? route : conceptRouteRef.current(started.data?.canon.get(id) ?? id)
  }
  const pageBody = page === 'chats' ? <ChatView conv={conv} onComposerFocusChange={() => undefined} />
    : page === 'settings' ? <SettingsView onReplayFirstRun={() => setFirstRun(true)} />
    : null

  return <OpenAnswerProvider openThread={openChatThread}><AttachmentsProvider value={conv.attachments}><ResearchProvider value={conv.research}><LibrarySourceContext value={lib.source}>
    {data && started.data
      ? <div ref={rootRef} className="v84r v84-workspace" data-map={(!lib.tree && !lib.failed) || data.seq !== reloadData ? 'loading' : stale === null ? 'current' : held ? 'held' : 'restarting'} />
      : <div className="v84r v84-workspace v84r-loading" data-theme={storedTheme()}>
        {loadFailed && !data
          ? <><p role="alert">{T('workspace.failed')}</p><Button onClick={() => { setLoadFailed(false); setReloadData((n) => n + 1); lib.refresh() }}>{T('workspace.retry')}</Button></>
          : <><span className="orbx m"><i className="core" /></span><p role="status">{T('workspace.loading')}</p></>}
      </div>}
    {host && pageBody && createPortal(<div className="v84r-panelwrap"><div className="v84r-panelbody">{pageBody}</div></div>, host)}
    {selfHost && createPortal(<Suspense fallback={null}><AboutYouView onStart={() => setFirstRun(true)} onOpenSettings={() => { void engine.current?.go('doc:settings') }} /></Suspense>, selfHost)}
    {libHost && libRoute && <Library host={libHost} route={libRoute} ctx={libCtx} onDrawn={libraryDrawn} />}
    {firstRun && <FirstRun onDone={(review) => { setFirstRun(false); setReloadData((n) => n + 1); lib.refresh(); if (review) void engine.current?.go('doc:self') }} />}
    {conceptId && started.data?.ix && createPortal(<ConceptPanel key={conceptId} cid={conceptId} ix={started.data.ix} notice={conceptNotice?.id === conceptId ? conceptNotice.text : null} onChanged={conceptChanged} onHold={setConceptHeld} />, conceptEl)}
    {host && <DeepLinks onThread={(id) => { void openThread(id).then((ok) => { if (ok) openChatPage() }) }} onGo={(route) => { void engine.current?.go(goRoute(route)) }} />}
    {DEV_MODE && <DataVolumeSwitch />}
  </LibrarySourceContext></ResearchProvider></AttachmentsProvider></OpenAnswerProvider>
}

function DeepLinks({ onThread, onGo }: { onThread: (id: string) => void; onGo: (route: string) => void }) {
  const { key } = useLocation()
  const openThreadLink = useEffectEvent(onThread)
  const goLink = useEffectEvent(onGo)
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const thread = params.get('thread')
    const knowledge = params.get('view') === 'knowledge'
    const go = params.get('go')
    if (!thread && !knowledge && !go) return
    params.delete('thread')
    params.delete('go')
    if (knowledge) params.delete('view')
    const rest = params.toString()
    const back = history.state?.usr?.back as { state: unknown; url: string } | undefined
    history.replaceState(back ? back.state : history.state, '', back?.url ?? window.location.pathname + (rest ? `?${rest}` : '') + window.location.hash)
    if (thread) openThreadLink(thread)
    if (go) goLink(go)
    else if (knowledge) goLink('city')
  }, [key])
  return null
}

const Library = memo(function Library({ ctx, ...rest }: Omit<Parameters<typeof LibraryHost>[0], 'ctx'> & { ctx: Omit<LibraryContext, 'onOpenAnswer'> }) {
  const onOpenAnswer = useOpenAnswer()
  const full = useMemo(() => ({ ...ctx, onOpenAnswer }), [ctx, onOpenAnswer])
  return <LibraryHost {...rest} ctx={full} />
})


export function SaiWorkspace() { return <ToastProvider><Frame /></ToastProvider> }
