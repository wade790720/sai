import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight, CircleHelp, MessageSquare, Moon, Search, Settings, Sparkles, Sun } from 'lucide-react'
import { runtimeActivityYear, runtimeDaily, runtimeUniverse, runtimeProviders, runtimeProviderCheckAll, RuntimeHttpError } from '../../lib/runtimeApi'
import { useConversation } from '../home/useConversation'
import { AttachmentsProvider } from '../home/attachments/useAttachments'
import { ResearchProvider } from '../home/ResearchPanel'
import { ChatView } from '../sai-home/chat/ChatView'
import { HighlightProvider } from '../sai-home/highlight/HighlightStore'
import { HighlightInspector } from '../sai-home/highlight/Inspector'
import { KnowledgeView, type Crumb } from '../sai-home/knowledge/KnowledgeView'
import { SettingsView } from '../sai-home/settings/SettingsView'
import { FirstRun, markFirstRunDone, needsFirstRun } from '../sai-home/onboarding/FirstRun'
import { ToastProvider } from '../sai-home/shell/Toast'
import { localDate } from '../sai-home/daily/model'
import { isKnowledge } from '../sai-home/shell/useHomeLive'
import { openGlobalSearch } from '../search/openGlobalSearch'
import '../sai-home/shell/sai-home-next.css'
import './workspace.css'

type Read<T> = { kind: 'loading' } | { kind: 'ready'; value: T } | { kind: 'failed'; error: unknown }

const copy = {
  'zh-TW': {
    skip: '跳到主要內容',
    today: '今天', chats: '對話', map: '地圖', search: '搜尋', settings: '設定', help: '使用說明',
    back: '上一頁', forward: '下一頁', theme: '切換深淺色', legacy: '舊版介面', close: '關閉',
    loading: '正在讀取⋯', offline: '無法連上 runtime。請確認 Sai 已啟動，再重試。', failed: '讀取失敗，請重試。', retry: '重試',
    greeting: '回到自己的思考裡。', lead: '從今天開始，接著聊，或看看累積的知識。',
    week: '本週動態', emptyWeek: '這一週還沒有紀錄。有新的收錄、計畫或回顧時，會出現在這裡。',
    captures: '收錄', plan: '計畫已確認', reviewed: '已回顧', rest: '休息日',
    daily: '今天的計畫', emptyPlan: '今天還沒有計畫。你可以從舊版介面建立與專案或重點相連的計畫。',
    pending: '待確認的知識', emptyPending: '目前沒有待確認的知識。', pendingNote: '這些內容還是候選，不代表已確認的事實。到地圖查看來源與內容。',
    newChat: '開始新對話', helpText: '今天整理真實紀錄；對話保留歷史與回答的來源；地圖讓你走進自己的知識領域。搜尋可用 Ctrl＋K。設定中可調整模型供應商。沒有資料時會顯示空狀態，不會填入原型資料。',
  },
  en: {
    skip: 'Skip to main content',
    today: 'Today', chats: 'Chats', map: 'Map', search: 'Search', settings: 'Settings', help: 'Help',
    back: 'Back', forward: 'Forward', theme: 'Switch appearance', legacy: 'Previous interface', close: 'Close',
    loading: 'Loading…', offline: 'Cannot reach the runtime. Check that Sai is running, then retry.', failed: 'Could not load this section. Please retry.', retry: 'Retry',
    greeting: 'A little room to think.', lead: 'Start with today, continue a conversation, or explore your knowledge.',
    week: 'This week', emptyWeek: 'No activity this week. New captures, plans and reviews will appear here.',
    captures: 'Captures', plan: 'Plan confirmed', reviewed: 'Reviewed', rest: 'Rest day',
    daily: "Today's plan", emptyPlan: 'No plan today. The previous interface can create a plan linked to your projects or highlights.',
    pending: 'Knowledge awaiting confirmation', emptyPending: 'No knowledge awaiting confirmation.', pendingNote: 'These are candidates, not confirmed facts. Open the map to inspect their content and sources.',
    newChat: 'New conversation', helpText: 'Today shows recorded activity. Chats preserve history and answer sources. Map lets you enter your knowledge domains. Use Ctrl+K to search, and Settings to configure providers. Empty states never contain prototype data.',
  },
}
const PAGES = ['today', 'chats', 'map'] as const

