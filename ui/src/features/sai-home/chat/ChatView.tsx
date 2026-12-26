import { memo, useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge, type BadgeTone } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { EmptyState } from '../../../components/EmptyState'
import { AssistantMessage } from '../../home/AssistantMessage'
import { ChatComposer } from './ChatComposer'
import { MarkdownMessage } from '../../home/MarkdownMessage'
import { UserMessage } from '../../home/UserMessage'
import { AttachmentsProvider } from '../../home/attachments/attachmentsContext'
import { PHASES } from '../../home/phases'
import type { Conversation } from '../../home/useConversation'
import type { Reveal } from '../../home/reveal'
import type { StreamMessage } from '../../home/types'
import { useAnswerFocus } from './openAnswer'
import { useMessageIds } from './useMessageIds'
import { useToast } from '../../../components/useToast'
import { ThreadList } from './ThreadList'
import { FollowUps, StoppedMark } from './AnswerShape'
import { canAskFollowUp } from './answerMix'
import { UsedLine } from './UsedLine'
import './chat.css'

function stickToBottom(el: HTMLElement | null) {
  if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 240) el.scrollTop = el.scrollHeight
}

const MessageRow = memo(function MessageRow({ m, sid, onAsk }: {
  m: StreamMessage
  sid: string | null
  onAsk?: (q: string) => void
}) {
  return m.role === 'USER' ? (
    <div className="sn-chat-msg is-user" data-message-id={sid ?? undefined}>
      <UserMessage message={m} />
    </div>
  ) : (
    <div className="sn-chat-turn sn-chat-msg" data-message-id={sid ?? undefined}>
      <AssistantMessage message={m} />
      <StoppedMark message={m} />
      <UsedLine message={m} />
      <FollowUps message={m} onAsk={onAsk} />
    </div>
  )
})

const unsubscribed = () => () => undefined

/**
 * Wraps every answer, so an answer that stops being the last keeps its subtree instead of remounting.
 * Only the `live` one (the last) subscribes to the reveal ticks, about 30 a second.
 */
function RevealingTurn({ m, sid, live, reveal, scrollRef, children }: {
  m: StreamMessage
  sid: string | null
  live: boolean
  reveal: Reveal
  scrollRef: RefObject<HTMLDivElement | null>
  children: ReactNode
}) {
  const shown = useSyncExternalStore(live ? reveal.subscribe : unsubscribed, () => (live ? reveal.shown(m.id) : null))
  const chars = useMemo(() => (live ? [...m.content] : []), [live, m.content])
  useLayoutEffect(() => stickToBottom(scrollRef.current), [shown, scrollRef])
  if (shown === null) return children
  return (
    // A press shows the whole answer at once; for the keyboard any key does (ChatView).
    <div role="presentation" className="sn-chat-turn sn-chat-msg is-revealing" data-message-id={sid ?? undefined} onClick={reveal.finish}>
      <div aria-hidden>
        <AssistantMessage message={{ ...m, content: chars.slice(0, shown).join('') }} />
      </div>
      <p className="sr-only">{m.content}</p>
    </div>
  )
}

