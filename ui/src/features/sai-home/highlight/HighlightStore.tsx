import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import {
  RuntimeHttpError,
  runtimeDeleteHighlight,
  runtimeHighlights,
  runtimeUniverse,
  runtimeUpdateHighlight,
  runtimeWorldGraph,
  type Excerpt,
} from '../../../lib/runtimeApi'
import { buildKnowledgeIndex, HIGHLIGHT_LIMIT, UNPLACED } from '../knowledge/model'
import { useToast } from '../shell/Toast'
import { excerptSource, videoHref } from '../video/model'
import { Flight, type FlightState } from './Flight'
import { onPageReturn, saveErrorKey, type ConceptOption, type DomainOption } from './model'
import type { LiveAnchor } from './Sticky'

export type { ConceptOption, DomainOption } from './model'
export interface SourceRef { thread_id: string; message_id: string; excerpt_id?: string }
/** A request to bring one message (and one mark in it) into view; `seq` makes a repeat count. */
export interface HighlightFocus { messageId: string; excerptId?: string; seq: number }
/** `live` lets the note follow its mark (chat, video); without it the note stays at `rect`. */
export interface HighlightView { id: string; rect: DOMRect; live?: LiveAnchor }
type Patch = Omit<Parameters<typeof runtimeUpdateHighlight>[1], 'expected_revision'>

interface HighlightStore {
  items: Excerpt[]
  loaded: boolean
  concepts: ConceptOption[]
  domains: DomainOption[]
  refresh: () => Promise<void>
  /** Re-read the concepts and domains (after the person made a concept). */
  reloadConcepts: () => Promise<void>
  /** A highlight was just saved: show it, fly it to the Knowledge dock icon, then say +1. */
  landed: (ex: Excerpt, from: DOMRect | null) => void
  patch: (ex: Excerpt, patch: Patch) => Promise<boolean>
  remove: (ex: Excerpt) => Promise<boolean>
  inspecting: string | null
  /** The full side inspector: Knowledge, Ctrl+K / ?highlight= links, and highlights whose source is gone. */
  inspect: (id: string | null) => void
  /** The floating sticky note over a mark or pin on screen (chat, video transcript). */
  viewing: HighlightView | null
  view: (v: HighlightView | null) => void
  focus: HighlightFocus | null
  clearFocus: () => void
  /** Chat: the message in its thread. Video: the in-Sai video page at t_start. Web: the highlight card (its link opens the page). */
  openSource: (src: SourceRef | Excerpt) => void
}

const Ctx = createContext<HighlightStore | null>(null)

// shortcut: loads up to HIGHLIGHT_LIMIT (500) highlights in one call; page through when a person keeps more.

/**
 * The person's highlights for the whole V4 page: the chat marks, the
 * inspector, the recall line and the orbit count all read this one list.
 */
