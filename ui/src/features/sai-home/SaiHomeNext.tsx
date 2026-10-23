import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { AttachmentsProvider } from '../home/attachments/useAttachments'
import type { SaiCoreState } from '../home/coreStateParams'
import { useConversation } from '../home/useConversation'
import { openGlobalSearch } from '../search/openGlobalSearch'
import { ChatView } from './chat/ChatView'
import { HighlightProvider, useHighlights } from './highlight/HighlightStore'
import { HighlightInspector } from './highlight/Inspector'
import { FirstRun, needsFirstRun } from './onboarding/FirstRun'
import { StartupGate } from './onboarding/StartupGate'
import { SettingsView } from './settings/SettingsView'
import { Dock, type NextMode } from './shell/Dock'
import { HomeComposer } from './shell/HomeComposer'
import { HomeOrbit } from './shell/HomeOrbit'
import { ToastProvider } from './shell/Toast'
import './shell/sai-home-next.css'

/**
 * The V4 home in production form (V4 production plan, M1).
 *
 * One page, three modes: the orbit, the conversation and settings. The
 * conversation is the same useConversation the old home uses, so durability
 * and ownership rules are not re-implemented here. Knowledge stays at
 * /knowledge until M3 makes it a zoom level of this page.
 */
export function SaiHomeNext() {
  return (
    <ToastProvider>
      <StartupGate>
        <HomeNextPage />
      </StartupGate>
    </ToastProvider>
  )
}

function HomeNextPage() {
  const { t } = useTranslation('saiShell')
  const conv = useConversation()
  const [mode, setMode] = useState<NextMode>('home')
  const [focused, setFocused] = useState(false)
  const [firstRun, setFirstRun] = useState(needsFirstRun)
  // A question typed on the orbit starts a new conversation. It is sent after
  // the blank thread has rendered, so submit() sees threadId === null.
  const [homeQuestion, setHomeQuestion] = useState<string | null>(null)
  const [params, setParams] = useSearchParams()

  const coreState: SaiCoreState = conv.reasoning && conv.phase !== -2 ? 'reasoning' : 'idle'

  const askFromHome = useCallback((text: string) => {
    conv.startNewThread()
    setHomeQuestion(text)
    setMode('chat')
  }, [conv])

  useEffect(() => {
    if (homeQuestion === null || conv.threadId !== null || conv.reasoning) return
    setHomeQuestion(null)
    // Not sent (an earlier request is still settling): keep the words in the composer.
    void conv.submit(homeQuestion).then((sent) => { if (!sent) conv.setInput(homeQuestion) })
  }, [homeQuestion, conv])

  // Ctrl+K opens a conversation through ?thread=<id> (see paths.threadHref).
  const linkedThread = params.get('thread')
  useEffect(() => {
    if (!linkedThread) return
    setParams({}, { replace: true })
    void conv.openThread(linkedThread).then((ok) => ok && setMode('chat'))
  }, [linkedThread, conv, setParams])

  // "Open at source" and the recall line: the thread first (unless it is already open), then the chat view.
  const openThreadForHighlight = useCallback(async (id: string) => {
    if (conv.threadId !== id && !(await conv.openThread(id))) return false
    setMode('chat')
    return true
  }, [conv])

  const crumbs = [t('nav.home'), ...(mode === 'chat' ? [t('nav.chat')] : mode === 'settings' ? [t('nav.settings')] : [])]

  return (
    <HighlightProvider openThread={openThreadForHighlight}>
      <AttachmentsProvider value={conv.attachments}>
        <div className={`sn-root mode-${mode}`}>
          <LinkedHighlight mode={mode} />
          {mode === 'home' && (
            <>
              <HomeOrbit coreState={coreState} attentive={focused} onOpenChat={() => setMode('chat')} onOpenKnowledge={() => { window.location.href = '/knowledge' }} />
              <HomeComposer onSend={askFromHome} onFocusChange={setFocused} disabled={conv.reasoning} />
            </>
          )}
          {mode === 'chat' && <ChatView conv={conv} onComposerFocusChange={setFocused} />}
          {mode === 'settings' && <SettingsView onReplayFirstRun={() => setFirstRun(true)} />}

          <header className="sn-top">
            <b className="sn-brand">Sai</b>
            <nav className="sn-crumbs" aria-label={t('nav.label')}>
              {crumbs.map((label, i) => (
                <span key={label}>
                  {i > 0 && <i aria-hidden>›</i>}
                  {i < crumbs.length - 1 ? <button type="button" onClick={() => setMode('home')}>{label}</button> : <b>{label}</b>}
                </span>
              ))}
            </nav>
          </header>
          <Dock mode={mode} onMode={setMode} onSearch={openGlobalSearch} />
          <HighlightInspector />
          {firstRun && <FirstRun onDone={() => setFirstRun(false)} />}
        </div>
      </AttachmentsProvider>
    </HighlightProvider>
  )
}

/**
 * Ctrl+K opens a highlight through ?highlight=<id> (paths.highlightHref), in the current mode.
 * Switching mode closes the inspector. Inside the provider, so it can reach the inspector.
 */
function LinkedHighlight({ mode }: { mode: NextMode }) {
  const { inspect } = useHighlights()
  const [params, setParams] = useSearchParams()
  const id = params.get('highlight')
  // Only a real switch closes it: the first render must not undo the deep link.
  const shownMode = useRef(mode)
  useEffect(() => {
    if (shownMode.current === mode) return
    shownMode.current = mode
    inspect(null)
  }, [mode, inspect])
  useEffect(() => {
    if (!id) return
    setParams((p) => { p.delete('highlight'); return p }, { replace: true })
    inspect(id)
  }, [id, inspect, setParams])
  return null
}
