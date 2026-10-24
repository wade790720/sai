import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import {
  runtimeActivityYear,
  runtimeAnswerDailyRecall,
  runtimeDaily,
  runtimeSaveDailyPlan,
  runtimeSaveDailyReview,
  runtimeSetDailyItemDone,
  type ActivityDay,
  type ContextItem,
  type DailyItem,
  type DailyItemDraft,
  type DailyPlan,
  type DailyPlanStatus,
  type DailyRecallAnswer,
  type DailyReview,
  type DailyReviewInput,
  modeKey,
} from '../../../lib/runtimeApi'
import { useToast } from '../shell/Toast'
import { dayWatcher, eveningOfferDue, localDate, planErrorKey } from './model'

const OFFERED_KEY = 'sai.daily.eveningOffered'
const readOffered = () => { try { return localStorage.getItem(modeKey(OFFERED_KEY)) } catch { return null } }
const writeOffered = (d: string) => { try { localStorage.setItem(modeKey(OFFERED_KEY), d) } catch { /* private window: offer again next load */ } }

interface DailyStore {
  today: string
  plan: DailyPlan | null
  review: DailyReview | null
  /** /v1/activity/year, oldest first, ending today. Empty when the runtime did not answer. */
  days: ActivityDay[]
  loaded: boolean
  refresh: () => Promise<void>
  /** null when saved; else the saiDaily i18n key that says why not (also shown as a toast). */
  savePlan: (items: (DailyItemDraft & { id?: string })[], status: DailyPlanStatus) => Promise<string | null>
  tick: (item: DailyItem, done: boolean) => Promise<void>
  saveReview: (input: Omit<DailyReviewInput, 'expected_revision'>) => Promise<ContextItem[] | null>
  /** DAILY-RECALL-001: true when the answer was stored (the review, if any, carries it). */
  answerRecall: (recallId: string, answer: DailyRecallAnswer) => Promise<boolean>
  journal: boolean
  setJournal: (open: boolean) => void
}

const Ctx = createContext<DailyStore | null>(null)

/**
 * Today's plan and review and the year of activity, shared by the island,
 * the evening review and Profile. `now` is injectable so a test can fake the clock.
 */
