import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { AnswerFocusCtx, OpenAnswerCtx, type AnswerFocus, type OpenAnswer } from './openAnswer'

export function OpenAnswerProvider({ children, openThread }: { children: ReactNode; openThread: (threadId: string) => Promise<boolean> }) {
  const [focus, setFocus] = useState<AnswerFocus['focus']>(null)
  const openThreadRef = useRef(openThread)
  useEffect(() => { openThreadRef.current = openThread })
  const open = useCallback<OpenAnswer>((threadId, messageId) => {
    void openThreadRef.current(threadId).then((ok) => { if (ok) setFocus({ messageId }) })
  }, [])
  const clear = useCallback(() => setFocus(null), [])
  const state = useMemo(() => ({ focus, clear }), [focus, clear])
  return <OpenAnswerCtx value={open}><AnswerFocusCtx value={state}>{children}</AnswerFocusCtx></OpenAnswerCtx>
}
