import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import {
  runtimeChat,
  runtimeDeleteThread,
  runtimeGetThread,
  runtimeListThreads,
  runtimeOpenThread,
  runtimeRenameThread,
  runtimeSearchStatus,
  runtimeTurn,
  RuntimeHttpError,
  failureKey,
  type CognitionJobStatus,
  type ConversationThread,
  type RuntimeSelectedContext,
  type SearchStatus,
} from '../../lib/runtimeApi'
import { getRuntimeReachability } from '../../lib/runtimeConnection'
import { retrievalFallback } from '../../lib/retrievalFallback'
import { useRuntimeCircuit } from '../runtime/useRuntimeCircuit'
import { classifySendFailure, pendingSend, type PendingSend } from './attachments/model'
import { useAttachmentsState } from './attachments/useAttachments'
import { ConversationLifecycle } from './conversationOwnership'
import { phaseIndexFor } from './phases'
import { createReveal } from './reveal'
import type { StreamMessage } from './types'

const PHASE_POLL_MS = 450

/** Which thread was last in front of the user. The transcript itself is
 *  durable on the backend — this only remembers *where they were*, so a
 *  reload (or a dev-server refresh) resumes instead of starting over. */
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
    // Private mode / blocked storage — continuity is a convenience here, not
    // a guarantee, and the transcript is safe on disk either way.
  }
}

function runtimeUnreachableCopy(t: (key: string) => string): string {
  return getRuntimeReachability().process === 'RUNNING'
    ? t('error.unreachableRunning')
    : t('error.unreachable')
}

