import { useTranslation } from 'react-i18next'
import { AssistantMessage } from '../../home/AssistantMessage'
import { UserMessage } from '../../home/UserMessage'
import type { Conversation } from '../../home/useConversation'
import { PhaseLine } from '../chat/ChatView'
import { UsedLine } from '../chat/UsedLine'
import { DemoReplyLabel } from '../sandbox/Sandbox'
import { lastTurn } from './answerTurn'

const noop = () => undefined

/**
 * HOME-CHAT-STAY: a question asked on Home is answered here, beside the orb
 * (UI-HCI-001: Sai's presence does not live in Chat). The same thread opens
 * in full from the dock; nothing here re-implements sending or ownership.
 */
export function HomeAnswer({ conv, onOpenChat, onClose }: { conv: Conversation; onOpenChat: () => void; onClose: () => void }) {
  const { t } = useTranslation('saiShell')
  const { question, answer } = lastTurn(conv.messages)
  if (!question && !conv.reasoning) return null
  return (
    <aside className="sn-answer" aria-label={t('answer.label')}>
      <div className="a-head">
        <span>{conv.threadTitle || t('answer.label')}</span>
        <button type="button" className="a-close" onClick={onClose} aria-label={t('common.close')}>×</button>
      </div>
      <div className="a-body" aria-live="polite">
        {question && <UserMessage message={question} />}
        {answer && (
          // .sn-chat-turn: the guided tour's "ask" step waits for this class; chat.css scopes its rules under .sn-chat.
          <div className="sn-chat-turn">
            <AssistantMessage message={answer} mode="full" onWhyOpenChange={noop} onTraceReplay={noop} minimal />
            <UsedLine message={answer} />
            <DemoReplyLabel />
          </div>
        )}
        {conv.reasoning && <PhaseLine phase={conv.phase} />}
      </div>
      <div className="a-foot"><button type="button" onClick={onOpenChat}>{t('answer.openChat')}</button></div>
    </aside>
  )
}
