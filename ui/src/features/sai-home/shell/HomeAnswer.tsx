import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { AssistantMessage } from '../../home/AssistantMessage'
import { UserMessage } from '../../home/UserMessage'
import type { Conversation } from '../../home/useConversation'
import { PhaseLine } from '../chat/ChatView'
import { UsedLine } from '../chat/UsedLine'
import { DemoReplyLabel } from '../sandbox/Sandbox'
import { canContinue, lastTurn, recentMessages } from './answerTurn'

const noop = () => undefined

/**
 * HOME-CHAT-STAY: a question asked on Home is answered here, beside the orb
 * (UI-HCI-001: Sai's presence does not live in Chat). Its own input continues
 * the same thread through the conversation's draft and submit(); the center
 * composer is hidden while this card shows. It shows the thread's last
 * messages; "↗ 看完整對話" opens the whole thread in Chat.
 */
export function HomeAnswer({ conv, onOpenChat, onClose, onFocusChange }: { conv: Conversation; onOpenChat: () => void; onClose: () => void; onFocusChange: (focused: boolean) => void }) {
  const { t } = useTranslation('saiShell')
  const composing = useRef(false)
  const body = useRef<HTMLDivElement>(null)
  const shown = recentMessages(conv.messages)
  // Newest at the bottom: follow each new message and the phase line.
  useEffect(() => { body.current?.scrollTo({ top: body.current.scrollHeight }) }, [shown.length, conv.reasoning])
  if (!lastTurn(conv.messages).question && !conv.reasoning) return null
  const ready = canContinue(conv)
  // No override: submit() sends conv.input on conv.threadId, and puts the text back if the send fails.
  const send = () => { if (ready) void conv.submit() }
  return (
    <aside className="sn-answer" aria-label={t('answer.label')}>
      <div className="a-head">
        <span>{conv.threadTitle || t('answer.label')}</span>
        <button type="button" className="a-close" onClick={onClose} aria-label={t('common.close')}>×</button>
      </div>
      <button type="button" className="a-open" onClick={onOpenChat}>↗ {t('answer.openChat')}</button>
      <div className="a-body" ref={body} aria-live="polite">
        {shown.map((m) => m.role === 'USER' ? <UserMessage key={m.id} message={m} /> : (
          // .sn-chat-turn: the guided tour's "ask" step waits for one more of these; chat.css scopes its rules under .sn-chat.
          <div key={m.id} className="sn-chat-turn">
            <AssistantMessage message={m} mode="full" onWhyOpenChange={noop} onTraceReplay={noop} minimal />
            <UsedLine message={m} />
            <DemoReplyLabel />
          </div>
        ))}
        {conv.reasoning && <PhaseLine phase={conv.phase} />}
      </div>
      <form className="a-foot" onSubmit={(e) => { e.preventDefault(); send() }}>
        <textarea
          rows={1}
          value={conv.input}
          onChange={(e) => conv.setInput(e.target.value)}
          onFocus={() => onFocusChange(true)}
          onBlur={() => onFocusChange(false)}
          onCompositionStart={() => { composing.current = true }}
          onCompositionEnd={() => { composing.current = false }}
          onKeyDown={(e) => {
            // A CJK IME reports isComposing (or keyCode 229) while its candidate window is open.
            if (composing.current || e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return
            if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
          }}
          placeholder={t('answer.continue')}
          aria-label={t('answer.continue')}
        />
        <button type="submit" className="a-send" disabled={!ready} aria-label={t('composer.send')}>↑</button>
      </form>
    </aside>
  )
}
