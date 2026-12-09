import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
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
import { useToast } from '../../../components/useToast'
import { excerptSource } from '../video/model'
import { Flight, type FlightState } from './Flight'
import { onPageReturn, saveErrorKey, type ConceptOption, type DomainOption } from './model'
import type { LiveAnchor } from './Sticky'
import { ActionsCtx, StateCtx, type HighlightActions, type HighlightState, type Patch } from './useHighlights'

export type { ConceptOption, DomainOption } from './model'
export interface SourceRef { thread_id: string; message_id: string; excerpt_id?: string }
/** A request to bring one message (and one mark in it) into view; `seq` makes a repeat count. */
export interface HighlightFocus { messageId: string; excerptId?: string; seq: number }
/** `live` lets the note follow its mark (chat, video); without it the note stays at `rect`. */
export interface HighlightView { id: string; rect: DOMRect; live?: LiveAnchor }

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
  const openThreadRef = useRef(openThread)
  useEffect(() => { openThreadRef.current = openThread })

  const refresh = useCallback(
    () => runtimeHighlights({ limit: HIGHLIGHT_LIMIT })
      // Keep the old array when nothing changed, so a tab focus does not redraw every mark.
      .then((next) => setItems((prev) => (JSON.stringify(prev) === JSON.stringify(next) ? prev : next)), () => undefined)
      .finally(() => setLoaded(true)),
    [],
  )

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
  useEffect(() => onPageReturn(() => { void refresh() }), [refresh])

  const landed = useCallback((ex: Excerpt, from: DOMRect | null) => {
    setItems((xs) => [ex, ...xs.filter((x) => x.id !== ex.id)])
    const target = document.querySelector('.sn-dock [data-dock="knowledge"]')?.getBoundingClientRect()
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (still || !from || !target) toast(t('landed'))
    else setFlight({ id: ex.id, quote: ex.quote, from, to: { x: target.left + target.width / 2, y: target.top + target.height / 2 } })
  }, [toast, t])

  const failed = useCallback((err: unknown) => {
    const status = err instanceof RuntimeHttpError ? err.status : 0
    if (status === 409 || status === 404) void refresh()
    toast(t(status === 404 ? 'error.gone' : saveErrorKey(err)), 'error')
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

  const openSource = useCallback((src: SourceRef | Excerpt) => {
    let ref: SourceRef = src as SourceRef
    if ('anchor' in src) {
      const at = excerptSource(src)
      if (at?.kind !== 'chat') return void setInspecting(src.id)
      ref = { thread_id: at.threadId, message_id: at.messageId, excerpt_id: src.id }
    }
    void openThreadRef.current(ref.thread_id).then((ok) => {
      if (ok) setFocus((f) => ({ messageId: ref.message_id, excerptId: ref.excerpt_id, seq: (f?.seq ?? 0) + 1 }))
    })
  }, [])
  const clearFocus = useCallback(() => setFocus(null), [])
  const inspect = useCallback((id: string | null) => {
    setViewing(null)
    setInspecting(id)
  }, [])
  const itemsRef = useRef(items)
  useEffect(() => { itemsRef.current = items })
  const view = useCallback((v: HighlightView | null) => {
    if (v && itemsRef.current.find((e) => e.id === v.id)?.source_state === 'SOURCE_DELETED') return inspect(v.id)
    setInspecting(null)
    setViewing(v)
  }, [inspect])

  const state = useMemo<HighlightState>(
    () => ({ items, loaded, concepts, domains, inspecting, viewing, focus }),
    [items, loaded, concepts, domains, inspecting, viewing, focus],
  )
  const actions = useMemo<HighlightActions>(
    () => ({ reloadConcepts, refresh, landed, patch, remove, inspect, view, clearFocus, openSource }),
    [reloadConcepts, refresh, landed, patch, remove, inspect, view, clearFocus, openSource],
  )

  return (
    <ActionsCtx value={actions}>
      <StateCtx value={state}>
        {children}
        {flight && <Flight key={flight.id} f={flight} onDone={() => { setFlight(null); toast(t('landed')) }} />}
      </StateCtx>
    </ActionsCtx>
  )
}
