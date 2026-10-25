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
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router-dom'
import type { ConversationThread } from '../../lib/runtimeApi'
import { LanguageSwitcher } from '../../i18n/LanguageSwitcher'
import { ConversationComposer } from './ConversationComposer'
import { AttachmentsProvider } from './attachments/useAttachments'
import { ResearchProvider } from './ResearchPanel'
import { ConversationSurface } from './ConversationSurface'
import type { ConversationMode } from './conversationMode'
import { presenceLabel } from './presenceLabel'
import { SaiPresence } from './SaiPresence'
import { RuntimeCircuit } from '../runtime/RuntimeCircuit'
import { openGlobalSearch } from '../search/openGlobalSearch'
import type { SaiCoreState } from './coreStateParams'
import { useConversation } from './useConversation'

const NAV = [
  { to: '/', icon: Home, key: 'home' },
  { to: '/knowledge', icon: Database, key: 'knowledge' },
  // The /docs portal exists in a dev build only (DEV-DOCS-PORTAL-001).
  ...(import.meta.env.DEV ? [{ to: '/docs', icon: BookOpen, key: 'docs' } as const] : []),
  { to: '/settings', icon: Settings, key: 'settings' },
] as const

/**
 * Sai Home (UI-HCI-001).
 *
 * The stage owns one persistent Sai Core and one adaptive conversation
 * surface. Conversation mode is presentation state: it resizes the surface and
 * repositions the Core, and never touches the thread, the transcript, or the
 * model's bounded session. The conversation itself lives in useConversation.
 */
export function SaiHome() {
  const { t, i18n } = useTranslation('home')
  const location = useLocation()
  const conv = useConversation()
  const { messages, threadId, threadTitle, threads, input, setInput, reasoning, phase, error, scrollRef, circuit, attachments, submit } = conv
  const { load: loadCircuit } = circuit

  const [mode, setMode] = useState<ConversationMode>('compact')
  const [historyOpen, setHistoryOpen] = useState(false)
  const [clock, setClock] = useState(() => new Date())
  const [composerFocused, setComposerFocused] = useState(false)
  const [whyOpen, setWhyOpen] = useState(false)
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null)
  const [renameDraft, setRenameDraft] = useState('')

  const hasConversation = messages.length > 0

  // Only real states drive the Core. `using_context` is not a guess about what
  // Sai is feeling — it is shown exactly while recorded provenance is on
  // screen, which is the one moment we can honestly claim it.
  const coreState: SaiCoreState = reasoning && phase !== -2 ? 'reasoning' : whyOpen ? 'using_context' : 'idle'

  useEffect(() => {
    const id = setInterval(() => setClock(new Date()), 30_000)
    return () => clearInterval(id)
  }, [])

  const openThread = useCallback(
    async (id: string) => {
      // Mode is deliberately preserved — opening an old thread is not a
      // reason to take over the screen.
      if (await conv.openThread(id)) setHistoryOpen(false)
    },
    [conv],
  )

  const startNewThread = useCallback(() => {
    conv.startNewThread()
    setMode('compact')
    setHistoryOpen(false)
  }, [conv])

  const beginRename = useCallback((thread: ConversationThread) => {
    setRenamingId(thread.id)
    setRenameDraft(thread.title)
  }, [])

  const commitRename = useCallback(async () => {
    const id = renamingId
    setRenamingId(null)
    if (id) await conv.renameThread(id, renameDraft)
  }, [renamingId, renameDraft, conv])

  const removeThread = useCallback(
    async (thread: ConversationThread) => {
      setConfirmingDeleteId(null)
      await conv.removeThread(thread.id)
    },
    [conv],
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
    <ResearchProvider value={conv.research}>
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
