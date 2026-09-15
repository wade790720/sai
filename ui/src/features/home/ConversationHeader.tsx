import { Maximize2, Minimize2, Minus, PanelLeft, Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { ConversationMode } from './conversationMode'

/**
 * Lightweight surface chrome (UI-HCI-001): who you are talking to, which
 * thread, and how much room the conversation should take. Deliberately not a
 * toolbar — mode controls, history and new conversation, nothing else.
 */
export function ConversationHeader({
  title,
  mode,
  onMode,
  onToggleHistory,
  onNewConversation,
}: {
  title: string
  mode: ConversationMode
  onMode: (next: ConversationMode) => void
  onToggleHistory: () => void
  onNewConversation: () => void
}) {
  const { t } = useTranslation('home')

  return (
    <header className="sai-surface__head">
      <div className="sai-surface__identity">
        <span className="sai-surface__mark" aria-hidden />
        <span className="sai-surface__title" title={title}>
          {title}
        </span>
      </div>

      <div className="sai-surface__actions">
        <button
          type="button"
          className="sai-home__icon-btn"
          onClick={onToggleHistory}
          aria-label={t('history.toggle')}
          title={t('history.toggle')}
        >
          <PanelLeft size={15} strokeWidth={1.7} />
        </button>
        <button
          type="button"
          className="sai-home__icon-btn"
          onClick={onNewConversation}
          aria-label={t('history.new')}
          title={t('history.new')}
        >
          <Plus size={15} strokeWidth={1.8} />
        </button>

        <span className="sai-surface__divider" aria-hidden />

        {mode !== 'compact' && (
          <button
            type="button"
            className="sai-home__icon-btn"
            onClick={() => onMode(mode === 'full' ? 'expanded' : 'compact')}
            aria-label={t(`mode.${mode === 'full' ? 'backToWorkspace' : 'collapse'}`)}
            title={t(`mode.${mode === 'full' ? 'backToWorkspace' : 'collapse'}`)}
          >
            <Minus size={15} strokeWidth={1.8} />
          </button>
        )}
        {mode !== 'full' && (
          <button
            type="button"
            className="sai-home__icon-btn"
            onClick={() => onMode(mode === 'compact' ? 'expanded' : 'full')}
            aria-label={t(`mode.${mode === 'compact' ? 'expand' : 'full'}`)}
            title={t(`mode.${mode === 'compact' ? 'expand' : 'full'}`)}
          >
            {mode === 'compact' ? (
              <Maximize2 size={14} strokeWidth={1.8} />
            ) : (
              <Minimize2 size={14} strokeWidth={1.8} style={{ transform: 'rotate(180deg)' }} />
            )}
          </button>
        )}
      </div>
    </header>
  )
}