function useCopy() {
  const { i18n } = useTranslation()
  return copy[i18n.resolvedLanguage?.startsWith('zh') ? 'zh-TW' : 'en']
}

function useRead<T>(load: () => Promise<T>, attempt: number): Read<T> {
  const [state, setState] = useState<Read<T>>({ kind: 'loading' })
  useEffect(() => {
    let active = true
    setState({ kind: 'loading' })
    void load().then(
      (value) => { if (active) setState({ kind: 'ready', value }) },
      (error: unknown) => { if (active) setState({ kind: 'failed', error }) },
    )
    return () => { active = false }
  }, [load, attempt])
  return state
}

function ReadPanel<T>({ state, retry, children }: { state: Read<T>; retry: () => void; children: (value: T) => ReactNode }) {
  const c = useCopy()
  if (state.kind === 'loading') return <p role="status">{c.loading}</p>
  if (state.kind === 'failed') return <div role="alert"><p>{state.error instanceof RuntimeHttpError ? c.failed : c.offline}</p><button onClick={retry}>{c.retry}</button></div>
  return children(state.value)
}

const readWeek = () => runtimeActivityYear(7)

function Today({ onNewChat }: { onNewChat: () => void }) {
  const c = useCopy()
  const { i18n } = useTranslation()
  const [attempt, setAttempt] = useState(0)
  const retry = () => setAttempt((n) => n + 1)
  const date = localDate(new Date())
  const readDaily = useCallback(() => runtimeDaily(date), [date])
  const week = useRead(readWeek, attempt)
  const daily = useRead(readDaily, attempt)
  const universe = useRead(runtimeUniverse, attempt)
  return <article className="v84-document">
    <p className="v84-date">{new Date().toLocaleDateString(i18n.resolvedLanguage, { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' })}</p>
    <h1>{c.greeting}</h1><p className="v84-lead">{c.lead}</p>
    <section><h2>{c.week}</h2><ReadPanel state={week} retry={retry}>{(days) => {
      const active = days.filter((d) => d.captures || d.plan_confirmed || d.reviewed || d.rest)
      return active.length ? <ul className="v84-rows">{active.map((d) => <li key={d.date}><time>{d.date}</time><span>{[d.captures ? `${c.captures} ${d.captures}` : '', d.plan_confirmed ? c.plan : '', d.reviewed ? c.reviewed : '', d.rest ? c.rest : ''].filter(Boolean).join(' · ')}</span></li>)}</ul> : <p>{c.emptyWeek}</p>
    }}</ReadPanel></section>
    <section><h2>{c.daily}</h2><ReadPanel state={daily} retry={retry}>{({ plan }) => plan?.items.length ? <ul className="v84-rows">{plan.items.map((item) => <li key={item.id}><span aria-hidden>{item.done ? '✓' : '○'}</span><span>{item.text}<small>{item.why}</small></span></li>)}</ul> : <p>{plan?.status === 'REST' ? c.rest : c.emptyPlan}</p>}</ReadPanel></section>
    <section><h2>{c.pending}</h2><ReadPanel state={universe} retry={retry}>{(u) => {
      const pending = u.candidates.filter((item) => isKnowledge(item) && item.status === 'PROPOSED')
      return pending.length ? <><p>{c.pendingNote}</p><ul className="v84-rows">{pending.map((item) => <li key={item.id}><Link to="/map">{item.display_title || item.title}</Link><small>{item.status}</small></li>)}</ul></> : <p>{c.emptyPending}</p>
    }}</ReadPanel></section>
    <button className="v84-start" onClick={onNewChat}>{c.newChat}<ArrowRight size={16} /></button>
  </article>
}

function Frame() {
  const c = useCopy()
  const conv = useConversation()
  const openConversation = conv.openThread
  useEffect(() => { void runtimeProviderCheckAll().catch(() => undefined) }, [])
  const location = useLocation()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [help, setHelp] = useState(false)
  const helpDialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    if (!help) return
    const dialog = helpDialog.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [help])
  const [firstRun, setFirstRun] = useState(false)
  useEffect(() => {
    if (!needsFirstRun()) return
    let active = true
    void runtimeProviders().then((view) => {
      if (!active) return
      if (view.providers.some((provider) => provider.credential && provider.configured)) markFirstRunDone()
      else setFirstRun(true)
    }).catch(() => undefined)
    return () => { active = false }
  }, [location.pathname])
  const [crumbs, setCrumbs] = useState<Crumb[]>([])
  const [theme, setTheme] = useState(() => {
    try { return localStorage.getItem('sai.v84.theme') ?? (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark') } catch { return 'dark' }
  })
  useEffect(() => { try { localStorage.setItem('sai.v84.theme', theme) } catch {} }, [theme])
  const page = location.pathname === '/chats' ? 'chats' : location.pathname === '/map' ? 'map' : 'today'
  const openThread = useCallback(async (id: string) => {
    navigate('/chats')
    return openConversation(id)
  }, [navigate, openConversation])
  const settings = params.get('view') === 'settings'
  return <HighlightProvider openThread={openThread}><AttachmentsProvider value={conv.attachments}><ResearchProvider value={conv.research}>
    <div className="v84-workspace sn-root" data-theme={theme}>
      <a href="#v84-main" className="sn-skip">{c.skip}</a>
      <aside className="v84-sidebar"><Link className="v84-brand" to="/today"><Sparkles size={21} />Sai<span>個人認知空間</span></Link>
        <nav aria-label="Sai">{PAGES.map((key) => <NavLink key={key} to={`/${key}`} className={({ isActive }) => isActive || (key === 'today' && location.pathname === '/') ? 'active' : ''}>{key === 'chats' ? <MessageSquare size={16} /> : <Sparkles size={16} />}{c[key]}</NavLink>)}</nav>
        <div className="v84-sidebar-foot"><button onClick={() => setParams({ view: 'settings' })}><Settings size={16} />{c.settings}</button><a href="/?legacy=1">{c.legacy}</a></div>
      </aside>
      <header className="v84-top"><button aria-label={c.back} onClick={() => navigate(-1)}><ArrowLeft size={17} /></button><button aria-label={c.forward} onClick={() => navigate(1)}><ArrowRight size={17} /></button><span>Sai <i>/</i> {settings ? c.settings : c[page]}</span>
        {page === 'map' && !settings && crumbs.map((crumb, i) => <button key={`${i}-${crumb.label}`} onClick={crumb.act}>{crumb.label}</button>)}
        <div className="v84-tools"><button aria-label={c.help} onClick={() => setHelp(true)}><CircleHelp size={17} /></button><button aria-label={c.theme} onClick={() => setTheme((t) => t === 'dark' ? 'light' : 'dark')}>{theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}</button></div>
        <nav className="v84-primary" aria-label="Primary"><button onClick={openGlobalSearch}><Search size={15} />{c.search}<kbd>Ctrl K</kbd></button>{PAGES.map((key) => <button key={key} aria-current={page === key ? 'page' : undefined} onClick={() => navigate(`/${key}`)}>{c[key]}</button>)}</nav>
      </header>
      <main id="v84-main" className={`v84-main page-${page}`}>
        {settings ? <><button className="v84-dismiss" onClick={() => setParams({})}>{c.close}</button><SettingsView onReplayFirstRun={() => setFirstRun(true)} /></> : page === 'today' ? <Today onNewChat={() => { conv.startNewThread(); navigate('/chats') }} /> : page === 'chats' ? <><div className="v84-chat-status"><ReadPanel state={conv.threadsState} retry={() => void conv.refreshThreads()}>{() => null}</ReadPanel></div><ChatView conv={conv} onComposerFocusChange={() => undefined} /></> : <KnowledgeView coreState="idle" morphFrom={null} onHome={() => navigate('/today')} onCrumbs={setCrumbs} onAskSource={(source) => { conv.askAbout({ type: 'source', id: source.id, label: source.title, summary: source.summary }, source.title); navigate('/chats') }} />}
      </main>
      {help && <dialog ref={helpDialog} className="v84-help" aria-label={c.help} onCancel={() => setHelp(false)}><h2>{c.help}</h2><p>{c.helpText}</p><button autoFocus onClick={() => setHelp(false)}>{c.close}</button></dialog>}
      {firstRun && <FirstRun onDone={() => setFirstRun(false)} />}
      <HighlightInspector />
    </div>
  </ResearchProvider></AttachmentsProvider></HighlightProvider>
}

export function SaiWorkspace() { return <ToastProvider><Frame /></ToastProvider> }
