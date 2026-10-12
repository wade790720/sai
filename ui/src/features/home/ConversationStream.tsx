import { useLayoutEffect, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { AssistantMessage } from './AssistantMessage'
import { UserMessage } from './UserMessage'
import type { ConversationMode } from './conversationMode'
import { PHASES } from './phases'
import type { StreamMessage } from './types'

/**
 * The one message renderer, shared by every conversation mode (UI-HCI-001).
 *
 * Compact/expanded/full differ in width and chrome, never in how a message is
 * built — there is deliberately no second implementation to drift.
 */
export function ConversationStream({
  messages,
  reasoning,
  phase,
  error,
  mode,
  scrollRef,
  onWhyOpenChange,
  onTraceReplay,
}: {
  messages: StreamMessage[]
  reasoning: boolean
  phase: number
  error: string | null
  mode: ConversationMode
  scrollRef: RefObject<HTMLDivElement | null>
  onWhyOpenChange: (open: boolean) => void
  /** WORLD-UI-003: replay a turn's execution path under Sai Core. */
  onTraceReplay: (runId: string) => void
}) {
  const { t } = useTranslation('home')

  // Keep the newest turn in view without fighting the user's own scrolling
  // when they are reading back through history. Opening Why is deliberately
  // not a dependency — expanding provenance must not move the page.
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el) return
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    if (distanceFromBottom < 240) el.scrollTop = el.scrollHeight
  }, [messages, reasoning, scrollRef])

  return (
    <div className="sai-stream" ref={scrollRef}>
      <div className={`sai-stream__inner sai-stream__inner--${mode}`}>
        {messages.map((message) =>
          message.role === 'USER' ? (
            <UserMessage key={message.id} message={message} />
          ) : (
            <AssistantMessage
              key={message.id}
              message={message}
              mode={mode}
              onWhyOpenChange={onWhyOpenChange}
              onTraceReplay={onTraceReplay}
            />
          ),
        )}

        {/* Truthful runtime state, not fabricated token streaming. The
            transcript above stays visible the whole time. */}
        {reasoning && (
          <div className="sai-msg sai-msg--sai">
            <ul className="sai-home__phases sai-home__phases--inline">
              {phase === -2 && <li className="sai-home__phase" role="status">{t('presence.failed')}</li>}
              {phase === -1 && <li className="sai-home__phase" role="status">{t('input.sending')}</li>}
              {PHASES.slice(phase < 0 ? 0 : phase, phase < 0 ? 0 : phase + 1).map((p) => (
                <li
                  key={p.key}
                  className="sai-home__phase is-active"
                  role="status"
                >
                  <span className="sai-home__phase-dot" aria-hidden />
                  {t(`phase.${p.key}`)}
                </li>
              ))}
            </ul>
          </div>
        )}

        {error && <p className="sai-home__error">{error}</p>}
      </div>
    </div>
  )
}
