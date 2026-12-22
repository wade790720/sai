import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import {
  runtimeChat,
  runtimeChatStream,
  runtimeDeleteThread,
  runtimeGetThread,
  runtimeListThreads,
  runtimeOpenThread,
  runtimeRenameThread,
  runtimeSearchStatus,
  runtimeStopTurn,
  runtimeTurn,
  RuntimeHttpError,
  failureKey,
  type CognitionJobStatus,
  type TurnStage,
  type ConversationThread,
  type RuntimeSelectedContext,
  type SearchStatus,
} from '../../lib/runtimeApi'
import { retrievalFallback } from '../../lib/retrievalFallback'
import { useRuntimeCircuit } from '../runtime/useRuntimeCircuit'
import { classifySendFailure, pendingSend, type PendingSend } from './attachments/model'
import { useAttachmentsState } from './attachments/useAttachments'
import { ConversationLifecycle } from './conversationOwnership'
import { PHASES, phaseIndexFor } from './phases'
import { createReveal } from './reveal'
import type { StreamMessage } from './types'

const PHASE_POLL_MS = 450

const LAST_THREAD_KEY = 'sai.lastThreadId'

function readLastThreadId(): string | null {
  try {
    return localStorage.getItem(LAST_THREAD_KEY)
  } catch {
    return null
  }
}

function rememberThreadId(id: string | null): void {
  try {
    if (id) localStorage.setItem(LAST_THREAD_KEY, id)
    else localStorage.removeItem(LAST_THREAD_KEY)
  } catch {
    // Blocked storage makes localStorage throw; the transcript stays on the backend.
  }
}

function failureCopy(err: unknown, t: (key: string) => string): string {
  return err instanceof RuntimeHttpError ? t(`common:${failureKey(err)}`) : t('error.unreachable')
}

const chatOpts = (sent: PendingSend) => ({
  thread_id: sent.threadId ?? undefined,
  attachment_ids: sent.attachmentIds,
  vision_consent: sent.consent,
  client_turn_id: sent.key,
  research_mode: sent.research || undefined,
  search_consent: sent.search ?? undefined,
  selected_context: sent.selectedContext ?? undefined,
})

function finishPostTurn(sent: PendingSend) {
  void runtimeChat(sent.text, chatOpts(sent)).catch(() => undefined)
}

/** The metadata a just-answered reply keeps. A field missing here shows only
 *  after a reload, which reads the saved message. */
export function replyMetadata(meta: Record<string, unknown> | undefined): Record<string, unknown> {
  const retrieval = retrievalFallback(meta?.retrieval)
  return {
    truncated: Boolean(meta?.truncated),
    error_code: meta?.error_code,
    citations: Array.isArray(meta?.citations)
      ? meta.citations
      : [],
    growth_receipt: meta?.growth_receipt,
    read_sources: Array.isArray(meta?.read_sources) ? meta.read_sources : [],
    attachment_reads: Array.isArray(meta?.attachment_reads) ? meta.attachment_reads : [],
    // WORLD-001E.2: growth runs as a background job, so AssistantMessage
    // polls this instead of reading a synchronous growth_receipt.
    cognition: meta?.cognition,
    research: meta?.research,
    about_you_used: meta?.about_you_used,
    portrait_used: meta?.portrait_used,
    relate: meta?.relate,
    model_switches: meta?.model_switches,
    discovery: Array.isArray(meta?.discovery) ? meta.discovery : [],
    source_mix: meta?.source_mix,
    ...(retrieval ? { retrieval } : {}),
    follow_ups: Array.isArray(meta?.follow_ups) ? meta.follow_ups : [],
  }
}

/**
 * Conversation state and its durability rules for every home surface (V4
 * production plan §4.2): client_turn_id reconciliation, the definite/unknown
 * failure split and late-response ownership live here once.
 */