export function ChatView({ conv, onComposerFocusChange }: { conv: Conversation; onComposerFocusChange: (focused: boolean) => void }) {
  const { t } = useTranslation('saiChat')
  const toast = useToast()
  const [dragging, setDragging] = useState(false)
  const [listOpen, setListOpen] = useState(false)
  const listId = useId()
  const toggleRef = useRef<HTMLButtonElement>(null)
  const listRef = useRef<HTMLElement>(null)
  const composerRef = useRef<HTMLDivElement>(null)
  const { scrollRef, messages, reasoning, phase, error, attachments } = conv
  const idOf = useMessageIds(conv.threadId, messages, reasoning)
  useAnswerFocus(scrollRef, messages)
  const last = messages[messages.length - 1]
  const { reveal, revealing: revealOn, submit } = conv
  const ask = useCallback((q: string) => void submit(q), [submit])
  const canAsk = canAskFollowUp(conv)
  const composerAttachments = useMemo(() => ({ ...attachments, delivery: null }), [attachments])

  useEffect(() => {
    if (!revealOn) return
    const skip = () => reveal.finish()
    window.addEventListener('keydown', skip)
    return () => window.removeEventListener('keydown', skip)
  }, [revealOn, reveal])

  // The list only opens under 1120px; open there, it would come back over the conversation on the next narrowing.
  useEffect(() => {
    const wide = window.matchMedia('(min-width: 1121px)')
    const reset = () => setListOpen(false)
    wide.addEventListener('change', reset)
    return () => wide.removeEventListener('change', reset)
  }, [])

  useEffect(() => {
    if (listOpen) (listRef.current?.querySelector<HTMLElement>('[aria-current="true"]') ?? listRef.current?.querySelector<HTMLElement>('button'))?.focus()
  }, [listOpen])

  const closeList = (focus: 'composer' | 'toggle' | null) => {
    if (!listOpen) return
    setListOpen(false)
    if (focus === 'composer') composerRef.current?.querySelector('textarea')?.focus()
    else if (focus === 'toggle') toggleRef.current?.focus()
  }

  useEffect(() => {
    if (error) toast(error, 'error')
  }, [error, toast])

  useLayoutEffect(() => {
    stickToBottom(scrollRef.current)
  }, [messages, reasoning, attachments.delivery, scrollRef])

  const drop = {
    onDragOver: (e: React.DragEvent) => {
      if (reasoning || !Array.from(e.dataTransfer.types).includes('Files')) return
      e.preventDefault()
      setDragging(true)
    },
    onDragLeave: (e: React.DragEvent) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false)
    },
    onDrop: (e: React.DragEvent) => {
      setDragging(false)
      if (e.isDefaultPrevented() || reasoning) return
      const files = Array.from(e.dataTransfer.files)
      if (!files.length) return
      e.preventDefault()
      attachments.addFiles(files)
    },
  }

  return (
    <div className={`sn-chat${listOpen ? ' is-list-open' : ''}`}>
      <ThreadList ref={listRef} conv={conv} id={listId} onPick={(byKeyboard) => closeList(byKeyboard ? 'composer' : 'toggle')} onClose={listOpen ? () => closeList('toggle') : undefined} />
      <section className={`sn-chat-main${dragging ? ' is-dragging' : ''}`} aria-label={t('main.label')}>
        {/* Files dropped anywhere over the conversation go to the composer; the keyboard adds them with its ＋ button.
            On click, not mousedown: the press's own focus move comes first. A press on a control keeps the focus there. */}
        <div className="sn-chat-scroll" ref={scrollRef} role="presentation" {...drop}
          onClick={(e) => { if (!toggleRef.current?.contains(e.target as Node)) closeList(document.activeElement === document.body ? 'toggle' : null) }}>
          <header className="sn-chat-head">
            <h2>{conv.threadTitle || t(messages.length ? 'untitled' : 'main.newTitle')}</h2>
            <Button ref={toggleRef} variant="text" className="sn-chat-listtoggle" aria-expanded={listOpen} aria-controls={listId} onClick={() => setListOpen(!listOpen)}>
              {t('list.toggle')}
            </Button>
          </header>
          <div className="sn-chat-stream">
            {messages.length === 0 && !reasoning && !attachments.delivery && <EmptyState title={t('main.empty')} />}
            {messages.map((m) => {
              const sid = idOf(m)
              const row = (
                <MessageRow key={m.id} m={m} sid={sid} onAsk={m === last && canAsk ? ask : undefined} />
              )
              return m.role === 'USER' ? row : (
                <RevealingTurn key={m.id} m={m} sid={sid} live={m === last} reveal={reveal} scrollRef={scrollRef}>{row}</RevealingTurn>
              )
            })}
            {reasoning && !conv.liveDraft && <PhaseLine phase={phase} stage={conv.streamStage} found={conv.streamFound} since={last?.created_at} />}
            <UnsentMessage conv={conv} />
          </div>
          <AttachmentsProvider value={composerAttachments}>
            <div ref={composerRef} className="sn-chat-composer">
              <ChatComposer
                value={conv.input}
                onChange={conv.setInput}
                onSubmit={() => void conv.submit()}
                disabled={reasoning}
                streaming={reasoning}
                onStop={conv.stop}
                onFocusChange={onComposerFocusChange}
              />
            </div>
          </AttachmentsProvider>
        </div>
        {dragging && (
          <div className="sn-chat-drop" aria-hidden>
            <span>{t('main.dropHint')}</span>
          </div>
        )}
      </section>
    </div>
  )
}

/** `since` is when the question was sent, so the seconds go on after the person looked at another screen. */
export function PhaseLine({ phase, stage, found = 0, since }: { phase: number; stage?: 'retrieving' | 'preparing' | null; found?: number; since?: string }) {
  const { t } = useTranslation('saiChat')
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [])
  const seconds = since ? Math.floor((now - Date.parse(since)) / 1000) : 0
  // `preparing` arrives when the material is ready, so what the person waits for from then on is the writing.
  const label = stage
    ? stage === 'preparing' && found > 0 ? t('phase.preparingFound', { count: found }) : t(`phase.${stage}`)
    : phase === -2
      ? t('phase.failed')
      : phase < 0
        ? t('phase.sending')
        : t(`phase.${PHASES[phase].key}`)
  return (
    <div className="sai-msg sai-msg--sai sn-chat-phase" role="status">
      <span className="sn-chat-phase-dot" aria-hidden />
      {label}
      {/* Hidden from screen readers: a status that changes every second would be read every second. */}
      {phase !== -2 && seconds > 0 && <span className="sn-chat-phase-time" aria-hidden>{t('phase.elapsed', { count: seconds })}</span>}
    </div>
  )
}

const UNSENT_TONE: Partial<Record<string, BadgeTone>> = { failed: 'error', not_delivered: 'error', checking: 'neutral' }

function UnsentMessage({ conv }: { conv: Conversation }) {
  const { t } = useTranslation('saiChat')
  const d = conv.attachments.delivery
  if (!d) return null
  const canRetry = d.kind === 'failed' || d.kind === 'unanswered' || d.kind === 'not_delivered'
  const busy = conv.reasoning || conv.attachments.busy
  const partial = conv.brokenAnswer
  const state = (
    <div className="sn-chat-unsent-state" role="status">
      <Badge tone={UNSENT_TONE[d.kind] ?? 'warning'}>{t(partial && d.kind === 'unanswered' ? 'phase.failed' : `unsent.${d.kind}`)}</Badge>
      {canRetry && (
        <Button onClick={() => void conv.submit()} disabled={busy}>
          {t('unsent.retry')}
        </Button>
      )}
      {d.kind === 'unknown' && (
        <Button onClick={() => void conv.reconcile()} disabled={busy}>
          {t('unsent.check')}
        </Button>
      )}
    </div>
  )
  return (
    <>
      <div className="sai-msg sai-msg--user sn-chat-unsent">
        {conv.input.trim() && <div className="sai-msg__body">{conv.input}</div>}
        {!partial && state}
      </div>
      {partial && (
        <div className="sn-chat-turn sn-chat-msg">
          <div className="sai-msg sai-msg--sai"><MarkdownMessage content={partial} /></div>
          {state}
        </div>
      )}
    </>
  )
}