/** An HTTP answer (403, 404, 500…) is not "unreachable"; say what it was. */
function failureCopy(err: unknown, t: (key: string) => string): string {
  return err instanceof RuntimeHttpError ? t(`common:${failureKey(err)}`) : runtimeUnreachableCopy(t)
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

/** Same id, same payload: the runtime can only replay the saved answer and
 *  enqueue its missing background job. Best effort — the turn status says the rest. */
function finishPostTurn(sent: PendingSend) {
  void runtimeChat(sent.text, chatOpts(sent)).catch(() => undefined)
}

/** The metadata a just-answered reply keeps. A reloaded thread reads the same
 *  fields from the saved message, so a field missing here shows only after a reload. */
export function replyMetadata(meta: Record<string, unknown> | undefined): Record<string, unknown> {
  const retrieval = retrievalFallback(meta?.retrieval)
  return {
    truncated: Boolean(meta?.truncated),
    citations: Array.isArray(meta?.citations)
      ? meta.citations
      : [],
    growth_receipt: meta?.growth_receipt,
    read_sources: Array.isArray(meta?.read_sources) ? meta.read_sources : [],
    // RUNTIME-CHAT-003B/C: what the runtime did with each attachment.
    attachment_reads: Array.isArray(meta?.attachment_reads) ? meta.attachment_reads : [],
    // WORLD-001E.2: growth/world/domain_formation now run as a
    // background job (response-first) instead of returning a
    // synchronous growth_receipt — this is what AssistantMessage
    // polls to show a quiet "world updating" state.
    cognition: meta?.cognition,
    // LIVING-004B: the research run behind this answer, if any.
    research: meta?.research,
    // ADR-064: the person's highlights recall put into this turn's prompt.
    excerpts_used: Array.isArray(meta?.excerpts_used) ? meta.excerpts_used : [],
    // ADR-068: the skills whose full text this turn loaded ("Used skill" line).
    skills_used: Array.isArray(meta?.skills_used) ? meta.skills_used : [],
    // ADR-119: the person's own note, when this turn's prompt read it.
    about_you_used: meta?.about_you_used,
    // ADR-120: the digest of 「Sai 認識的你」, when this turn carried it.
    portrait_used: meta?.portrait_used,
    // RUNTIME-ANSWER-THEN-RELATE-001: the "related to you" layer.
    relate: meta?.relate,
    // MODEL-CHAIN-001: each move to the next model of the provider this turn.
    model_switches: meta?.model_switches,
    // TRIGGERED-DISCOVERY-001: the cross-domain "maybe related" hints.
    discovery: Array.isArray(meta?.discovery) ? meta.discovery : [],
    // SAI-307: what the cited sources add up to, and the questions to ask next.
    source_mix: meta?.source_mix,
    // Quota, a missing key, or a timeout. Absent on a hybrid turn and on an explicit pick.
    ...(retrieval ? { retrieval } : {}),
    follow_ups: Array.isArray(meta?.follow_ups) ? meta.follow_ups : [],
  }
}

/**
 * The conversation state and its durability rules, shared by every home
 * surface (V4 production plan §4.2). Moved out of SaiHome unchanged so the
 * old and the new home cannot drift: client_turn_id reconciliation, the
 * definite/unknown failure split and late-response ownership live here once.
 */
export function useConversation() {
  const { t } = useTranslation('home')

  const [messages, setMessages] = useState<StreamMessage[]>([])
  const [threadId, setThreadId] = useState<string | null>(null)
  const [threadTitle, setThreadTitle] = useState('')
  const [threads, setThreads] = useState<ConversationThread[]>([])
  const [threadsState, setThreadsState] = useState<{ kind: 'loading' } | { kind: 'ready'; value: null } | { kind: 'failed'; error: unknown }>({ kind: 'loading' })
  const [input, setInput] = useState('')
  const carried = useRef<RuntimeSelectedContext | null>(null)
  const [contextStaged, setContextStaged] = useState(false)
  const [reasoning, setReasoning] = useState(false)
  const [phase, setPhase] = useState(-1)
  const [error, setError] = useState<string | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  // AUDIT-CORR-001 F01 (frontend half): a response that arrives after the
  // user has moved on must not be applied, and a response that is still ours
  // must be. Both decisions live in one object rather than in loose refs the
  // component has to recombine correctly — see conversationOwnership.ts.
  // `reasoning` mirrors lifecycle.isReasoning() at every site that changes it.
  const [lifecycle] = useState(() => new ConversationLifecycle())
  // A new answer appears step by step; another thread or a new send shows it in full at once.
  const [reveal] = useState(() => createReveal())
  const revealing = useSyncExternalStore(reveal.subscribe, reveal.active)
  useEffect(() => () => reveal.finish(), [reveal])
  // WORLD-UI-003: what THIS turn actually used, drawn under Sai Core.
  const circuit = useRuntimeCircuit()
  const { begin: beginCircuit, tick: circuitTick, complete: completeCircuit, load: loadCircuit, clear: clearCircuit } = circuit

  // RUNTIME-CHAT-003D: composer attachments. The last send is remembered only
  // in memory, to reconcile an outcome the network left unknown.
  // Synchronous: two Enters in one tick both see reasoning === false.
  const inFlight = useRef(false)
  // RUNTIME-DURABILITY-001: the unfinished send and its client_turn_id. A retry
  // of exactly this send reuses the id, so the runtime returns what it already
  // has instead of saving a second turn; any change makes it a new send.
  const lastSend = useRef<PendingSend | null>(null)
  const submitRef = useRef<() => void>(() => undefined)
  const reconcileRef = useRef<() => void>(() => undefined)
  const announce = useCallback((key: string, vars?: Record<string, unknown>) => t(key, vars ?? {}), [t])
  const attachments = useAttachmentsState({
    announce,
    // Attachment-only is allowed, but never with an invisible message: an
    // editable default prompt appears in the box itself.
    onFirstAttach: () => setInput((prev) => (prev.trim() ? prev : t('attachments.defaultPrompt'))),
    onReconcile: () => reconcileRef.current(),
    onResend: () => submitRef.current(),
  })

  /** The newest recorded turn of a thread, for the circuit to rebuild. */
  const restoreLatestTurn = useCallback(
    (msgs: StreamMessage[]) => {
      const last = [...msgs].reverse().find((m) => m.role === 'ASSISTANT' && m.run_id)
      if (last?.run_id) void loadCircuit(last.run_id, 'restored')
      else clearCircuit()
    },
    [loadCircuit, clearCircuit],
  )

  const refreshThreads = useCallback(async () => {
    setThreadsState({ kind: 'loading' })
    try {
      setThreads(await runtimeListThreads())
      setThreadsState({ kind: 'ready', value: null })
    } catch (error: unknown) {
      setThreadsState({ kind: 'failed', error })
    }
  }, [])

  useEffect(() => {
    void refreshThreads()
  }, [refreshThreads])

  // A page reload must not lose the conversation. The transcript is already
  // durable on the backend, so reopening the last thread also rebuilds the
  // model's bounded session — the user and Sai resume from the same place.
  useEffect(() => {
    const last = readLastThreadId()
    if (!last) return
    const before = lifecycle.current()
    void (async () => {
      try {
        const detail = await runtimeOpenThread(last)
        // Something else took the screen meanwhile (a deep link, New, a send): it wins.
        const now = lifecycle.current()
        if (now.conversationEpoch !== before.conversationEpoch || now.requestSeq !== before.requestSeq) return
        lifecycle.switchTo(detail.id)
        reveal.finish()
        setThreadId(detail.id)
        setThreadTitle(detail.title ?? '')
        setMessages(detail.messages ?? [])
        restoreLatestTurn(detail.messages ?? [])
      } catch {
        // Deleted, or a runtime that has moved on — start clean rather than
        // showing an error for something the user never asked for.
        rememberThreadId(null)
      }
    })()
    // `lifecycle` is created once by useState and never replaced, so listing
    // it keeps the dependency honest without re-running the restore.
  }, [lifecycle, restoreLatestTurn])

  // While reasoning, mirror the backend's real RuntimeState — never a
  // fabricated progress animation, and never internal chain-of-thought.
  // WORLD-UI-003: read from this run's own events (milliseconds), which also
  // feed the runtime circuit; /v1/status probes providers and took seconds.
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

  // LIVING-004B (I3): the one-shot Research switch and the send it applies to.
  const [researchArmed, setResearchArmed] = useState(false)
  const [researchKey, setResearchKey] = useState<string | null>(null)
  // LIVING-004C: the per-run web-search choice (separate from starting research).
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

  /** `textOverride` sends that text instead of the composer draft (a question
   *  typed on the new home goes straight to a new conversation). */
  const submit = useCallback(async (textOverride?: string): Promise<boolean> => {
    let text = (textOverride ?? input).trim()
    if (reasoning || attachments.busy || inFlight.current) return false
    if (!text && attachments.ids.length) text = t('attachments.defaultPrompt')
    if (!text) return false
    inFlight.current = true
    const attachmentIds = attachments.ids
    const consent = attachments.consentPayload()
    // Resending the same text after an unanswered research send is the same
    // research turn (same client_turn_id), even though the switch is already OFF.
    const prev = lastSend.current
    const research = researchArmed || Boolean(prev?.research && prev.text === text && prev.threadId === threadId)
    // The grant is explicit and only for this send; a resend of the same text keeps it.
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
    // LIVING-004B.1: consumed by this send — the switch shows OFF at once, and a
    // retry keeps the flag through `sent.research`, not through the switch.
    setResearchArmed(false)
    setSearchChoice('existing')
    const sentAttachments = attachments.chips
      .filter((c) => c.status === 'uploaded' && c.receipt)
      .map((c) => ({ attachment_id: c.receipt!.attachment_id, display_name: c.receipt!.display_name, kind: c.receipt!.kind, size: c.receipt!.size }))
    attachments.setDelivery(null)
    setInput('')
    setError(null)
    setPhase(-1)
    setReasoning(true)
    // code points, like the runtime's own len(request.input)
    beginCircuit([...text].length)
    // Mutable on purpose: a first message sent from a blank conversation
    // adopts the thread the backend creates for it, and that adoption is the
    // same request continuing, not a conversation change.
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
        metadata: sentAttachments.length ? { attachments: sentAttachments } : undefined,
      },
    ])
    // Sending is an explicit act: jump to your own message even if you had
    // scrolled up to read. An *incoming* response never does this — that rule
    // stays near-bottom-only, in ConversationStream.
    requestAnimationFrame(() => {
      const el = scrollRef.current
      if (el) el.scrollTop = el.scrollHeight
    })

    try {
      const result = await runtimeChat(text, chatOpts(sent))
      // Sent: the uploads now belong to the message (the runtime marks them
      // REFERENCED), so they leave the composer.
      attachments.markSent()
      lastSend.current = null
      carried.current = null
      setContextStaged(false)
      // The answer is saved but its background job is not: one same-id call
      // lets the runtime add just the job (it cannot answer or save twice).
      if (result.turn?.reconciliation_needed && result.turn.assistant_message_id) finishPostTurn(sent)

      // Superseded by a newer request, or the user left this conversation
      // while it was in flight. The turn is already durable on the backend
      // and will be there when they return to that thread — what must not
      // happen is writing it into the conversation they are looking at now.
      if (!lifecycle.owns(owned)) return true

      const response = result.response
      const thread = (result as { thread?: ConversationThread }).thread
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
      const replyText =
        response.text || response.errors?.join('; ') || response.warnings?.join('; ') || ''
      setMessages((prev) => [
        ...prev.map((m) => (m.id === optimisticId ? { ...m, pending: false } : m)),
        {
          id: `assistant-${response.run_id}`,
          thread_id: thread?.id ?? threadId ?? '',
          workspace_id: '',
          role: 'ASSISTANT',
          content: replyText,
          created_at: new Date().toISOString(),
          run_id: response.run_id,
          metadata: replyMetadata(response.metadata),
        },
      ])
      // an errors-only or warnings-only reply is not an answer: it shows at once, and the orb never says 回答中
      if (response.text) reveal.start(`assistant-${response.run_id}`, [...replyText].length)
      void refreshThreads()
    } catch (err) {
      // RUNTIME-CHAT-003D: a 4xx is a definite refusal — nothing was recorded,
      // the draft and uploads come back as they were. Anything else (no answer,
      // a 5xx) is UNKNOWN: the turn may already be saved, so the runtime is
      // asked (RUNTIME-DURABILITY-001: by client_turn_id), never resent on its own.
      setInput((prev) => prev || text)
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId))
      if (classifySendFailure(err) === 'definite') {
        attachments.setDelivery({ kind: 'failed', code: err instanceof RuntimeHttpError ? err.code : null })
        lastSend.current = null
      } else {
        if (!(err instanceof RuntimeHttpError)) setError(runtimeUnreachableCopy(t))
        attachments.setDelivery({ kind: 'unknown' })
        void reconcileRef.current()
      }
      // Nothing was recorded we could show; never leave a circuit "sending".
      if (lifecycle.owns(owned)) clearCircuit()
    } finally {
      inFlight.current = false
      // LIVING-004B (I3): one-shot — the switch goes OFF once this send settles
      // (completed, failed, timed out or cancelled); a retry reuses the send's own flag.
      setResearchArmed(false)
      setResearchKey(null)
      // Reasoning state is conversation state too: a late response must not
      // clear the spinner of a conversation it no longer owns. Whoever took
      // ownership already reset it synchronously.
      if (lifecycle.settle(owned)) setReasoning(false)
    }
    return true
  }, [input, reasoning, threadId, refreshThreads, lifecycle, t, beginCircuit, completeCircuit, clearCircuit, attachments, researchArmed, searchChoice, searchStatus])
  useEffect(() => {
    submitRef.current = () => void submit()
  }, [submit])

  /** After an unknown outcome, ask the runtime what it saved under this send's
   *  client_turn_id (RUNTIME-DURABILITY-001) before offering to send again. */
  const reconcile = useCallback(async () => {
    const sent = lastSend.current
    if (!sent) return
    attachments.setDelivery({ kind: 'checking' })
    try {
      const turn = await runtimeTurn(sent.key, sent.threadId)
      if (turn.state === 'USER_PERSISTED') {
        // Arrived, never answered: resending the same id resumes the answer.
        attachments.setDelivery({ kind: 'unanswered' })
        return
      }
      const detail = await runtimeGetThread(turn.thread_id)
      // It was delivered and answered: show the saved turn, drop the draft.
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
      void refreshThreads()
    } catch (err) {
      const notFound = err instanceof RuntimeHttpError && err.status === 404
      attachments.setDelivery({ kind: notFound ? 'not_delivered' : 'unknown' })
    }
  }, [attachments, refreshThreads])
  useEffect(() => {
    reconcileRef.current = () => void reconcile()
  }, [reconcile])

  const openThread = useCallback(
    async (id: string): Promise<boolean> => {
      setError(null)
      // Synchronously, before the await: from this instant any in-flight
      // request has lost ownership of the visible conversation, and the
      // screen is no longer the one waiting for it.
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
    [lifecycle, t, restoreLatestTurn],
  )

  // No server call: the thread is created by the first message, so pressing
  // "new" repeatedly cannot litter the history with empty conversations.
  const askAbout = useCallback((ctx: RuntimeSelectedContext, draft: string) => {
    carried.current = ctx
    setContextStaged(true)
    setInput(draft)
  }, [])

  const startNewThread = useCallback(() => {
    carried.current = null
    setContextStaged(false)
    setError(null)
    // The null -> null case: the blank conversation being abandoned and the
    // blank conversation being created are indistinguishable by thread id,
    // so the generation is what invalidates the in-flight request. It has to
    // happen here, synchronously, not in an effect.
    lifecycle.switchTo(null)
    reveal.finish()
    setReasoning(false)
    setThreadId(null)
    setThreadTitle('')
    rememberThreadId(null)
    setMessages([])
    clearCircuit()
    void refreshThreads()
  }, [lifecycle, refreshThreads, clearCircuit])

  /** An empty title is a no-op (it is how Escape cancels), never a blank title. */
  const renameThread = useCallback(async (id: string, rawTitle: string): Promise<boolean> => {
    const title = rawTitle.trim()
    if (!title) return false
    try {
      const updated = await runtimeRenameThread(id, title)
      if (id === threadId) setThreadTitle(updated.title)
      await refreshThreads()
      return true
    } catch (err) {
      setError(failureCopy(err, t))
      return false
    }
  }, [threadId, refreshThreads, t])

  const removeThread = useCallback(
    async (id: string): Promise<boolean> => {
      try {
        await runtimeDeleteThread(id)
      } catch (err) {
        setError(failureCopy(err, t))
        return false
      }
      if (id === threadId) {
        // Deleting the open conversation must clear the stream too — the
        // backend has already dropped it from the model's context, and an
        // in-flight request for it no longer owns anything visible.
        //
        // AUDIT-CORR-001-E: the spinner has to be cleared here too. Bumping
        // the generation without it left the deleted conversation's request
        // unable to clear `reasoning` on its way out, stranding the composer
        // disabled on a screen the request no longer owned.
        lifecycle.switchTo(null)
        reveal.finish()
        setReasoning(false)
        setThreadId(null)
        setThreadTitle('')
        setMessages([])
        clearCircuit()
        rememberThreadId(null)
      }
      await refreshThreads()
      return true
    },
    [threadId, refreshThreads, lifecycle, t, clearCircuit],
  )

  return {
    messages,
    threadId,
    threadTitle,
    threads,
    threadsState,
    refreshThreads,
    input,
    setInput,
    reasoning,
    phase,
    reveal,
    revealing,
    error,
    scrollRef,
    circuit,
    attachments,
    research: { armed: researchArmed, setArmed: setResearchArmed, activeKey: researchKey, searchChoice, setSearchChoice, searchStatus },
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
