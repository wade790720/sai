import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge, type BadgeTone } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { EmptyState } from '../../../components/EmptyState'
import { AssistantMessage } from '../../home/AssistantMessage'
import { ChatComposer } from './ChatComposer'
import { UserMessage } from '../../home/UserMessage'
import { AttachmentsProvider } from '../../home/attachments/useAttachments'
import { PHASES } from '../../home/phases'
import type { Conversation } from '../../home/useConversation'
import { useChatHighlights } from '../highlight/useChatHighlights'
import { useMessageIds } from '../highlight/useMessageIds'
import { useToast } from '../../../components/Toast'
import { ThreadList } from './ThreadList'
import { AnswerShape } from './AnswerShape'
import { canAskFollowUp } from './answerMix'
import { UsedLine } from './UsedLine'
import './chat.css'

const noop = () => undefined

/**
 * The V4 conversation (plan §2.2, M1): history on the left, the stream and a
 * sticky composer on the right. All send, retry and ownership rules stay in
 * useConversation; this file only decides what the person sees.
 */
export function ChatView({ conv, onComposerFocusChange }: { conv: Conversation; onComposerFocusChange: (focused: boolean) => void }) {
  const { t } = useTranslation('saiChat')
  const toast = useToast()
  const [dragging, setDragging] = useState(false)
  const { scrollRef, messages, reasoning, phase, error, attachments } = conv
  const idOf = useMessageIds(conv.threadId, messages, reasoning)
  const hl = useChatHighlights(scrollRef, conv.threadId, messages, conv.threadTitle)
  // Only the newest answer can be revealing; how much of it shows comes from the same store the orbs read.
  const last = messages[messages.length - 1]
  const { reveal } = conv
  const revealShown = useSyncExternalStore(reveal.subscribe, () => (last ? reveal.shown(last.id) : null))
  const revealOn = revealShown !== null

  // Any key shows the whole answer at once.
  useEffect(() => {
    if (!revealOn) return
    const skip = () => reveal.finish()
    window.addEventListener('keydown', skip)
    return () => window.removeEventListener('keydown', skip)
  }, [revealOn, reveal])

  // Transient (plan §1 principle 4): a failure is a toast. UIUX-FIX-COPY-001: it says what
  // went wrong (unreachable, refused, not found), so it is the conversation's own text.
  useEffect(() => {
    if (error) toast(error, 'error')
  }, [error, toast])

  // Follow the newest turn only when the reader is already near the bottom (as ConversationStream).
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 240) el.scrollTop = el.scrollHeight
  }, [messages, reasoning, attachments.delivery, scrollRef, revealShown])

  // A drop on the composer is already handled there; one sent while a reply is
  // pending would be marked sent with that reply, so it is refused like the '+' button.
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
    <div className="sn-chat">
      <ThreadList conv={conv} />
      <section className={`sn-chat-main${dragging ? ' is-dragging' : ''}`} aria-label={t('main.label')} {...drop}>
        <div className="sn-chat-scroll" ref={scrollRef} {...hl.handlers}>
          <header className="sn-chat-head">
            <h2>{conv.threadTitle || t(messages.length ? 'untitled' : 'main.newTitle')}</h2>
          </header>
          <div className="sn-chat-stream">
            {messages.length === 0 && !reasoning && !attachments.delivery && <EmptyState title={t('main.empty')} />}
            {messages.map((m, i) => {
              // Only a message with its server id can be highlighted (the anchor stores that id).
              const sid = idOf(m)
              return m.role === 'USER' ? (
                <div key={m.id} className="sn-hl-msg is-user" data-message-id={sid ?? undefined}>
                  <UserMessage message={m} />
                  {sid && hl.pins(sid)}
                </div>
              ) : m === last && revealOn ? (
                // Sighted readers see the text grow and can click to see it all; screen readers get the full answer once.
                <div key={m.id} className="sn-chat-turn sn-hl-msg is-revealing" data-message-id={sid ?? undefined} onClick={reveal.finish}>
                  <div aria-hidden>
                    <AssistantMessage message={{ ...m, content: [...m.content].slice(0, revealShown).join('') }} mode="full" onWhyOpenChange={noop} onTraceReplay={noop} minimal />
                  </div>
                  <p className="sr-only">{m.content}</p>
                </div>
              ) : (
                <div key={m.id} className="sn-chat-turn sn-hl-msg" data-message-id={sid ?? undefined}>
                  <AssistantMessage message={m} mode="full" onWhyOpenChange={noop} onTraceReplay={noop} minimal />
                  {sid && hl.pins(sid)}
                  <AnswerShape message={m} onAsk={i === messages.length - 1 && canAskFollowUp(conv) ? (q) => void conv.submit(q) : undefined} />
                  <UsedLine message={m} />
                </div>
              )
            })}
            {reasoning && <PhaseLine phase={phase} />}
            <UnsentMessage conv={conv} />
          </div>
          {/* Delivery state is drawn on the unsent message above, so the tray's own banner is turned off here. */}
          <AttachmentsProvider value={{ ...attachments, delivery: null }}>
            <div className="sn-chat-composer">
              <ChatComposer
                value={conv.input}
                onChange={conv.setInput}
                onSubmit={() => void conv.submit()}
                disabled={reasoning}
                onFocusChange={onComposerFocusChange}
                variant="panel"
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

/** Truthful runtime state while waiting (no fabricated streaming). Also drawn on the Home answer card. */
export function PhaseLine({ phase }: { phase: number }) {
  const { t } = useTranslation('saiChat')
  const label = phase === -2 ? t('phase.failed') : phase < 0 ? t('phase.sending') : t(`phase.${PHASES[phase].key}`)
  return (
    <div className="sai-msg sai-msg--sai sn-chat-phase" role="status">
      <span className="sn-chat-phase-dot" aria-hidden />
      {label}
    </div>
  )
}

/** Not sent is an error; still being checked is neutral; the rest (may be saved, no answer yet) need a look. */
const UNSENT_TONE: Partial<Record<string, BadgeTone>> = { failed: 'error', not_delivered: 'error', checking: 'neutral' }

/**
 * A send that did not land stays on screen as the person's own message
 * (plan §1 principle 3). Retry calls submit() with the same text, which reuses
 * the same client_turn_id, so the runtime cannot save the turn twice.
 */
function UnsentMessage({ conv }: { conv: Conversation }) {
  const { t } = useTranslation('saiChat')
  const d = conv.attachments.delivery
  if (!d) return null
  // 'unknown' / 'checking': the turn may already be saved, so no resend until reconcile settles.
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
