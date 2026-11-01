import { lazy, Suspense, useCallback, useEffect, useRef, useState, type MouseEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { HOME_NEXT_PATH } from './paths'
import { isReadOnlyDocsEntry } from '../dev-docs/devDocsEntry'
import { AttachmentsProvider } from '../home/attachments/useAttachments'
import type { SaiCoreState } from '../home/coreStateParams'
import { ResearchProvider } from '../home/ResearchPanel'
import { useConversation } from '../home/useConversation'
import { runtimeProviders, runtimeReadSource } from '../../lib/runtimeApi'
import { openGlobalSearch } from '../search/openGlobalSearch'
import { ChatView } from './chat/ChatView'
import { CollectionCard } from './collection/CollectionCard'
import { busyPhase } from './collection/model'
import { useCollectionImport } from './collection/useCollectionImport'
import { DailyIsland } from './daily/DailyIsland'
import { DailyProvider, useDaily } from './daily/DailyStore'
import { ReviewJournal } from './daily/ReviewJournal'
import { HighlightProvider, useHighlights } from './highlight/HighlightStore'
import { HighlightInspector } from './highlight/Inspector'
import { KnowledgeView, type Crumb } from './knowledge/KnowledgeView'
import { GrowthView } from './growth/GrowthView'
import { FirstRun, markFirstRunDone, needsFirstRun } from './onboarding/FirstRun'
import { StartupGate } from './onboarding/StartupGate'
import { ProfileView } from './profile/ProfileView'
import { SandboxBanner } from './sandbox/Sandbox'
import { inSandbox } from './sandbox/mode'
import { SettingsView } from './settings/SettingsView'
import type { SelfTarget } from './self/model'
import { ReviewView } from './self/ReviewView'
import { SelfDocumentView } from './self/SelfDocumentView'
import { SkillsView } from './skills/SkillsView'
import { Dock, type NextMode } from './shell/Dock'
import { HomeAnswer } from './shell/HomeAnswer'
import { answerShown } from './shell/answerTurn'
import { HomeComposer } from './shell/HomeComposer'
import { HomeOrbit } from './shell/HomeOrbit'
import { GuidedTour } from './tour/GuidedTour'
import { loadTour, saveTour } from './tour/machine'
import { ToastProvider, useToast } from './shell/Toast'
import { isVideoId, parseT } from './video/model'
import { VideoView } from './video/VideoView'
import './shell/sai-home-next.css'

// DEV-DOCS-PORTAL-001: a static condition, so a production build drops the portal and its chunk.
const DevDocsView = import.meta.env.DEV
  ? lazy(() => import('../dev-docs/DevDocsView').then((m) => ({ default: m.DevDocsView })))
  : null
const StandaloneDevDocs = import.meta.env.DEV
  ? lazy(() => import('../dev-docs/StandaloneDevDocs').then((m) => ({ default: m.StandaloneDevDocs })))
  : null

/**
 * The V4 home in production form (V4 production plan, M1).
 *
 * One page, four modes: the orbit, Knowledge (a zoom level of the orbit, M3),
 * the conversation and settings. The conversation is the same useConversation
 * the old home uses, so durability and ownership rules are not re-implemented
 * here. `/?view=knowledge` opens Knowledge directly; `/?video=<id>&t=<s>`
 * opens the in-Sai video page (M5, decision G2). `/next` redirects here and keeps the query.
 */
export function SaiHomeNext() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const [docsReturnMode, setDocsReturnMode] = useState<NextMode>('home')
  const runtimeFrameActive = useRef(false)
  const noteRuntimeFrame = useCallback(() => { runtimeFrameActive.current = true }, [])
  if (StandaloneDevDocs && isReadOnlyDocsEntry(import.meta.env.DEV, inSandbox(), params.get('view'), isVideoId(params.get('video')), runtimeFrameActive.current)) {
    return <Suspense fallback={<div role="status">Docs…</div>}><StandaloneDevDocs onMode={(next) => {
      if (next === 'docs') return
      setDocsReturnMode(next)
      navigate(HOME_NEXT_PATH)
    }} /></Suspense>
  }
  return (
    <ToastProvider>
      <StartupGate>
        <HomeNextPage initialMode={docsReturnMode} onRuntimeMounted={noteRuntimeFrame} />
      </StartupGate>
    </ToastProvider>
  )
}