export function DailyProvider({ children, offerEvening, now = () => new Date() }: { children: ReactNode; offerEvening: boolean; now?: () => Date }) {
  const { t } = useTranslation('saiDaily')
  const toast = useToast()
  const [today, setToday] = useState(() => localDate(now()))
  const [plan, setPlan] = useState<DailyPlan | null>(null)
  const [review, setReview] = useState<DailyReview | null>(null)
  const [days, setDays] = useState<ActivityDay[]>([])
  const [loaded, setLoaded] = useState(false)
  const [journal, setJournal] = useState(false)
  const nowRef = useRef(now)
  useEffect(() => { nowRef.current = now })
  // The plan revision the next write must send: set from every plan the runtime answers with.
  const revRef = useRef(0)
  const showPlan = useCallback((p: DailyPlan | null) => { revRef.current = p?.revision ?? 0; setPlan(p) }, [])

  const refresh = useCallback(async () => {
    const date = localDate(nowRef.current())
    setToday(date)
    const [d, a] = await Promise.allSettled([runtimeDaily(date), runtimeActivityYear()])
    if (d.status === 'fulfilled') { showPlan(d.value.plan); setReview(d.value.review) }
    if (a.status === 'fulfilled') setDays(a.value)
    setLoaded(true)
  }, [showPlan])
  useEffect(() => { void refresh() }, [refresh])

  // A page left open past midnight moves to the new day: every minute, when it is shown again, and before each write.
  const watch = useRef<ReturnType<typeof dayWatcher> | null>(null)
  useEffect(() => {
    const w = dayWatcher(() => nowRef.current(), () => { void refresh() })
    watch.current = w
    const check = () => { w.check() }
    const id = window.setInterval(check, 60_000)
    document.addEventListener('visibilitychange', check)
    window.addEventListener('focus', check)
    return () => {
      window.clearInterval(id)
      document.removeEventListener('visibilitychange', check)
      window.removeEventListener('focus', check)
    }
  }, [refresh])
  /** True (and the page re-reads) when the date moved: the write is not sent to yesterday. */
  const newDay = useCallback(() => {
    if (!watch.current?.check()) return false
    toast(t('error.newDay'))
    return true
  }, [toast, t])

  // A refused write never leaves a stale view: re-read, then say why.
  const failed = useCallback((err: unknown) => {
    const key = planErrorKey(err)
    void refresh()
    toast(t(key))
    return key
  }, [refresh, toast, t])

  const savePlan = useCallback(async (items: (DailyItemDraft & { id?: string })[], status: DailyPlanStatus) => {
    if (newDay()) return 'error.newDay'
    try {
      showPlan(await runtimeSaveDailyPlan(today, { items, status, expected_revision: revRef.current }))
      void runtimeActivityYear().then(setDays, () => undefined)
      return null
    } catch (err) {
      return failed(err)
    }
  }, [today, newDay, showPlan, failed])

  // Ticks run one after another, each with the revision the previous answer carried.
  const queue = useRef<Promise<void>>(Promise.resolve())
  const pending = useRef(0)
  const tick = useCallback((item: DailyItem, done: boolean) => {
    if (newDay()) return Promise.resolve()
    // The tick shows at once; a refused write re-reads the plan.
    setPlan((p) => p && { ...p, items: p.items.map((i) => (i.id === item.id ? { ...i, done } : i)) })
    pending.current++
    const run = async () => {
      try {
        const next = await runtimeSetDailyItemDone(today, item.id, done, revRef.current)
        revRef.current = next.revision
        // Only the last answer is drawn, so a later tick still in the queue does not flicker back.
        if (pending.current === 1) setPlan(next)
      } catch (err) {
        failed(err)
      } finally {
        pending.current--
      }
    }
    queue.current = queue.current.then(run)
    return queue.current
  }, [today, newDay, failed])

  const saveReview = useCallback(async (input: Omit<DailyReviewInput, 'expected_revision'>) => {
    if (newDay()) return null
    try {
      const res = await runtimeSaveDailyReview(today, { ...input, ...(review ? { expected_revision: review.revision } : {}) })
      setReview(res.review)
      void runtimeActivityYear().then(setDays, () => undefined)
      toast(t(res.inferences.length ? 'journal.savedNoticed' : 'journal.saved'))
      return res.inferences
    } catch (err) {
      failed(err)
      return null
    }
  }, [today, review, newDay, failed, toast, t])

  const answerRecall = useCallback(async (recallId: string, answer: DailyRecallAnswer) => {
    if (newDay()) return false
    try {
      const next = await runtimeAnswerDailyRecall(today, recallId, answer)
      if (next) setReview(next)
      return true
    } catch (err) {
      failed(err)
      return false
    }
  }, [today, newDay, failed])

  // The evening offer: once a day, in the app only (never a notification).
  useEffect(() => {
    if (!offerEvening || !loaded) return
    const check = () => {
      const at = nowRef.current()
      if (!eveningOfferDue(at, review !== null, readOffered())) return
      writeOffered(localDate(at))
      setJournal(true)
    }
    check()
    const id = window.setInterval(check, 60_000)
    return () => window.clearInterval(id)
  }, [offerEvening, loaded, review])

  const value = useMemo<DailyStore>(() => ({
    today, plan, review, days, loaded, refresh, savePlan, tick, saveReview, answerRecall, journal, setJournal,
  }), [today, plan, review, days, loaded, refresh, savePlan, tick, saveReview, answerRecall, journal])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useDaily(): DailyStore {
  const store = useContext(Ctx)
  if (!store) throw new Error('useDaily needs DailyProvider')
  return store
}
