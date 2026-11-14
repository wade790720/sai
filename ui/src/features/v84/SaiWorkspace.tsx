import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import i18n from '../../i18n'
import { runtimeActivityYear, runtimeChanges, runtimeDaily, runtimeLetter, runtimeLibraryClaims, runtimeLibrarySources, runtimeProviderCheckAll, runtimeRejectCandidate, runtimeSetDomainAutomation, runtimeTogether, runtimeUniverse, runtimeWeeklyReview, runtimeWorldDistricts, runtimeWorldGraph, runtimeWorldHistory, runtimeWorldLinks, runtimeWorldUnknowns, runtimeWriteWeeklySummary, CLAIMS_CHANGED_EVENT, type ConversationThread, type Together, type TopicClaim, type WorldDistrict, type WorldLink, type WorldSnapshot, type WorldUnknown } from '../../lib/runtimeApi'
import { useConversation } from '../home/useConversation'
import { AttachmentsProvider } from '../home/attachments/useAttachments'
import { ResearchProvider } from '../home/ResearchPanel'
import { ChatView } from '../sai-home/chat/ChatView'
import { HighlightProvider } from '../sai-home/highlight/HighlightStore'
import { HighlightInspector } from '../sai-home/highlight/Inspector'
import { KnowledgeView } from '../sai-home/knowledge/KnowledgeView'
import { buildKnowledgeIndex, sourceNames, UNPLACED, type KnowledgeIndex, type KSource } from '../sai-home/knowledge/model'
import { SettingsView } from '../sai-home/settings/SettingsView'
import { ReviewView } from '../sai-home/self/ReviewView'
import { AboutYouView } from '../sai-home/self/AboutYouView'
import { loadYouClaims, type YouClaim } from '../sai-home/self/claims'
import { FirstRun } from '../sai-home/onboarding/FirstRun'
import { useFirstRun } from '../sai-home/onboarding/useFirstRun'
import { ToastProvider } from '../sai-home/shell/Toast'
import { localDate } from '../sai-home/daily/model'
import { isKnowledge } from '../sai-home/shell/useHomeLive'
import { openGlobalSearch } from '../search/openGlobalSearch'
import { aggregateDomainStock, conceptsForStock, type StockGraphNode } from './replica/domainStock'
import { conceptLinks, regionConcepts } from './replica/conceptLinks'
import { startReplica, type LibraryRoute, type ReplicaAdapter, type ReplicaHandle, type ReplicaPanel } from './replica/engine'
import { LibraryHost } from './library/LibraryScreens'
import { DataVolumeSwitch } from './DataVolumeSwitch'
import { MOCK_AVAILABLE, readShowMock, saveShowMock, ShowMockContext } from './mock'
import { around, crumbs, mapSkeleton, pickConceptsForMap, placeOf, refIndex, regionSignature, routeKey } from './library/model'
import { useLibraryData, type LibraryStore } from './library/useLibraryData'
import { MARKUP } from './replica/markup'
import { resolveChanges } from './timeline'
import { togetherLabel } from './together'
import { basisHTML, renderLetter, submitAnswer, type LetterState } from './letter'
import '../sai-home/shell/sai-home-next.css'
import './replica/replica.css'
import './workspace.css'

const T = (key: string, vars?: Record<string, unknown>) => i18n.t(`saiWorkspace:${key}`, vars ?? {}) as string
const shellT = i18n.getFixedT(null, 'saiShell')
const currentLanguage = () => i18n.language
const PANEL_TITLE: Record<ReplicaPanel, string> = { chat: 'docName.chats', settings: 'index.row.settings.title', knowledge: 'index.row.knowledge.title', review: 'nav.pendingReview' }
const TOPICS_PER_DOMAIN = 6
/** The timeline first loads this many local days, today included. */
const TIMELINE_DAYS = 30

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] ?? c)
const real = () => `<em class="v84r-realchip">${T('chip.real')}</em>`