function HomeNextPage({ initialMode = 'home', onRuntimeMounted }: { initialMode?: NextMode; onRuntimeMounted?: () => void }) {
  useEffect(() => { onRuntimeMounted?.() }, [onRuntimeMounted])
  const { t } = useTranslation('saiShell')
  const { t: tSelf } = useTranslation('saiSelf')
  const toast = useToast()
  const conv = useConversation()
  const [params, setParams] = useSearchParams()
  const videoId = params.get('video')
  const videoOk = isVideoId(videoId)
  const sandbox = inSandbox()
  // The docs portal is never mounted in the sandbox.
  const docsOn = DevDocsView !== null && !sandbox
  const view = params.get('view')
  const [mode, setMode] = useState<NextMode>(() => (videoOk ? 'video' : view === 'knowledge' ? 'knowledge' : view === 'settings' ? 'settings' : view === 'docs' && docsOn ? 'docs' : initialMode))
  // A new ?video= link (open-at-source, Ctrl+K) opens the video page from any mode.
  const [seenVideo, setSeenVideo] = useState(videoId)
  if (seenVideo !== videoId) {
    setSeenVideo(videoId)
    if (videoOk) setMode('video')
    else if (mode === 'video') setMode('home')
  }
  // A new ?view=docs link (a docs link, Ctrl+K) opens the docs portal from any mode.
  const [seenView, setSeenView] = useState(view)
  if (seenView !== view) {
    setSeenView(view)
    if (view === 'docs' && docsOn) setMode('docs')
    else if (view === 'settings') setMode('settings')
  }
  const [focused, setFocused] = useState(false)
  // The sandbox has no first run: it is the try-first path, and the person's own setup waits for their return.
  const [firstRun, setFirstRun] = useState(() => !sandbox && needsFirstRun())
  // S-7: a new browser still has the runtime's keys. Skip the key step when one is set; Settings can replay it.
  // The dialog waits for this check, so it does not flash open and shut.
  const [firstRunChecked, setFirstRunChecked] = useState(!firstRun)
  useEffect(() => {
    if (!firstRun) return
    let alive = true
    runtimeProviders().then((view) => {
      if (alive && view.providers.some((p) => p.credential && p.configured)) {
        markFirstRunDone()
        setFirstRun(false)
      }
    }).catch(() => { /* no runtime yet: first run stays */ }).finally(() => { if (alive) setFirstRunChecked(true) })
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on load; a replay later is the person's choice
  }, [])
  // The guided tour is offered only in the sandbox, until it is finished or skipped; the banner restarts it.
  const [tour, setTour] = useState(() => (sandbox && !loadTour().done ? 1 : 0))
  const restartTour = useCallback(() => { saveTour({ step: 0, done: false }); setTour((n) => n + 1) }, [])
  // A question typed on the orbit starts a new conversation. It is sent after
  // the blank thread has rendered, so submit() sees threadId === null.
  const [homeQuestion, setHomeQuestion] = useState<string | null>(null)
  // Continuous zoom: the orbit flies toward its Knowledge part, then Knowledge starts from that point.
  const [leaving, setLeaving] = useState<{ x: number; y: number } | null>(null)
  const [morphFrom, setMorphFrom] = useState<{ x: number; y: number } | null>(null)
  const [knowledgeCrumbs, setKnowledgeCrumbs] = useState<Crumb[]>([])
  // What the Skills page opens on: one skill (a "Used skill" link), or a draft grown from a Pattern.
  // HOME-PROPOSALS-BADGE: the Growth page opens on its Adjustment Proposals.
  const [growthSection, setGrowthSection] = useState<'proposals' | undefined>()
  // SELF-DOCUMENT-001: the Self document, opened from a memory group on the orbit (Home only).
  const [selfDoc, setSelfDoc] = useState<SelfTarget | null>(null)
  const [skillsTarget, setSkillsTarget] = useState<{ skill?: string; grow?: string; n: number }>({ n: 0 })
  const openSkills = useCallback((target: { skill?: string; grow?: string } = {}) => {
    setSkillsTarget((p) => ({ ...target, n: p.n + 1 }))
    setMode('skills')
  }, [])

  // HOME-CHAT-STAY: a question asked on Home is answered on Home. The card
  // shows the thread it started; a next question while it is open continues
  // that thread, and the dock's Chat opens the same thread in full.
  const [homeCard, setHomeCard] = useState(false)
  // The View strip under the composer: Sai Core opens it, Sai Core again or Esc closes it.
  const [strip, setStrip] = useState(false)
  const toggleStrip = useCallback(() => setStrip((s) => !s), [])
  // The orb settles on `outcome` for a moment after each reply, then idles.
  const [outcome, setOutcome] = useState(false)
  const wasReasoning = useRef(false)
  useEffect(() => {
    if (wasReasoning.current && !conv.reasoning && conv.phase !== -2) {
      setOutcome(true)
      const id = window.setTimeout(() => setOutcome(false), 4000)
      wasReasoning.current = false
      return () => window.clearTimeout(id)
    }
    wasReasoning.current = conv.reasoning
  }, [conv.reasoning, conv.phase])
  // INTAKE-COLLECTION-001: a drop being uploaded, counted or activated shows on the orb as work.
  const collection = useCollectionImport()
  const coreState: SaiCoreState = (conv.reasoning && conv.phase !== -2) || busyPhase(collection.phase) ? 'reasoning' : outcome ? 'outcome' : 'idle'

  const askFromHome = useCallback((text: string) => {
    setHomeCard(true)
    if (homeCard && conv.threadId !== null) {
      void conv.submit(text).then((sent) => { if (!sent) conv.setInput(text) })
      return
    }
    conv.startNewThread()
    setHomeQuestion(text)
  }, [conv, homeCard])

  // VIDEO-URL-ENTRY: a link on its own is read into Sources here, with no conversation; Recent activity shows the read.
  const readFromHome = useCallback((url: string) => {
    toast(t('composer.reading'))
    runtimeReadSource(url)
      .then((s) => toast(s.status === 'FAILED' ? t('composer.readFailed', { host: s.host }) : t('composer.readDone', { title: s.title || s.host })))
      .catch(() => toast(t('composer.readFailed', { host: url })))
  }, [toast, t])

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

  // The "Used skill" line opens a skill through ?skill=<id>, in any mode.
  // Opened during render (as ?video=); the effect only drops the parameter so a reload does not reopen it.
  const linkedSkill = params.get('skill')
  const [seenSkill, setSeenSkill] = useState<string | null>(null)
  if (linkedSkill !== seenSkill) {
    setSeenSkill(linkedSkill)
    if (linkedSkill) openSkills({ skill: linkedSkill })
  }
  useEffect(() => {
    if (linkedSkill) setParams((p) => { p.delete('skill'); return p }, { replace: true })
  }, [linkedSkill, setParams])

  // "Open at source" and the recall line: the thread first (unless it is already open), then the chat view.
  const openThreadForHighlight = useCallback(async (id: string) => {
    if (conv.threadId !== id && !(await conv.openThread(id))) return false
    setMode('chat')
    return true
  }, [conv])

  // The zoom-out timer: one at a time, cleared by any other mode change and on unmount.
  const leaveTimer = useRef<number | null>(null)
  const cancelLeave = useCallback(() => {
    if (leaveTimer.current !== null) window.clearTimeout(leaveTimer.current)
    leaveTimer.current = null
    setLeaving(null)
  }, [])
  useEffect(() => cancelLeave, [cancelLeave])
  // Any other way out of Home (a question, Ctrl+K, a highlight link) also wins over a pending zoom.
  const modeRef = useRef(mode)
  useEffect(() => { modeRef.current = mode })
  const openKnowledge = useCallback(() => {
    if (leaveTimer.current !== null) return // a double click: the zoom is already running
    const r = mode === 'home' ? document.querySelector('.sn-orbit [data-id="knowledge"]')?.getBoundingClientRect() : undefined
    const at = r ? { x: r.left + r.width / 2, y: r.top + r.height / 2 } : null
    if (!at || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      setMorphFrom(null)
      setMode('knowledge')
      return
    }
    setLeaving(at)
    leaveTimer.current = window.setTimeout(() => {
      leaveTimer.current = null
      setLeaving(null)
      if (modeRef.current !== 'home') return
      setMorphFrom(at)
      setMode('knowledge')
    }, 420)
  }, [mode])
  const onMode = useCallback((next: NextMode) => {
    if (next === 'knowledge') { openKnowledge(); return }
    cancelLeave()
    setSelfDoc(null)
    // Every way in opens Growth at the top; only the proposals badge sets its section after this.
    setGrowthSection(undefined)
    setMode(next)
    // The dock's docs cell opens the portal home; the link keeps it open on reload.
    if (next === 'docs') setParams({ view: 'docs' })
  }, [openKnowledge, cancelLeave, setParams])
  const goHome = useCallback(() => { cancelLeave(); setSelfDoc(null); setMode('home') }, [cancelLeave])

  // The deep link only opens Knowledge or the docs portal; leaving it drops the parameters, so a reload goes Home.
  useEffect(() => {
    const dropView = mode !== 'knowledge' && mode !== 'docs' && params.has('view')
    const dropDoc = mode !== 'docs' && params.has('doc')
    if (dropView || dropDoc) setParams((p) => { if (dropView) p.delete('view'); if (dropDoc) p.delete('doc'); return p }, { replace: true })
  }, [mode, params, setParams])

  // Leaving the video page drops its link, so a reload does not reopen it.
  useEffect(() => {
    if (mode !== 'video' && params.has('video')) setParams((p) => { p.delete('video'); p.delete('t'); return p }, { replace: true })
  }, [mode, params, setParams])

  // A crumb without its own action goes Home.
  const home = { label: t('nav.home') }
  const crumbs: (Omit<Crumb, 'act'> & { act?: Crumb['act'] })[] = mode === 'knowledge' ? [home, ...knowledgeCrumbs]
    : [home, ...(mode === 'chat' ? [{ label: t('nav.chat') }] : mode === 'settings' ? [{ label: t('nav.settings') }] : mode === 'profile' ? [{ label: t('nav.profile') }] : mode === 'growth' ? [{ label: t('nav.growth') }] : mode === 'skills' ? [{ label: t('nav.skills') }] : mode === 'video' ? [{ label: t('nav.video') }] : mode === 'docs' ? [{ label: t('nav.docs') }] : selfDoc ? [{ label: tSelf(selfDoc.review ? 'review.crumb' : 'crumb') }] : [])]

  return (
    <HighlightProvider openThread={openThreadForHighlight}>
      <DailyProvider offerEvening={mode === 'home' && !firstRun}>
      <AttachmentsProvider value={conv.attachments}>
      <ResearchProvider value={conv.research}>
        <div className={`sn-root mode-${mode} ${leaving ? 'leaving' : ''}${sandbox ? ' is-sandbox' : ''}${strip && mode === 'home' ? ' strip-open' : ''}`} style={leaving ? { ['--lx' as string]: `${leaving.x}px`, ['--ly' as string]: `${leaving.y}px` } : undefined}>
          {/* T-9: skip link, then the top bar and dock, then the page. Positions are absolute, so DOM order sets only the Tab order. */}
          <a className="sn-skip" href="#sn-main" onClick={skipToMain}>{t('common:app.skipMain')}</a>
          <header className="sn-top">
            <b className="sn-brand">Sai</b>
            <nav className="sn-crumbs" aria-label={t('nav.label')}>
              {crumbs.map((c, i) => (
                <span key={`${i}:${c.label}`}>
                  {i > 0 && <i aria-hidden>›</i>}
                  {i < crumbs.length - 1 ? <button type="button" onClick={c.act ?? goHome}>{c.label}</button> : <b>{c.label}</b>}
                </span>
              ))}
            </nav>
          </header>
          <Dock mode={mode} onMode={onMode} onSearch={openGlobalSearch} docs={docsOn} />
          <main id="sn-main" className="sn-main">
          <LinkedHighlight mode={mode} />
          {mode === 'home' && selfDoc && (selfDoc.review
            ? <ReviewView onClose={() => setSelfDoc(null)} onDocument={() => setSelfDoc({})} />
            : <SelfDocumentView target={selfDoc} onClose={() => setSelfDoc(null)} onReview={() => setSelfDoc({ review: true })} />)}
          {mode === 'home' && !selfDoc && (
            <>
              <HomeOrbit coreState={coreState} attentive={focused} panelOpen={strip} onTogglePanel={toggleStrip} sideCard={homeCard || collection.phase !== 'idle'}onOpenChat={() => setMode('chat')} onOpenKnowledge={openKnowledge} onOpenGrowth={() => onMode('growth')} onOpenProposals={() => { onMode('growth'); setGrowthSection('proposals') }} onOpenSkills={() => openSkills()} onOpenSelf={setSelfDoc} />
              {/* While the answer card shows, its own input continues that thread; the center composer would start a new one. */}
              {!answerShown(homeCard, conv.messages, conv.reasoning) && <HomeComposer onSend={askFromHome} onVideo={(id) => setParams({ video: id })} onRead={readFromHome} onFiles={collection.start} onFocusChange={setFocused} disabled={conv.reasoning || busyPhase(collection.phase)} />}
              {/* A drop's inventory takes the answer card's place until it is closed. */}
              {collection.phase !== 'idle' ? <CollectionCard imp={collection} />
                : homeCard && <HomeAnswer conv={conv} onOpenChat={() => onMode('chat')} onClose={() => setHomeCard(false)} onFocusChange={setFocused} />}
              <DailyIsland onProfile={() => onMode('profile')} />
            </>
          )}
          {mode === 'knowledge' && (
            <KnowledgeView
              coreState={coreState}
              morphFrom={morphFrom}
              onHome={goHome}
              onCrumbs={setKnowledgeCrumbs}
              onAskSource={(source) => {
                conv.askAbout(
                  { type: 'source', id: source.id, label: source.title, summary: source.summary },
                  t('library.askDraft', { title: source.title }),
                )
                setMode('chat')
              }}
            />
          )}
          {mode === 'chat' && <ChatView conv={conv} onComposerFocusChange={setFocused} />}
          {mode === 'profile' && <ProfileView onGrowth={() => onMode('growth')} />}
          {mode === 'growth' && <GrowthView section={growthSection} onOpenSkills={() => openSkills()} onGrowSkill={(pattern) => openSkills({ grow: pattern })} />}
          {mode === 'skills' && <SkillsView key={skillsTarget.n} initialSkill={skillsTarget.skill} growFrom={skillsTarget.grow} />}
          {mode === 'video' && videoOk && <VideoView key={videoId} videoId={videoId} t={parseT(params.get('t'))} />}
          {mode === 'settings' && <SettingsView onReplayFirstRun={() => setFirstRun(true)} />}
          {mode === 'docs' && docsOn && DevDocsView && <Suspense fallback={null}><DevDocsView /></Suspense>}
          </main>
          <HighlightInspector />
          <EveningJournal />
          {firstRun && firstRunChecked && <FirstRun onDone={() => setFirstRun(false)} />}
          {sandbox && <SandboxBanner onRestartTour={restartTour} />}
          {tour > 0 && (
            <GuidedTour key={tour} onMode={onMode} onAsk={askFromHome} onVideo={(id) => setParams({ video: id })} onClose={() => setTour(0)} />
          )}
        </div>
      </ResearchProvider>
      </AttachmentsProvider>
      </DailyProvider>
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

/** The evening review, opened from the island or offered once after 22:30. */
function EveningJournal() {
  const { journal } = useDaily()
  return journal ? <ReviewJournal /> : null
}

/**
 * T-9: the skip link moves focus to the first control of the page. <main> uses display: contents
 * (its children are positioned against .sn-root), so it cannot take focus itself.
 */
function skipToMain(e: MouseEvent<HTMLAnchorElement>) {
  e.preventDefault()
  const first = document.getElementById('sn-main')?.querySelector<HTMLElement>(
    'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
  )
  first?.focus()
}
