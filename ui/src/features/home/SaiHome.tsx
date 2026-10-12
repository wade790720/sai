import { AnimatePresence } from 'framer-motion'
import {
  BookOpen,
  Check,
  Database,
  Home,
  PanelLeft,
  Pencil,
  Plus,
  Search,
  Settings,
  Trash2,
  X,
} from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router-dom'
import {
  runtimeChat,
  runtimeDeleteThread,
  runtimeGetThread,
  runtimeListThreads,
  runtimeTurn,
  RuntimeHttpError,
  runtimeOpenThread,
  runtimeRenameThread,
  type CognitionJobStatus,
  type ConversationThread,
} from '../../lib/runtimeApi'
import { getRuntimeReachability } from '../../lib/runtimeConnection'
import { LanguageSwitcher } from '../../i18n/LanguageSwitcher'
import { ConversationComposer } from './ConversationComposer'
import { classifySendFailure, pendingSend, type PendingSend } from './attachments/model'
import { AttachmentsProvider, useAttachmentsState } from './attachments/useAttachments'
import { runtimeSearchStatus, type SearchStatus } from '../../lib/runtimeApi'
import { ResearchProvider } from './ResearchPanel'
import { ConversationSurface } from './ConversationSurface'
import type { ConversationMode } from './conversationMode'
import { ConversationLifecycle } from './conversationOwnership'
import { phaseIndexFor } from './phases'
import { presenceLabel } from './presenceLabel'
import { SaiPresence } from './SaiPresence'
import { RuntimeCircuit } from '../runtime/RuntimeCircuit'
import { openGlobalSearch } from '../search/openGlobalSearch'
import { useRuntimeCircuit } from '../runtime/useRuntimeCircuit'
import type { SaiCoreState } from './coreStateParams'
import type { StreamMessage } from './types'
import './homeUx.css'

const PHASE_POLL_MS = 450

const NAV = [
  { to: '/', icon: Home, key: 'home' },
  { to: '/knowledge', icon: Database, key: 'knowledge' },
  { to: '/docs', icon: BookOpen, key: 'docs' },
  { to: '/settings', icon: Settings, key: 'settings' },
] as const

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

/**
 * Sai Home (UI-HCI-001).
 *
 * The stage owns one persistent Sai Core and one adaptive conversation
 * surface. Conversation mode is presentation state: it resizes the surface and
 * repositions the Core, and never touches the thread, the transcript, or the
 * model's bounded session.
 */
const chatOpts = (sent: PendingSend) => ({
  thread_id: sent.threadId ?? undefined,
  attachment_ids: sent.attachmentIds,
  vision_consent: sent.consent,
  client_turn_id: sent.key,
  research_mode: sent.research || undefined,
  search_consent: sent.search ?? undefined,
})

/** Same id, same payload: the runtime can only replay the saved answer and
 *  enqueue its missing background job. Best effort — the turn status says the rest. */
function finishPostTurn(sent: PendingSend) {
  void runtimeChat(sent.text, chatOpts(sent)).catch(() => undefined)
}