export function useConversation() {
  const { t } = useTranslation('home')

  const [messages, setMessages] = useState<StreamMessage[]>([])
  const [threadId, setThreadId] = useState<string | null>(null)
  const [threadTitle, setThreadTitle] = useState('')
  const [threads, setThreads] = useState<ConversationThread[]>([])
  const [threadsState, setThreadsState] = useState<{ kind: 'loading' } | { kind: 'ready'; value: null } | { kind: 'failed'; error: unknown }>({ kind: 'loading' })
  const [input, setInput] = useState('')
  // submit reads the draft at call time; a dependency would rebuild it on every keystroke.
  const inputRef = useRef(input)
  useEffect(() => { inputRef.current = input }, [input])
  const carried = useRef<RuntimeSelectedContext | null>(null)
  const [contextStaged, setContextStaged] = useState(false)
  const [reasoning, setReasoning] = useState(false)
  const [phase, setPhase] = useState(-1)
  const [streamStage, setStreamStage] = useState<TurnStage | null>(null)
  const [liveDraft, setLiveDraft] = useState(false)
  // What a turn wrote before it broke off. The runtime stores none of it, so it stays only on this screen.
  const [brokenAnswer, setBrokenAnswer] = useState<{ threadId: string | null; text: string } | null>(null)
  const stopRef = useRef<AbortController | null>(null)
  const [error, setError] = useState<string | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  // AUDIT-CORR-001 F01: a response that arrives after the user moved on must
  // not be applied, and one still ours must be; conversationOwnership.ts decides both.
  const [lifecycle] = useState(() => new ConversationLifecycle())
  const [reveal] = useState(() => createReveal())
  const revealing = useSyncExternalStore(reveal.subscribe, reveal.active)
  useEffect(() => () => reveal.finish(), [reveal])
  const circuit = useRuntimeCircuit()
  const { begin: beginCircuit, tick: circuitTick, complete: completeCircuit, load: loadCircuit, clear: clearCircuit } = circuit

  // A ref, not state: two Enters in one tick both see reasoning === false.
  const inFlight = useRef(false)
  // RUNTIME-DURABILITY-001: a retry of exactly this send reuses its
  // client_turn_id, so the runtime returns the saved turn instead of saving a second.
  const lastSend = useRef<PendingSend | null>(null)
  const submitRef = useRef<() => void>(() => undefined)
  const reconcileRef = useRef<() => void>(() => undefined)
  const announce = useCallback((key: string, vars?: Record<string, unknown>) => t(key, vars ?? {}), [t])
  const onFirstAttach = useCallback(() => setInput((prev) => (prev.trim() ? prev : t('attachments.defaultPrompt'))), [t])
  const onReconcile = useCallback(() => reconcileRef.current(), [])
  const onResend = useCallback(() => submitRef.current(), [])
  const attachments = useAttachmentsState({ announce, onFirstAttach, onReconcile, onResend })

  const restoreLatestTurn = useCallback(
    (msgs: StreamMessage[]) => {
      const last = [...msgs].reverse().find((m) => m.role === 'ASSISTANT' && m.run_id)
      if (last?.run_id) void loadCircuit(last.run_id, 'restored')
      else clearCircuit()
    },
    [loadCircuit, clearCircuit],
  )

  const loadThreads = useCallback(
    () =>
      runtimeListThreads()
        .then((list) => {
          setThreads(list)
          setThreadsState({ kind: 'ready', value: null })
        })
        .catch((error: unknown) => setThreadsState({ kind: 'failed', error })),
    [],
  )

  useEffect(() => {
    void loadThreads()
  }, [loadThreads])

  useEffect(() => {
    const last = readLastThreadId()
    if (!last) return
    const before = lifecycle.current()
    void (async () => {
      try {
        const detail = await runtimeOpenThread(last)
        const now = lifecycle.current()
        if (now.conversationEpoch !== before.conversationEpoch || now.requestSeq !== before.requestSeq) return
        lifecycle.switchTo(detail.id)
        reveal.finish()
        setThreadId(detail.id)
        setThreadTitle(detail.title ?? '')
        setMessages(detail.messages ?? [])
        restoreLatestTurn(detail.messages ?? [])
      } catch {
        rememberThreadId(null)
      }
    })()
  }, [lifecycle, reveal, restoreLatestTurn])

  // WORLD-UI-003: phases come from this run's own events; /v1/status probes
  // providers and took seconds.
  useEffect(() => {
    if (!reasoning) return
    let cancelled = false
    const id = setInterval(async () => {
      const runtimeState = await circuitTick()
      if (!cancelled && runtimeState) setPhase(phaseIndexFor(runtimeState))
    }, PHASE_POLL_MS)
    return () => {
      cancelled = true
      clearInterval(id)
    }
  }, [reasoning, circuitTick])

  const [researchArmed, setResearchArmed] = useState(false)
  const [researchKey, setResearchKey] = useState<string | null>(null)
  const [searchChoice, setSearchChoice] = useState<'existing' | 'web'>('existing')
  const [searchStatus, setSearchStatus] = useState<SearchStatus | null>(null)
  useEffect(() => {
    if (!researchArmed) return
    let alive = true
    runtimeSearchStatus()
      .then((s) => alive && setSearchStatus(s))
      .catch(() => alive && setSearchStatus(null))
    return () => {
      alive = false
    }
  }, [researchArmed])

  const submit = useCallback(async (textOverride?: string): Promise<boolean> => {
    let text = (textOverride ?? inputRef.current).trim()
    if (reasoning || attachments.busy || inFlight.current) return false
    if (!text && attachments.ids.length) text = t('attachments.defaultPrompt')
    if (!text) return false
    inFlight.current = true
    const attachmentIds = attachments.ids
    const consent = attachments.consentPayload()
    const prev = lastSend.current
    const research = researchArmed || Boolean(prev?.research && prev.text === text && prev.threadId === threadId)
    const search =
      researchArmed && searchChoice === 'web' && searchStatus?.available
        ? { granted: true as const, provider: searchStatus.provider, egress_host: searchStatus.egress_host,
            max_searches: searchStatus.max_searches_per_run }
        : !researchArmed && prev?.search && prev.text === text && prev.threadId === threadId
          ? prev.search
          : null
    const sent = pendingSend(lastSend.current, { text, threadId, attachmentIds, consent, research, search, selectedContext: carried.current })
    lastSend.current = sent
    setResearchKey(sent.key)
    // LIVING-004B.1: the switch shows OFF at once; a retry keeps the flag
    // through `sent.research`, not through the switch.
    setResearchArmed(false)
    setSearchChoice('existing')
    const sentAttachments = attachments.chips
      .filter((c) => c.status === 'uploaded' && c.receipt)
      .map((c) => ({ attachment_id: c.receipt!.attachment_id, display_name: c.receipt!.display_name, kind: c.receipt!.kind, size: c.receipt!.size }))
    attachments.setDelivery(null)
    setInput('')
    setError(null)
    setBrokenAnswer(null)
    setPhase(-1)
    setReasoning(true)
    // code points, like the runtime's own len(request.input)
    beginCircuit([...text].length)
    reveal.finish()
    let owned = lifecycle.beginRequest()
    const optimisticId = `pending-${Date.now()}`
    setMessages((prev) => [
      ...prev,
      {
        id: optimisticId,
        thread_id: threadId ?? '',
        workspace_id: '',
        role: 'USER',
        content: text,
        created_at: new Date().toISOString(),
        pending: true,
        metadata: sentAttachments.length || sent.selectedContext
          ? { ...(sentAttachments.length ? { attachments: sentAttachments } : {}), ...(sent.selectedContext ? { about: sent.selectedContext } : {}) }
          : undefined,
      },
    ])
    requestAnimationFrame(() => {
      const el = scrollRef.current
      if (el) el.scrollTop = el.scrollHeight
    })

    const draftId = `draft-${sent.key}`
    const controller = new AbortController()
    stopRef.current = controller
    let draftText = ''
    let draftCiteIds: string[] = []
    try {
      await runtimeChatStream(text, { ...chatOpts(sent), signal: controller.signal }, {
        stage: (stage, citeIds) => {
          if (!lifecycle.owns(owned)) return
          setStreamStage(stage)
          if (citeIds) draftCiteIds = citeIds
        },
        chunk: (piece) => {
          if (!lifecycle.owns(owned)) return
          const first = !draftText
          draftText += piece
          if (first) {
            setLiveDraft(true)
            setStreamStage(null)
            setPhase(PHASES.findIndex((p) => p.key === 'responding'))
            setMessages((prev) => [
              ...prev.map((m) => (m.id === optimisticId ? { ...m, pending: false } : m)),
              {
                id: draftId,
                thread_id: threadId ?? '',
                workspace_id: '',
                role: 'ASSISTANT',
                content: piece,
                created_at: new Date().toISOString(),
                metadata: { cite_ids: draftCiteIds },
              },
            ])
            return
          }
          setMessages((prev) => prev.map((m) => (m.id === draftId ? { ...m, content: m.content + piece } : m)))
        },
        answer: (result) => {
          attachments.markSent()
          lastSend.current = null
          carried.current = null
          setContextStaged(false)
          if (result.turn?.reconciliation_needed && result.turn.assistant_message_id) finishPostTurn(sent)
          if (!lifecycle.owns(owned)) return
          const response = result.response
          const thread = result.thread
          if (thread?.id) {
            owned = lifecycle.adopt(owned, thread.id)
            setThreadId(thread.id)
            setThreadTitle(thread.title ?? '')
            rememberThreadId(thread.id)
          }
          completeCircuit(
            response.run_id,
            result.events,
            response.metadata?.cognition as { job_id?: string; status?: CognitionJobStatus } | undefined,
          )
          // SAI-581: a failed turn has no reply; AssistantMessage explains it from error_code.
          const failed = response.status === 'error'
          const replyText = failed ? '' : response.text || response.warnings?.join('; ') || ''
          const assistant = {
            id: `assistant-${response.run_id}`,
            thread_id: thread?.id ?? threadId ?? '',
            workspace_id: '',
            role: 'ASSISTANT' as const,
            content: replyText,
            created_at: new Date().toISOString(),
            run_id: response.run_id,
            metadata: { ...replyMetadata(response.metadata), ...(failed ? { status: 'error', errors: response.errors ?? [] } : {}) },
          }
          setMessages((prev) => [
            ...prev.filter((m) => m.id !== draftId).map((m) => (m.id === optimisticId ? { ...m, pending: false } : m)),
            assistant,
          ])
          void loadThreads()
        },
      })
    } catch (err) {
      const stopped = controller.signal.aborted || (err instanceof DOMException && err.name === 'AbortError')
      if (stopped) {
        // The runtime keeps the partial answer. Reload it; do not put the draft back in the box.
        void runtimeStopTurn(sent.key).catch(() => undefined)
        attachments.markSent()
        lastSend.current = null
        for (let i = 0; i < 20; i += 1) {
          try {
            const turn = await runtimeTurn(sent.key, sent.threadId)
            if (turn.assistant_message_id) {
              const detail = await runtimeGetThread(turn.thread_id)
              if (lifecycle.owns(owned)) {
                setThreadId(detail.id)
                setThreadTitle(detail.title ?? '')
                rememberThreadId(detail.id)
                setMessages((detail.messages ?? []) as StreamMessage[])
              }
              break
            }
          } catch {
            // The row may still be committing.
          }
          await new Promise((resolve) => setTimeout(resolve, 50))
        }
      } else {
      // RUNTIME-CHAT-003D: a 4xx is a definite refusal and nothing was recorded.
      // Anything else may already be saved, so RUNTIME-DURABILITY-001 asks the
      // runtime by client_turn_id and never resends on its own.
      setInput((prev) => prev || text)
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId && m.id !== draftId))
      if (draftText) setBrokenAnswer({ threadId, text: draftText })
      if (classifySendFailure(err) === 'definite') {
        attachments.setDelivery({ kind: 'failed', code: err instanceof RuntimeHttpError ? err.code : null })
        lastSend.current = null
      } else {
        if (!(err instanceof RuntimeHttpError)) setError(t('error.unreachable'))
        attachments.setDelivery({ kind: 'unknown' })
        void reconcileRef.current()
      }
      if (lifecycle.owns(owned)) clearCircuit()
      }
    } finally {
      stopRef.current = null
      setStreamStage(null)
      setLiveDraft(false)
      inFlight.current = false
      // LIVING-004B (I3): one-shot, so the switch goes OFF however this send
      // settles; a retry reuses the send's own flag.
      setResearchArmed(false)
      setResearchKey(null)
      if (lifecycle.settle(owned)) setReasoning(false)
    }
    return true
  }, [reasoning, threadId, loadThreads, lifecycle, reveal, t, beginCircuit, completeCircuit, clearCircuit, attachments, researchArmed, searchChoice, searchStatus])
  useEffect(() => {
    submitRef.current = () => void submit()
  }, [submit])

  const reconcile = useCallback(async () => {
    const sent = lastSend.current
    if (!sent) return
    attachments.setDelivery({ kind: 'checking' })
    try {
      const turn = await runtimeTurn(sent.key, sent.threadId)
      if (turn.state === 'USER_PERSISTED') {
        attachments.setDelivery({ kind: 'unanswered' })
        return
      }
      const detail = await runtimeGetThread(turn.thread_id)
      setThreadId(detail.id)
      setThreadTitle(detail.title ?? '')
      rememberThreadId(detail.id)
      setMessages((detail.messages ?? []) as StreamMessage[])
      setInput((prev) => (prev === sent.text ? '' : prev))
      setError(null)
      attachments.markSent()
      attachments.setDelivery(null)
      lastSend.current = null
      if (turn.reconciliation_needed) finishPostTurn(sent)
      void loadThreads()
    } catch (err) {
      const notFound = err instanceof RuntimeHttpError && err.status === 404
      attachments.setDelivery({ kind: notFound ? 'not_delivered' : 'unknown' })
    }
  }, [attachments, loadThreads])
  useEffect(() => {
    reconcileRef.current = () => void reconcile()
  }, [reconcile])

  const openThread = useCallback(
    async (id: string): Promise<boolean> => {
      setError(null)
      lifecycle.switchTo(id)
      reveal.finish()
      setReasoning(false)
      try {
        const detail = await runtimeOpenThread(id)
        setThreadId(detail.id)
        setThreadTitle(detail.title ?? '')
        rememberThreadId(detail.id)
        setMessages(detail.messages ?? [])
        restoreLatestTurn(detail.messages ?? [])
        requestAnimationFrame(() => {
          const el = scrollRef.current
          if (el) el.scrollTop = el.scrollHeight
        })
        return true
      } catch (err) {
        setError(failureCopy(err, t))
        return false
      }
    },
    [lifecycle, reveal, t, restoreLatestTurn],
  )

  const askAbout = useCallback((ctx: RuntimeSelectedContext, draft: string) => {
    carried.current = ctx
    setContextStaged(true)
    setInput(draft)
  }, [])

  const startNewThread = useCallback(() => {
    carried.current = null
    setContextStaged(false)
    setError(null)
    lifecycle.switchTo(null)
    reveal.finish()
    setReasoning(false)
    setThreadId(null)
    setThreadTitle('')
    rememberThreadId(null)
    setMessages([])
    clearCircuit()
    void loadThreads()
  }, [lifecycle, reveal, loadThreads, clearCircuit])

  const renameThread = useCallback(async (id: string, rawTitle: string): Promise<boolean> => {
    const title = rawTitle.trim()
    if (!title) return false
    try {
      const updated = await runtimeRenameThread(id, title)
      if (id === threadId) setThreadTitle(updated.title)
      await loadThreads()
      return true
    } catch (err) {
      setError(failureCopy(err, t))
      return false
    }
  }, [threadId, loadThreads, t])

  const removeThread = useCallback(
    async (id: string): Promise<boolean> => {
      try {
        await runtimeDeleteThread(id)
      } catch (err) {
        setError(failureCopy(err, t))
        return false
      }
      if (id === threadId) {
        // AUDIT-CORR-001-E: clear `reasoning` here too, or the deleted
        // conversation's request cannot clear it and the composer stays disabled.
        lifecycle.switchTo(null)
        reveal.finish()
        setReasoning(false)
        setThreadId(null)
        setThreadTitle('')
        setMessages([])
        clearCircuit()
        rememberThreadId(null)
      }
      await loadThreads()
      return true
    },
    [threadId, loadThreads, lifecycle, reveal, t, clearCircuit],
  )

  const research = useMemo(
    () => ({ armed: researchArmed, setArmed: setResearchArmed, activeKey: researchKey, searchChoice, setSearchChoice, searchStatus }),
    [researchArmed, researchKey, searchChoice, searchStatus],
  )

  return {
    messages,
    threadId,
    threadTitle,
    threads,
    threadsState,
    input,
    setInput,
    reasoning,
    phase,
    streamStage,
    liveDraft,
    brokenAnswer: brokenAnswer?.threadId === threadId ? brokenAnswer.text : '',
    stop: () => stopRef.current?.abort(),
    reveal,
    revealing,
    error,
    scrollRef,
    circuit,
    attachments,
    research,
    submit,
    contextStaged,
    askAbout,
    reconcile,
    openThread,
    startNewThread,
    renameThread,
    removeThread,
  }
}

export type Conversation = ReturnType<typeof useConversation>
