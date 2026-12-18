import { memo, useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge, type BadgeTone } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { EmptyState } from '../../../components/EmptyState'
import { AssistantMessage } from '../../home/AssistantMessage'
import { ChatComposer } from './ChatComposer'
import { UserMessage } from '../../home/UserMessage'
import { AttachmentsProvider } from '../../home/attachments/attachmentsContext'
import { PHASES } from '../../home/phases'
import type { Conversation } from '../../home/useConversation'
import type { Reveal } from '../../home/reveal'
import type { StreamMessage } from '../../home/types'
import { useChatHighlights, type ChatExcerpt } from '../highlight/useChatHighlights'
import { HighlightPins, type PinHandlers } from './HighlightPins'
import { useMessageIds } from '../highlight/useMessageIds'
import { useToast } from '../../../components/useToast'
import { ThreadList } from './ThreadList'
import { FollowUps, SourceMix } from './AnswerShape'
import { canAskFollowUp } from './answerMix'
import { UsedLine } from './UsedLine'
import './chat.css'

function stickToBottom(el: HTMLElement | null) {
  if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 240) el.scrollTop = el.scrollHeight
}

const MessageRow = memo(function MessageRow({ m, sid, pins, pinHandlers, onAsk }: {
  m: StreamMessage
  sid: string | null
  pins: readonly ChatExcerpt[] | undefined
  pinHandlers: PinHandlers
  onAsk?: (q: string) => void
}) {
  const pinsEl = pins && <HighlightPins list={pins} on={pinHandlers} />
  return m.role === 'USER' ? (
    <div className="sn-hl-msg is-user" data-message-id={sid ?? undefined}>
      <UserMessage message={m} />
      {pinsEl}
    </div>
  ) : (
    <div className="sn-chat-turn sn-hl-msg" data-message-id={sid ?? undefined}>
      <AssistantMessage message={m} />
      {pinsEl}
      <SourceMix message={m} />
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
    <div className="sn-chat-turn sn-hl-msg is-revealing" data-message-id={sid ?? undefined} onClick={reveal.finish}>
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
  const hl = useChatHighlights(scrollRef, conv.threadId, messages, conv.threadTitle)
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
      <section className={`sn-chat-main${dragging ? ' is-dragging' : ''}`} aria-label={t('main.label')} {...drop}
        // On click, not mousedown: the press's own focus move comes first. A press on a control keeps the focus there.
        onClick={(e) => { if (!toggleRef.current?.contains(e.target as Node)) closeList(document.activeElement === document.body ? 'toggle' : null) }}>
        <div className="sn-chat-scroll" ref={scrollRef} {...hl.handlers}>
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
                <MessageRow key={m.id} m={m} sid={sid} pins={sid ? hl.pinsOf.get(sid) : undefined} pinHandlers={hl.pinHandlers}
                  onAsk={m === last && canAsk ? ask : undefined} />
              )
              return m.role === 'USER' ? row : (
                <RevealingTurn key={m.id} m={m} sid={sid} live={m === last} reveal={reveal} scrollRef={scrollRef}>{row}</RevealingTurn>
              )
            })}
            {reasoning && !conv.liveDraft && <PhaseLine phase={phase} stage={conv.streamStage} />}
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
        {hl.layer}
        {dragging && (
          <div className="sn-chat-drop" aria-hidden>
            <span>{t('main.dropHint')}</span>
          </div>
        )}
      </section>
    </div>
  )
}

export function PhaseLine({ phase, stage }: { phase: number; stage?: 'retrieving' | 'preparing' | null }) {
  const { t } = useTranslation('saiChat')
  const label = stage
    ? t(`phase.${stage}`)
    : phase === -2
      ? t('phase.failed')
      : phase < 0
        ? t('phase.sending')
        : t(`phase.${PHASES[phase].key}`)
  return (
    <div className="sai-msg sai-msg--sai sn-chat-phase" role="status">
      <span className="sn-chat-phase-dot" aria-hidden />
      {label}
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
  return (
    <div className="sai-msg sai-msg--user sn-chat-unsent">
      {conv.input.trim() && <div className="sai-msg__body">{conv.input}</div>}
      <div className="sn-chat-unsent-state" role="status">
        <Badge tone={UNSENT_TONE[d.kind] ?? 'warning'}>{t(`unsent.${d.kind}`)}</Badge>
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
    </div>
  )
}