export function SaiHome() {
  const { t, i18n } = useTranslation('home')
  const location = useLocation()

  const [messages, setMessages] = useState<StreamMessage[]>([])
  const [threadId, setThreadId] = useState<string | null>(null)
  const [threadTitle, setThreadTitle] = useState('')
  const [threads, setThreads] = useState<ConversationThread[]>([])
  const [mode, setMode] = useState<ConversationMode>('compact')
  const [historyOpen, setHistoryOpen] = useState(false)
  const [input, setInput] = useState('')
  const [reasoning, setReasoning] = useState(false)
  const [phase, setPhase] = useState(-1)
  const [error, setError] = useState<string | null>(null)
  const [clock, setClock] = useState(() => new Date())
  const [composerFocused, setComposerFocused] = useState(false)
  const [whyOpen, setWhyOpen] = useState(false)
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const scrollRef = useRef<HTMLDivElement>(null)
  // AUDIT-CORR-001 F01 (frontend half): a response that arrives after the
  // user has moved on must not be applied, and a response that is still ours
  // must be. Both decisions live in one object rather than in loose refs the
  // component has to recombine correctly — see conversationOwnership.ts.
  // `reasoning` mirrors lifecycle.isReasoning() at every site that changes it.
  const [lifecycle] = useState(() => new ConversationLifecycle())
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

  const hasConversation = messages.length > 0

  // Only real states drive the Core. `using_context` is not a guess about what
  // Sai is feeling — it is shown exactly while recorded provenance is on
  // screen, which is the one moment we can honestly claim it.
  const coreState: SaiCoreState = reasoning && phase !== -2 ? 'reasoning' : whyOpen ? 'using_context' : 'idle'

  useEffect(() => {
    const id = setInterval(() => setClock(new Date()), 30_000)
    return () => clearInterval(id)
  }, [])

  const refreshThreads = useCallback(async () => {
    try {
      setThreads(await runtimeListThreads())
    } catch {
      // History is a convenience surface; a runtime that is down should not
      // break the composer.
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
    void (async () => {
      try {
        const detail = await runtimeOpenThread(last)
        lifecycle.switchTo(detail.id)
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

  const submit = useCallback(async () => {
    let text = input.trim()
    if (reasoning || attachments.busy || inFlight.current) return
    if (!text && attachments.ids.length) text = t('attachments.defaultPrompt')
    if (!text) return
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
    const sent = pendingSend(lastSend.current, { text, threadId, attachmentIds, consent, research, search })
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
      // The answer is saved but its background job is not: one same-id call
      // lets the runtime add just the job (it cannot answer or save twice).
      if (result.turn?.reconciliation_needed && result.turn.assistant_message_id) finishPostTurn(sent)

      // Superseded by a newer request, or the user left this conversation
      // while it was in flight. The turn is already durable on the backend
      // and will be there when they return to that thread — what must not
      // happen is writing it into the conversation they are looking at now.
      if (!lifecycle.owns(owned)) return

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
          metadata: {
            truncated: Boolean(response.metadata?.truncated),
            citations: Array.isArray(response.metadata?.citations)
              ? response.metadata.citations
              : [],
            growth_receipt: response.metadata?.growth_receipt,
            read_sources: Array.isArray(response.metadata?.read_sources) ? response.metadata.read_sources : [],
            // RUNTIME-CHAT-003B/C: what the runtime did with each attachment.
            attachment_reads: Array.isArray(response.metadata?.attachment_reads) ? response.metadata.attachment_reads : [],
            // WORLD-001E.2: growth/world/domain_formation now run as a
            // background job (response-first) instead of returning a
            // synchronous growth_receipt — this is what AssistantMessage
            // polls to show a quiet "world updating" state.
            cognition: response.metadata?.cognition,
            // LIVING-004B: the research run behind this answer, if any.
            research: response.metadata?.research,
          },
        },
      ])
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
    async (id: string) => {
      setError(null)
      // Synchronously, before the await: from this instant any in-flight
      // request has lost ownership of the visible conversation, and the
      // screen is no longer the one waiting for it.
      lifecycle.switchTo(id)
      setReasoning(false)
      try {
        const detail = await runtimeOpenThread(id)
        setThreadId(detail.id)
        setThreadTitle(detail.title ?? '')
        rememberThreadId(detail.id)
        setMessages(detail.messages ?? [])
        restoreLatestTurn(detail.messages ?? [])
        setHistoryOpen(false)
        // Mode is deliberately preserved — opening an old thread is not a
        // reason to take over the screen.
        requestAnimationFrame(() => {
          const el = scrollRef.current
          if (el) el.scrollTop = el.scrollHeight
        })
      } catch {
        setError(runtimeUnreachableCopy(t))
      }
    },
    [lifecycle, t, restoreLatestTurn],
  )

  // No server call: the thread is created by the first message, so pressing
  // "new" repeatedly cannot litter the history with empty conversations.
  const startNewThread = useCallback(() => {
    setError(null)
    // The null -> null case: the blank conversation being abandoned and the
    // blank conversation being created are indistinguishable by thread id,
    // so the generation is what invalidates the in-flight request. It has to
    // happen here, synchronously, not in an effect.
    lifecycle.switchTo(null)
    setReasoning(false)
    setThreadId(null)
    setThreadTitle('')
    rememberThreadId(null)
    setMessages([])
    clearCircuit()
    setMode('compact')
    setHistoryOpen(false)
    void refreshThreads()
  }, [lifecycle, refreshThreads, clearCircuit])

  const beginRename = useCallback((thread: ConversationThread) => {
    setRenamingId(thread.id)
    setRenameDraft(thread.title)
  }, [])

  const commitRename = useCallback(async () => {
    const id = renamingId
    const title = renameDraft.trim()
    setRenamingId(null)
    // An empty draft is how Escape cancels, so it is a no-op rather than an
    // attempt to blank the title.
    if (!id || !title) return
    try {
      const updated = await runtimeRenameThread(id, title)
      if (id === threadId) setThreadTitle(updated.title)
      await refreshThreads()
    } catch {
      setError(runtimeUnreachableCopy(t))
    }
  }, [renamingId, renameDraft, threadId, refreshThreads, t])

  const removeThread = useCallback(
    async (thread: ConversationThread) => {
      setConfirmingDeleteId(null)
      try {
        await runtimeDeleteThread(thread.id)
      } catch {
        setError(runtimeUnreachableCopy(t))
        return
      }
      if (thread.id === threadId) {
        // Deleting the open conversation must clear the stream too — the
        // backend has already dropped it from the model's context, and an
        // in-flight request for it no longer owns anything visible.
        //
        // AUDIT-CORR-001-E: the spinner has to be cleared here too. Bumping
        // the generation without it left the deleted conversation's request
        // unable to clear `reasoning` on its way out, stranding the composer
        // disabled on a screen the request no longer owned.
        lifecycle.switchTo(null)
        setReasoning(false)
        setThreadId(null)
        setThreadTitle('')
        setMessages([])
        clearCircuit()
        rememberThreadId(null)
      }
      await refreshThreads()
    },
    [threadId, refreshThreads, lifecycle, t, clearCircuit],
  )

  const stageMode = hasConversation ? mode : 'idle'
  const observedPresence = presenceLabel({ pending: reasoning, phase, delivery: attachments.delivery, error: Boolean(error), inspecting: whyOpen,
    latestRunId: [...messages].reverse().find((m) => m.role === 'ASSISTANT')?.run_id, trace: circuit.state.trace })

  // Replaying a past turn draws it under Sai Core — bring the Core into view
  // if the conversation was covering it.
  const replayTurn = useCallback(
    (runId: string) => {
      setMode((m) => (m === 'full' ? 'compact' : m))
      void loadCircuit(runId, 'replay')
    },
    [loadCircuit],
  )

  return (
    <AttachmentsProvider value={attachments}>
    <ResearchProvider
      value={{
        armed: researchArmed,
        setArmed: setResearchArmed,
        activeKey: researchKey,
        searchChoice,
        setSearchChoice,
        searchStatus,
      }}
    >
    <div className="sai-home">
      <nav className="sai-home__rail" aria-label={t('nav.label')}>
        {NAV.map(({ to, icon: Icon, key }) => {
          const active = location.pathname === to
          return (
            <Link
              key={key}
              to={to}
              className={`sai-home__rail-btn${active ? ' is-active' : ''}`}
              aria-label={t(`nav.${key}`)}
              aria-current={active ? 'page' : undefined}
              title={t(`nav.${key}`)}
            >
              <Icon size={19} strokeWidth={1.6} />
              <span className="sai-home__rail-label">{t(`nav.${key}`)}</span>
            </Link>
          )
        })}
      </nav>

      {historyOpen && (
        <aside className="sai-home__history" aria-label={t('history.title')}>
          <div className="sai-home__history-head">
            <span>{t('history.title')}</span>
            <button
              type="button"
              className="sai-home__icon-btn"
              onClick={startNewThread}
              aria-label={t('history.new')}
              title={t('history.new')}
            >
              <Plus size={15} strokeWidth={1.8} />
            </button>
          </div>
          <div className="sai-home__history-list">
            {threads.length === 0 && <p className="sai-home__history-empty">{t('history.empty')}</p>}
            {threads.map((thread) => (
              <div
                key={thread.id}
                className={`sai-home__thread${thread.id === threadId ? ' is-active' : ''}`}
              >
                {renamingId === thread.id ? (
                  <input
                    className="sai-home__thread-rename"
                    value={renameDraft}
                    autoFocus
                    onChange={(e) => setRenameDraft(e.target.value)}
                    onBlur={() => void commitRename()}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                        e.preventDefault()
                        void commitRename()
                      }
                      if (e.key === 'Escape') {
                        setRenameDraft('')
                        setRenamingId(null)
                      }
                    }}
                    aria-label={t('history.rename')}
                  />
                ) : (
                  <>
                    <button
                      type="button"
                      className="sai-home__thread-open"
                      onClick={() => void openThread(thread.id)}
                    >
                      <span className="sai-home__thread-title">{thread.title}</span>
                      <span className="sai-home__thread-meta">
                        {new Date(thread.updated_at).toLocaleDateString(i18n.language, {
                          month: 'short',
                          day: 'numeric',
                        })}
                      </span>
                    </button>
                    {confirmingDeleteId === thread.id ? (
                      // Confirmed in-app rather than with window.confirm, which
                      // embedded browsers suppress — the click would silently
                      // do nothing.
                      <span className="sai-home__thread-actions is-confirming">
                        <span className="sai-home__thread-confirm">{t('history.confirm')}</span>
                        <button
                          type="button"
                          className="sai-home__thread-action sai-home__thread-action--danger"
                          onClick={() => void removeThread(thread)}
                          aria-label={t('history.delete')}
                          title={t('history.delete')}
                        >
                          <Check size={13} strokeWidth={2.1} />
                        </button>
                        <button
                          type="button"
                          className="sai-home__thread-action"
                          onClick={() => setConfirmingDeleteId(null)}
                          aria-label={t('history.cancel')}
                          title={t('history.cancel')}
                        >
                          <X size={13} strokeWidth={2.1} />
                        </button>
                      </span>
                    ) : (
                      <span className="sai-home__thread-actions">
                        <button
                          type="button"
                          className="sai-home__thread-action"
                          onClick={() => beginRename(thread)}
                          aria-label={t('history.rename')}
                          title={t('history.rename')}
                        >
                          <Pencil size={13} strokeWidth={1.7} />
                        </button>
                        <button
                          type="button"
                          className="sai-home__thread-action sai-home__thread-action--danger"
                          onClick={() => setConfirmingDeleteId(thread.id)}
                          aria-label={t('history.delete')}
                          title={t('history.delete')}
                        >
                          <Trash2 size={13} strokeWidth={1.7} />
                        </button>
                      </span>
                    )}
                  </>
                )}
              </div>
            ))}
          </div>
        </aside>
      )}

      <div className="sai-home__body">
        <header className="sai-home__topbar">
          <div className="sai-home__topbar-left">
            <button
              type="button"
              className="sai-home__icon-btn"
              onClick={() => setHistoryOpen((v) => !v)}
              aria-label={t('history.toggle')}
              aria-expanded={historyOpen}
              title={t('history.toggle')}
            >
              <PanelLeft size={16} strokeWidth={1.7} />
            </button>
            <span className="sai-home__brand">Sai</span>
          </div>
          <div className="sai-home__topbar-right">
            <LanguageSwitcher className="sai-home__language" />
            <button type="button" className="sai-home__icon-btn" onClick={openGlobalSearch} aria-label={t('common:search.title')} title={`${t('common:search.title')} · Ctrl/⌘ K`}>
              <Search size={16} strokeWidth={1.8} />
            </button>
            <button
              type="button"
              className="sai-home__icon-btn"
              onClick={startNewThread}
              aria-label={t('history.new')}
              title={t('history.new')}
            >
              <Plus size={16} strokeWidth={1.8} />
            </button>
            <time className="sai-home__clock">
              {clock.toLocaleString(i18n.language, {
                weekday: 'short',
                month: 'short',
                day: 'numeric',
                hour: 'numeric',
                minute: '2-digit',
              })}
            </time>
          </div>
        </header>

        <main className={`sai-stage sai-stage--${stageMode}`}>
          <SaiPresence
            state={coreState}
            attentive={composerFocused}
            showGreeting={!hasConversation}
            concealed={mode === 'full' && hasConversation}
            statusLabel={observedPresence ? t(observedPresence) : undefined}
            circuit={hasConversation ? <RuntimeCircuit state={circuit.state} /> : null}
          />

          <AnimatePresence>
            {hasConversation && (
              <ConversationSurface
                key="surface"
                mode={mode}
                onMode={(next) => {
                  setMode(next)
                  if (next === 'full') circuit.state.setExpanded(false)
                }}
                title={threadTitle || t('history.untitled')}
                messages={messages}
                reasoning={reasoning}
                phase={phase}
                error={error}
                scrollRef={scrollRef}
                input={input}
                onInput={setInput}
                onSubmit={() => void submit()}
                onToggleHistory={() => setHistoryOpen((v) => !v)}
                onNewConversation={startNewThread}
                onComposerFocusChange={setComposerFocused}
                onWhyOpenChange={setWhyOpen}
                onTraceReplay={replayTurn}
              />
            )}
          </AnimatePresence>

          {!hasConversation && (
            <>
              <ConversationComposer
                value={input}
                onChange={setInput}
                onSubmit={() => void submit()}
                disabled={reasoning}
                onFocusChange={setComposerFocused}
                variant="center"
              />
              {error && <p className="sai-home__error sai-stage__error">{error}</p>}
              <p className="sai-home__quote">{t('idle.quote')}</p>
            </>
          )}
        </main>
      </div>
    </div>
    </ResearchProvider>
    </AttachmentsProvider>
  )
}
