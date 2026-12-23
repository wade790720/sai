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
  type TurnStage,
  type ConversationThread,
  type ConversationThreadDetail,
  type RuntimeSelectedContext,
  type SearchStatus,
} from '../../lib/runtimeApi'
import { retrievalFallback } from '../../lib/retrievalFallback'
import { classifySendFailure, pendingSend, type PendingSend } from './attachments/model'
import { useAttachmentsState, type DeliveryState } from './attachments/useAttachments'
import { ConversationLifecycle, type ConversationOwnership } from './conversationOwnership'
import { PHASES } from './phases'
import { createReveal } from './reveal'
import type { StreamMessage } from './types'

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
  const carried = useRef<{ context: RuntimeSelectedContext; draft: string } | null>(null)
  const [contextStaged, setContextStaged] = useState(false)
  const [reasoning, setReasoning] = useState(false)
  const [phase, setPhase] = useState(-1)
  const [researchKey, setResearchKey] = useState<string | null>(null)
  const [streamStage, setStreamStage] = useState<TurnStage | null>(null)
  const [streamFound, setStreamFound] = useState(0)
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

  // RUNTIME-DURABILITY-001: a retry of exactly this send reuses its
  // client_turn_id, so the runtime returns the saved turn instead of saving a second.
  const lastSend = useRef<PendingSend | null>(null)
  const submitRef = useRef<() => void>(() => undefined)
  const reconcileRef = useRef<(sent?: PendingSend, owned?: ConversationOwnership) => void>(() => undefined)
  const announce = useCallback((key: string, vars?: Record<string, unknown>) => t(key, vars ?? {}), [t])
  const onFirstAttach = useCallback(() => setInput((prev) => (prev.trim() ? prev : t('attachments.defaultPrompt'))), [t])
  const onReconcile = useCallback(() => reconcileRef.current(), [])
  const onResend = useCallback(() => submitRef.current(), [])
  const attachments = useAttachmentsState({ announce, onFirstAttach, onReconcile, onResend })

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

  const showThread = useCallback((detail: ConversationThreadDetail) => {
    setThreadId(detail.id)
    setThreadTitle(detail.title ?? '')
    rememberThreadId(detail.id)
    setMessages(detail.messages ?? [])
  }, [])

  const { setDelivery, markSent } = attachments
  /** The runtime has the send: its files, its context and its retry id are done. */
  const clearSent = useCallback(() => {
    markSent()
    lastSend.current = null
    carried.current = null
    setContextStaged(false)
  }, [markSent])

  /** Detach the screen from the conversation it shows. The runtime finishes a pending turn on its own.
   *  Text the person typed and files they added stay in the composer. */
  const leave = useCallback((next: string | null) => {
    // The files of a pending send went out with it; left in the composer, they would go out again with the next one.
    if (lifecycle.isReasoning()) markSent()
    lifecycle.switchTo(next)
    reveal.finish()
    stopRef.current = null
    lastSend.current = null
    const staged = carried.current
    carried.current = null
    if (staged) setInput((prev) => (prev === staged.draft ? '' : prev))
    setContextStaged(false)
    setReasoning(false)
    setPhase(-1)
    setStreamStage(null)
    setLiveDraft(false)
    setResearchKey(null)
    setDelivery(null)
    setError(null)
  }, [lifecycle, reveal, markSent, setDelivery])

  useEffect(() => {
    const last = readLastThreadId()
    if (!last) return
    const before = lifecycle.current()
    void (async () => {
      try {
        const detail = await runtimeOpenThread(last)
        if (!lifecycle.owns(before)) return
        lifecycle.switchTo(detail.id)
        showThread(detail)
      } catch {
        if (lifecycle.owns(before)) rememberThreadId(null)
      }
    })()
  }, [lifecycle, showThread])

  const [researchArmed, setResearchArmed] = useState(false)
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
    // The lifecycle, not `reasoning`: two Enters in one tick both see reasoning === false.
    if (attachments.busy || lifecycle.isReasoning()) return false
    if (!text && attachments.ids.length) text = t('attachments.defaultPrompt')
    if (!text) return false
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
    const sent = pendingSend(lastSend.current, { text, threadId, attachmentIds, consent, research, search, selectedContext: carried.current?.context ?? null })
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
          setStreamFound(citeIds?.length ?? 0)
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
          if (result.turn?.reconciliation_needed && result.turn.assistant_message_id) finishPostTurn(sent)
          void loadThreads()
          if (!lifecycle.owns(owned)) return
          clearSent()
          const response = result.response
          const thread = result.thread
          if (thread?.id) {
            owned = lifecycle.adopt(owned, thread.id)
            setThreadId(thread.id)
            setThreadTitle(thread.title ?? '')
            rememberThreadId(thread.id)
          }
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
        },
      })
    } catch (err) {
      const stopped = controller.signal.aborted || (err instanceof DOMException && err.name === 'AbortError')
      let reloaded = false
      if (stopped) {
        // The runtime keeps the partial answer. Reload it; do not put the draft back in the box.
        void runtimeStopTurn(sent.key).catch(() => undefined)
        for (let i = 0; i < 20 && lifecycle.owns(owned); i += 1) {
          try {
            const turn = await runtimeTurn(sent.key, sent.threadId)
            if (turn.assistant_message_id) {
              const detail = await runtimeGetThread(turn.thread_id)
              if (lifecycle.owns(owned)) {
                owned = lifecycle.adopt(owned, detail.id)
                showThread(detail)
                clearSent()
                reloaded = true
              }
              break
            }
          } catch {
            // The row may still be committing.
          }
          await new Promise((resolve) => setTimeout(resolve, 50))
        }
      }
      if (reloaded) {
        void loadThreads()
      } else if (!lifecycle.owns(owned)) {
        if (classifySendFailure(err) === 'ambiguous') reconcileRef.current(sent, owned)
      } else {
        // RUNTIME-CHAT-003D: a 4xx is a definite refusal and nothing was recorded.
        // Anything else may already be saved, so RUNTIME-DURABILITY-001 asks the
        // runtime by client_turn_id and never resends on its own.
        setInput((prev) => prev || text)
        setMessages((prev) => prev.filter((m) => m.id !== optimisticId && m.id !== draftId))
        if (!stopped && draftText) setBrokenAnswer({ threadId, text: draftText })
        if (classifySendFailure(err) === 'definite') {
          attachments.setDelivery({ kind: 'failed', code: err instanceof RuntimeHttpError ? err.code : null })
          lastSend.current = null
        } else {
          if (!stopped && !(err instanceof RuntimeHttpError)) setError(t('error.unreachable'))
          attachments.setDelivery({ kind: 'unknown' })
          reconcileRef.current(sent, owned)
        }
        setPhase(-2)
      }
    } finally {
      // A request whose conversation was left must not reset the screen of the next one.
      if (lifecycle.settle(owned)) {
        stopRef.current = null
        setStreamStage(null)
        setLiveDraft(false)
        // LIVING-004B (I3): one-shot, so the switch goes OFF however this send
        // settles; a retry reuses the send's own flag.
        setResearchArmed(false)
        setResearchKey(null)
        setReasoning(false)
      }
    }
    return true
  }, [threadId, loadThreads, showThread, clearSent, lifecycle, reveal, t, attachments, researchArmed, searchChoice, searchStatus])
  useEffect(() => {
    submitRef.current = () => void submit()
  }, [submit])

  /** `owned` names the conversation the send belongs to. Once it is left, only the thread list still changes. */
  const reconcile = useCallback(async (sent = lastSend.current, owned = lifecycle.current()) => {
    if (!sent) return
    const show = (delivery: DeliveryState) => { if (lifecycle.owns(owned)) setDelivery(delivery) }
    show({ kind: 'checking' })
    try {
      const turn = await runtimeTurn(sent.key, sent.threadId)
      void loadThreads()
      if (turn.state === 'USER_PERSISTED') {
        show({ kind: 'unanswered' })
        return
      }
      if (turn.reconciliation_needed) finishPostTurn(sent)
      if (!lifecycle.owns(owned)) return
      const detail = await runtimeGetThread(turn.thread_id)
      if (!lifecycle.owns(owned)) return
      lifecycle.switchTo(detail.id)
      showThread(detail)
      setInput((prev) => (prev === sent.text ? '' : prev))
      setError(null)
      clearSent()
      setDelivery(null)
    } catch (err) {
      const notFound = err instanceof RuntimeHttpError && err.status === 404
      show({ kind: notFound ? 'not_delivered' : 'unknown' })
    }
  }, [lifecycle, clearSent, setDelivery, showThread, loadThreads])
  useEffect(() => {
    reconcileRef.current = (sent, owned) => void reconcile(sent, owned)
  }, [reconcile])

  const openThread = useCallback(
    async (id: string): Promise<boolean> => {
      leave(id)
      const at = lifecycle.current()
      try {
        const detail = await runtimeOpenThread(id)
        if (!lifecycle.owns(at)) return false
        showThread(detail)
        requestAnimationFrame(() => {
          const el = scrollRef.current
          if (el) el.scrollTop = el.scrollHeight
        })
        return true
      } catch (err) {
        if (lifecycle.owns(at)) setError(failureCopy(err, t))
        return false
      }
    },
    [lifecycle, leave, showThread, t],
  )

  const askAbout = useCallback((context: RuntimeSelectedContext, draft: string) => {
    carried.current = { context, draft }
    setContextStaged(true)
    setInput(draft)
  }, [])

  const showNewThread = useCallback(() => {
    leave(null)
    setThreadId(null)
    setThreadTitle('')
    setMessages([])
    rememberThreadId(null)
  }, [leave])

  const startNewThread = useCallback(() => {
    showNewThread()
    void loadThreads()
  }, [showNewThread, loadThreads])

  const renameThread = useCallback(async (id: string, rawTitle: string): Promise<boolean> => {
    const title = rawTitle.trim()
    if (!title) return false
    const { conversationEpoch } = lifecycle.current()
    try {
      const updated = await runtimeRenameThread(id, title)
      if (id === threadId && lifecycle.current().conversationEpoch === conversationEpoch) setThreadTitle(updated.title)
      await loadThreads()
      return true
    } catch (err) {
      setError(failureCopy(err, t))
      return false
    }
  }, [threadId, loadThreads, lifecycle, t])

  const removeThread = useCallback(
    async (id: string): Promise<boolean> => {
      const { conversationEpoch } = lifecycle.current()
      try {
        await runtimeDeleteThread(id)
      } catch (err) {
        setError(failureCopy(err, t))
        return false
      }
      if (id === threadId && lifecycle.current().conversationEpoch === conversationEpoch) showNewThread()
      await loadThreads()
      return true
    },
    [threadId, loadThreads, lifecycle, showNewThread, t],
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
    streamFound,
    liveDraft,
    brokenAnswer: brokenAnswer?.threadId === threadId ? brokenAnswer.text : '',
    stop: () => stopRef.current?.abort(),
    reveal,
    revealing,
    error,
    scrollRef,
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