export function HighlightProvider({ children, openThread }: { children: ReactNode; openThread: (threadId: string) => Promise<boolean> }) {
  const { t } = useTranslation('saiHighlight')
  const toast = useToast()
  const [items, setItems] = useState<Excerpt[]>([])
  const [loaded, setLoaded] = useState(false)
  const [concepts, setConcepts] = useState<ConceptOption[]>([])
  const [domains, setDomains] = useState<DomainOption[]>([])
  const [inspecting, setInspecting] = useState<string | null>(null)
  const [viewing, setViewing] = useState<HighlightView | null>(null)
  const [focus, setFocus] = useState<HighlightFocus | null>(null)
  const [flight, setFlight] = useState<FlightState | null>(null)
  // The page hands a new function every render; the store's own functions stay stable.
  const openThreadRef = useRef(openThread)
  useEffect(() => { openThreadRef.current = openThread })

  // Unreachable is already said by the page; marks simply do not draw.
  const refresh = useCallback(
    () => runtimeHighlights({ limit: HIGHLIGHT_LIMIT }).then(setItems, () => undefined).finally(() => setLoaded(true)),
    [],
  )

  // The same concepts and domains the Knowledge map draws; a missing world graph only drops the domains.
  const reloadConcepts = useCallback(
    () => Promise.all([runtimeUniverse(), runtimeWorldGraph().catch(() => null)])
      .then(([universe, graph]) => {
        const index = buildKnowledgeIndex({ universe, graph, highlights: [], unplacedLabel: '' })
        setDomains(index.domains.filter((d) => !d.unplaced).map((d) => ({ id: d.id, label: d.label })))
        setConcepts([...index.concept.values()].map((k) => ({
          id: k.id, label: k.label, confirmed: k.lifecycle === 'CONFIRMED', domainId: k.domainId === UNPLACED ? undefined : k.domainId,
        })))
      })
      .catch(() => undefined),
    [],
  )
  useEffect(() => { void refresh(); void reloadConcepts() }, [refresh, reloadConcepts])
  // Highlights saved from the extension arrive while this tab is in the background.
  useEffect(() => onPageReturn(() => { void refresh() }), [refresh])

  const landed = useCallback((ex: Excerpt, from: DOMRect | null) => {
    setItems((xs) => [ex, ...xs.filter((x) => x.id !== ex.id)])
    const target = document.querySelector('.sn-dock [data-dock="knowledge"]')?.getBoundingClientRect()
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (still || !from || !target) toast(t('landed'))
    else setFlight({ id: ex.id, quote: ex.quote, from, to: { x: target.left + target.width / 2, y: target.top + target.height / 2 } })
  }, [toast, t])

  // A refused write never loses the person's view silently: re-read, then say why.
  const failed = useCallback((err: unknown) => {
    const status = err instanceof RuntimeHttpError ? err.status : 0
    if (status === 409 || status === 404) void refresh()
    // A 404 on one highlight means that highlight is gone; every other failure reads as on save.
    toast(t(status === 404 ? 'error.gone' : saveErrorKey(err)))
  }, [refresh, toast, t])

  const patch = useCallback(async (ex: Excerpt, body: Patch) => {
    try {
      const next = await runtimeUpdateHighlight(ex.id, { expected_revision: ex.revision, ...body })
      setItems((xs) => xs.map((x) => (x.id === next.id ? next : x)))
      return true
    } catch (err) {
      failed(err)
      return false
    }
  }, [failed])

  const remove = useCallback(async (ex: Excerpt) => {
    try {
      await runtimeDeleteHighlight(ex.id, ex.revision)
      setItems((xs) => xs.filter((x) => x.id !== ex.id))
      setInspecting((id) => (id === ex.id ? null : id))
      setViewing((v) => (v?.id === ex.id ? null : v))
      toast(t('deleted'))
      return true
    } catch (err) {
      failed(err)
      return false
    }
  }, [failed, toast, t])

  const navigate = useNavigate()
  const openSource = useCallback((src: SourceRef | Excerpt) => {
    let ref: SourceRef = src as SourceRef
    if ('anchor' in src) {
      const at = excerptSource(src)
      // `seek` makes a repeat link to the same second seek again.
      if (at?.kind === 'video') return void navigate(videoHref(at.videoId, at.t), { state: { seek: Date.now() } })
      if (at?.kind !== 'chat') return void setInspecting(src.id)
      ref = { thread_id: at.threadId, message_id: at.messageId, excerpt_id: src.id }
    }
    void openThreadRef.current(ref.thread_id).then((ok) => {
      if (ok) setFocus((f) => ({ messageId: ref.message_id, excerptId: ref.excerpt_id, seq: (f?.seq ?? 0) + 1 }))
    })
  }, [navigate])
  const clearFocus = useCallback(() => setFocus(null), [])
  // One highlight card at a time: the floating note and the side inspector never show together.
  const inspect = useCallback((id: string | null) => {
    setViewing(null)
    setInspecting(id)
  }, [])
  const itemsRef = useRef(items)
  useEffect(() => { itemsRef.current = items })
  const view = useCallback((v: HighlightView | null) => {
    // A highlight whose source is gone has no mark to sit next to: it opens in the inspector.
    if (v && itemsRef.current.find((e) => e.id === v.id)?.source_state === 'SOURCE_DELETED') return inspect(v.id)
    setInspecting(null)
    setViewing(v)
  }, [inspect])

  const value = useMemo<HighlightStore>(() => ({
    items, loaded, concepts, domains, reloadConcepts, refresh, landed, patch, remove, inspecting, inspect, viewing, view,
    focus, clearFocus, openSource,
  }), [items, loaded, concepts, domains, reloadConcepts, refresh, landed, patch, remove, inspecting, inspect, viewing, view, focus, clearFocus, openSource])

  return (
    <Ctx.Provider value={value}>
      {children}
      {flight && <Flight key={flight.id} f={flight} onDone={() => { setFlight(null); toast(t('landed')) }} />}
    </Ctx.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function useHighlights(): HighlightStore {
  const store = useContext(Ctx)
  if (!store) throw new Error('useHighlights needs HighlightProvider')
  return store
}