type Loaded = {
  ix: KnowledgeIndex | null
  week: Awaited<ReturnType<typeof runtimeActivityYear>> | null
  daily: Awaited<ReturnType<typeof runtimeDaily>> | null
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
  const section = (title: string, inner: string) => `<h3 class="sh">${title} ${real()}</h3>${inner}`
  const rows = (items: string[], empty: string, next = '') => items.length ? `<ul class="srcs">${items.join('')}</ul>` : `<p class="empty">${empty}</p>${next ? `<p class="empty">${next}</p>` : ''}`
  const failed = `<p class="empty">${T('letter.failed')}</p>`
  const week = data.week === null ? failed : rows(
    data.week.filter((d) => d.captures || d.plan_confirmed || d.reviewed || d.rest).map((d) => {
      const what = [d.captures ? T('today.captures', { count: d.captures }) : '', d.plan_confirmed ? T('today.planConfirmed') : '', d.reviewed ? T('today.reviewed') : '', d.rest ? T('today.restDay') : ''].filter(Boolean).join(' · ')
      return `<li><b>${esc(what)}</b><span>${esc(d.date)}</span></li>`
    }), T('today.noWeek'))
  const plan = data.daily === null ? failed : rows(
    (data.daily.plan?.items ?? []).map((item) => `<li><b>${item.done ? '✓ ' : ''}${esc(item.text)}</b><span>${esc(item.why ?? '')}</span></li>`),
    data.daily.plan?.status === 'REST' ? T('today.rest') : T('today.noPlan'),
    data.daily.plan?.status === 'REST' ? '' : `<a class="lnk" href="/legacy">${T('today.planInLegacy')}</a>`)
  const pending = data.pending === null ? failed : rows(
    data.pending.map((p) => topics.has(p.id)
      ? `<li><a data-go="topic:rc_${esc(p.id)}">${esc(p.title)}</a><span>${T('today.candidate')}</span></li>`
      : `<li><b>${esc(p.title)}</b><span>${T('today.candidate')}</span></li>`),
    T('today.noPending'))
  const importFirst = data.libraryEmpty ? `<p class="empty"><a class="lnk" data-go="doc:lib">${T('map.importFirst')}</a></p>` : ''
  return `<div class="v84r-real">${section(T('today.thisWeek'), week)}${section(T('today.plan'), plan)}${section(T('today.pending'), pending)}${importFirst}</div>`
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
  const engine = useRef<ReplicaHandle | null>(null)
  const [data, setData] = useState<Loaded | null>(null)
  const [panel, setPanel] = useState<ReplicaPanel | null>(null)
  const [host, setHost] = useState<HTMLElement | null>(null)
  const [firstRun, setFirstRun] = useFirstRun()
  // First run writes context and sources; bumping this reloads what 今天 shows.
  const [reloadData, setReloadData] = useState(0)
  const [showMock, setShowMock] = useState(readShowMock)
  // The letter may wait on a model, so it loads apart from the page and is patched in when it arrives.
  const [letter, setLetter] = useState<LetterState>('loading')
  const letterRef = useRef<LetterState>(letter)
  letterRef.current = letter
  const letterDrafts = useRef(new Map<number, string>())
  const threads = useRef<ConversationThread[]>([])
  threads.current = conv.threads
  const lib = useLibraryData(i18n.language)
  // The engine reads the library synchronously (breadcrumb, ⌘K, star map), so it reads the latest copy.
  const libRef = useRef<LibraryStore>(lib)
  libRef.current = lib
  // A new region, a moved source or a changed refined document restarts the map. Essence reads do not, because they leave both alone.
  const regionSig = regionSignature(lib.tree, lib.sources)
  const [libHost, setLibHost] = useState<HTMLElement | null>(null)
  const [libRoute, setLibRoute] = useState<LibraryRoute | null>(null)
  const [selfHost, setSelfHost] = useState<HTMLElement | null>(null)
  // Links the person rejected here; the universe drops them on its next read.
  const rejectedLinks = useRef(new Set<string>())

  useEffect(() => { void runtimeProviderCheckAll().catch(() => undefined) }, [])

  useEffect(() => {
    let alive = true
    const today = localDate(new Date())
    // scope=library is this runtime's ClaimStore. Personal Context is a separate scope and is not read here.
    void Promise.allSettled([runtimeUniverse(), runtimeWorldGraph(), runtimeLibrarySources(), runtimeActivityYear(7), runtimeDaily(today), runtimeWorldLinks(), runtimeWorldUnknowns(), runtimeWorldDistricts(), runtimeWorldHistory(), runtimeTogether(), loadYouClaims(), runtimeLibraryClaims(true)]).then(([u, g, s, w, d, k, q, z, h, o, y, cl]) => {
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
        daily: d.status === 'fulfilled' ? d.value : null,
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
    if (!data || !root) return
    // The engine changes its markup as it runs, so every start begins from a fresh copy.
    root.innerHTML = MARKUP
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
      mock: showMock,
      dev: import.meta.env.DEV,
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
      threads: () => threads.current.map((th) => ({ id: th.id, title: th.title || T('chats.untitled'), when: when(th.updated_at) })),
      openChat: (id) => { void actions.current.openThread(id); setPanel('chat') },
      send: (text) => {
        void engine.current?.go('doc:chats').then(() => {
          actions.current.startNewThread()
          setPendingSend(text)
          setPanel('chat')
        })
      },
      search: openGlobalSearch,
      startTour: () => setFirstRun(true),
      openPanel: (kind) => setPanel(kind),
      onView: () => setPanel(null),
      onTheme: () => undefined,
      weekly: { load: (week) => runtimeWeeklyReview(week), write: runtimeWriteWeeklySummary },
      library: {
        mount: (el, route) => { setLibHost(el); setLibRoute(route) },
        crumbs: (route) => crumbs(route, { tree: libRef.current.tree, source: libRef.current.source }, shellT),
        around: (route) => around(route, { tree: libRef.current.tree, sources: libRef.current.sources }),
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
    setHost(root.querySelector<HTMLElement>('#v84r-panel'))

    root.classList.toggle('showmock', showMock)
    if (MOCK_AVAILABLE) {
      // The engine is built once per setting, so changing it restarts the engine on the same address.
      const mockButton = root.querySelector<HTMLButtonElement>('#bMock')
      mockButton?.setAttribute('aria-pressed', String(showMock))
      if (mockButton) mockButton.onclick = () => { saveShowMock(!showMock); setShowMock(!showMock) }
    } else {
      root.querySelectorAll('[data-dev-only]').forEach((el) => el.remove())
    }
    const realNav = root.querySelector<HTMLElement>('.v84r-realnav')
    if (realNav) realNav.onclick = (e) => {
      const button = (e.target as HTMLElement).closest<HTMLElement>('[data-panel]')
      if (button) setPanel(button.dataset.panel as ReplicaPanel)
    }
    // The engine does not redraw when its page is already showing, so a click on its own navigation closes the panel here.
    const closeOnNav = (e: Event) => {
      const target = e.target as HTMLElement
      if (target.closest('#side .navs:not(.v84r-realnav) .nav, #ladder button, #v84history button')) setPanel(null)
    }
    root.addEventListener('click', closeOnNav, true)
    if (new URLSearchParams(location.search).get('view') === 'settings') setPanel('settings')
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
    }
  }, [data, showMock, loadLetter, setFirstRun, regionSig])

  useEffect(() => {
    if (host) host.hidden = panel === null
  }, [host, panel])

  const openFromHighlight = useCallback(async (id: string) => {
    setPanel('chat')
    return openThread(id)
  }, [openThread])
  const askSource = (source: { id: string; title: string; summary: string }) => {
    conv.askAbout({ type: 'source', id: source.id, label: source.title, summary: source.summary }, source.title)
    setPanel('chat')
  }
  // Region ids drawn on the star map, so a region page links there only when the map has it.
  const atlas = new Set(mapSkeleton((data?.ix?.domains ?? []).filter((d) => !d.unplaced).map((d) => ({ id: d.id, label: d.label, count: 0, concepts: [] })), lib.tree, null, '').filter((d) => !d.unplaced).map((d) => d.id))
  const libraryDrawn = useCallback(() => engine.current?.libraryDrawn(), [])

  const panelBody = panel === 'chat' ? <ChatView conv={conv} onComposerFocusChange={() => undefined} />
    : panel === 'review' ? <ReviewView />
    : panel === 'settings' ? <SettingsView onReplayFirstRun={() => setFirstRun(true)} />
    : panel === 'knowledge' ? <KnowledgeView coreState="idle" morphFrom={null} onHome={() => setPanel(null)} onCrumbs={() => undefined} />
    : null

  return <ShowMockContext.Provider value={showMock}><HighlightProvider openThread={openFromHighlight}><AttachmentsProvider value={conv.attachments}><ResearchProvider value={conv.research}>
    {data
      ? <div ref={rootRef} className="v84r v84-workspace" />
      : <div className="v84r v84-workspace v84r-loading" role="status"><span className="orbx m"><i className="core" /></span><p>{T('workspace.loading')}</p></div>}
    {host && panel && createPortal(
      <div className="v84r-panelwrap" onKeyDown={(e) => { if (e.key === 'Escape') setPanel(null) }}>
        <div className="v84r-panelbar"><b>{T(PANEL_TITLE[panel])}</b><em className="v84r-realchip">{T('chip.real')}</em><button type="button" className="tb" onClick={() => setPanel(null)}>{T('workspace.close')}</button></div>
        <div className="v84r-panelbody">{panelBody}</div>
      </div>, host)}
    {selfHost && createPortal(<AboutYouView onStart={() => setFirstRun(true)} onOpenSettings={() => setPanel('settings')} />, selfHost)}
    {libHost && libRoute && <LibraryHost host={libHost} route={libRoute} ctx={{ lib, atlas, onAsk: askSource }} onDrawn={libraryDrawn} />}
    {firstRun && <FirstRun onDone={(review) => { setFirstRun(false); setReloadData((n) => n + 1); lib.refresh(); if (review) setPanel('review') }} />}
    <HighlightInspector />
    {import.meta.env.DEV && <DataVolumeSwitch />}
  </ResearchProvider></AttachmentsProvider></HighlightProvider></ShowMockContext.Provider>
}

export function SaiWorkspace() { return <ToastProvider><Frame /></ToastProvider> }
