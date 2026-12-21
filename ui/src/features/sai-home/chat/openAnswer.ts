import { createContext, use, useEffect, useRef, type RefObject } from 'react'
import type { StreamMessage } from '../../home/types'

export type OpenAnswer = (threadId: string, messageId: string) => void
export interface AnswerFocus { focus: { messageId: string } | null; clear: () => void }

// Two contexts: a link that only opens an answer does not re-render when the focus changes.
export const OpenAnswerCtx = createContext<OpenAnswer | null>(null)
export const AnswerFocusCtx = createContext<AnswerFocus | null>(null)

export function useOpenAnswer(): OpenAnswer {
  const open = use(OpenAnswerCtx)
  if (!open) throw new Error('useOpenAnswer needs OpenAnswerProvider')
  return open
}

/** Brings the asked-for message into view and outlines it for a moment. */
export function useAnswerFocus(rootRef: RefObject<HTMLElement | null>, messages: StreamMessage[]) {
  const ctx = use(AnswerFocusCtx)
  if (!ctx) throw new Error('useAnswerFocus needs OpenAnswerProvider')
  const { focus, clear } = ctx
  const outlineTimer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(outlineTimer.current), [])

  useEffect(() => {
    if (!focus) return
    const find = () => rootRef.current?.querySelector(`[data-message-id="${CSS.escape(focus.messageId)}"]`)
    if (!find()) return
    const id = window.setTimeout(() => {
      const wrap = find()
      if (wrap) {
        const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
        wrap.scrollIntoView({ block: 'center', behavior: still ? 'auto' : 'smooth' })
        window.clearTimeout(outlineTimer.current)
        rootRef.current?.querySelectorAll('.is-focus').forEach((el) => el.classList.remove('is-focus'))
        wrap.classList.add('is-focus')
        outlineTimer.current = window.setTimeout(() => wrap.classList.remove('is-focus'), 2400)
      }
      clear()
    }, 120)
    return () => window.clearTimeout(id)
  }, [focus, messages, clear, rootRef])
}
