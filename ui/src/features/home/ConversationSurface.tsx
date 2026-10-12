import { motion, useReducedMotion } from 'framer-motion'
import type { RefObject } from 'react'
import { ConversationComposer } from './ConversationComposer'
import { ConversationHeader } from './ConversationHeader'
import { ConversationStream } from './ConversationStream'
import type { ConversationMode } from './conversationMode'
import type { StreamMessage } from './types'

export function ConversationSurface({
  mode,
  onMode,
  title,
  messages,
  reasoning,
  phase,
  error,
  scrollRef,
  input,
  onInput,
  onSubmit,
  onToggleHistory,
  onNewConversation,
  onComposerFocusChange,
  onWhyOpenChange,
  onTraceReplay,
}: {
  mode: ConversationMode
  onMode: (next: ConversationMode) => void
  title: string
  messages: StreamMessage[]
  reasoning: boolean
  phase: number
  error: string | null
  scrollRef: RefObject<HTMLDivElement | null>
  input: string
  onInput: (next: string) => void
  onSubmit: () => void
  onToggleHistory: () => void
  onNewConversation: () => void
  onComposerFocusChange: (focused: boolean) => void
  onWhyOpenChange: (open: boolean) => void
  /** WORLD-UI-003: replay a turn's execution path under Sai Core. */
  onTraceReplay: (runId: string) => void
}) {
  const reduced = useReducedMotion()
  return (
    <motion.section
      className={`sai-surface sai-surface--${mode}`}
      // The panel arrives from where it lives rather than fading in from
      // nowhere; mode changes after that are CSS transitions on the same
      // element, so nothing unmounts between modes.
      initial={{ opacity: 0, transform: reduced ? 'none' : 'translateY(10px)' }}
      animate={{ opacity: 1, transform: 'none' }}
      transition={{ duration: reduced ? 0 : 0.22, ease: [0.22, 1, 0.36, 1] }}
      aria-label={title}
    >
      <ConversationHeader
        title={title}
        mode={mode}
        onMode={onMode}
        onToggleHistory={onToggleHistory}
        onNewConversation={onNewConversation}
      />

      <ConversationStream
        messages={messages}
        reasoning={reasoning}
        phase={phase}
        error={error}
        mode={mode}
        scrollRef={scrollRef}
        onWhyOpenChange={onWhyOpenChange}
        onTraceReplay={onTraceReplay}
      />

      <ConversationComposer
        value={input}
        onChange={onInput}
        onSubmit={onSubmit}
        disabled={reasoning}
        onFocusChange={onComposerFocusChange}
        variant="panel"
      />
    </motion.section>
  )
}
