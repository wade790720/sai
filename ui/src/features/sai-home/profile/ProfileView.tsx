import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  runtimeConfirmSelfItem,
  runtimeContext,
  runtimeDailyReviews,
  runtimeDeleteContext,
  runtimeEditContext,
  runtimeReviewCase,
  runtimeUniverse,
  runtimeWorldGraph,
  type ContextItem,
  type DailyReview,
} from '../../../lib/runtimeApi'
import { useDaily } from '../daily/DailyStore'
import { currentStreak, gridLevel, inferenceMessage, longestStreak, parseLocal, pythonWeekdayDate, weekColumns } from '../daily/model'
import { useHighlights } from '../highlight/HighlightStore'
import { buildKnowledgeIndex } from '../knowledge/model'
import { SandboxStart } from '../sandbox/Sandbox'
import { inSandbox } from '../sandbox/mode'
import { useToast } from '../shell/Toast'
import '../daily/daily.css'
import '../growth/growth.css'

/** Inferences Daily Sync wrote (ADR-065): INFERRED PROFILE items with their source review ids. */
const isDailyInference = (i: ContextItem) => i.origin === 'INFERRED' && i.metadata?.inferred_by === 'daily_sync' && i.lifecycle !== 'REJECTED'
const sourceCount = (i: ContextItem) => { const s = i.metadata?.sources; return Array.isArray(s) ? s.length : 0 }

/** Profile: a year of activity, where attention went, and what Sai learned from the reviews. */
export function ProfileView({ onGrowth }: { onGrowth: () => void }) {
  const { t, i18n } = useTranslation('saiDaily')
  const { t: tg } = useTranslation('saiGrowth')
  const { t: ts } = useTranslation('saiSandbox')
  const { today, days } = useDaily()
  const { items: highlights } = useHighlights()
  const toast = useToast()
  const [reviews, setReviews] = useState<DailyReview[] | null>(null)
  const [learned, setLearned] = useState<ContextItem[] | null>(null)
  const [attention, setAttention] = useState<{ label: string; n: number }[]>([])
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null)
  // N4: which reviews the person turned into a Case in this visit, and whether it was new.
  const [cased, setCased] = useState<Record<string, 'caseAdded' | 'caseExisting'>>({})

  const loadLearned = useCallback(
    () => runtimeContext('PROFILE').then((xs) => setLearned(xs.filter(isDailyInference)), () => setLearned([])),
    [],
  )
  useEffect(() => {
    void loadLearned()
    void runtimeDailyReviews(10).then(setReviews, () => setReviews([]))
  }, [loadLearned, days])

  // Highlights per domain, by the same filing rules as Knowledge. No domain with highlights: the section hides.
  useEffect(() => {
    void Promise.allSettled([runtimeUniverse(), runtimeWorldGraph()]).then(([u, g]) => {
      const idx = buildKnowledgeIndex({
        universe: u.status === 'fulfilled' ? u.value : null,
        graph: g.status === 'fulfilled' ? g.value : null,
        highlights,
        unplacedLabel: '',
      })
      setAttention(idx.domains.filter((d) => !d.unplaced).map((d) => ({ label: d.label, n: idx.counts(d.id).highlights })).filter((d) => d.n > 0))
    })
  }, [highlights])

  const act = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn()
      toast(t(done))
    } catch {
      toast(t('error.save'))
    }
    setEditing(null)
    void loadLearned()
  }

  const makeCase = async (r: DailyReview) => {
    try {
      const { created } = await runtimeReviewCase(r.date)
      setCased((c) => ({ ...c, [r.id]: created ? 'caseAdded' : 'caseExisting' }))
    } catch {
      toast(t('error.save'))
    }
  }

  const weeks = useMemo(() => weekColumns(days), [days])
  const fmt = (date: string, o: Intl.DateTimeFormatOptions) => parseLocal(date).toLocaleDateString(i18n.language, o)
  const months = weeks.map((w, i) => {
    const d = w.find(Boolean)
    return d && i > 0 && parseLocal(d.date).getDate() <= 7 ? fmt(d.date, { month: 'short' }) : ''
  })
  // Monday, Wednesday, Friday: rows 1, 3, 5 of a Sunday-first week (2026-10-18 is a Sunday).
  const wd = (n: number) => fmt(`2026-10-${18 + n}`, { weekday: 'short' })
  const cellTitle = (d: (typeof days)[number]) =>
    [t('profile.cell', { date: fmt(d.date, { dateStyle: 'medium' }), count: d.captures }),
      d.plan_confirmed && t('profile.cellPlan'), d.reviewed && t('profile.cellReview'), d.rest && t('profile.cellRest')].filter(Boolean).join(' · ')
  // Sai's observations are stored in one language; the numbers are rendered in the reader's. Edited items keep the person's words.
  const num = (x: number) => x.toLocaleString(i18n.language, { maximumFractionDigits: 1 })
  const inferenceText = (it: ContextItem) => {
    const m = inferenceMessage(it)
    if (!m) return it.content
    const c = m.counts
    return m.key === 'daily.plan_follow_through'
      ? t('profile.infer.daily.plan_follow_through', { days: c.days, planned: c.planned, finished: c.finished })
      : t('profile.infer.daily.energy_by_weekday', {
        weekday: fmt(pythonWeekdayDate(c.weekday), { weekday: 'long' }), average: num(c.average_energy),
        n: c.reviews_on_weekday, total: c.reviews_total, overall: num(c.overall_average_energy),
      })
  }
  const maxDom = Math.max(1, ...attention.map((d) => d.n))
  const sentences = (reviews ?? []).filter((r) => r.learned)

  return (
    <div className="sn-d-pf">
      <header className="sn-d-p-head">
        <h1>{t('profile.title')}</h1>
        <p>{t('profile.subtitle')}</p>
        <button type="button" className="sn-g-link" onClick={onGrowth}>{tg('open')} →</button>
        {!inSandbox() && <p className="sn-sb-profile">{ts('profile.lead')} <SandboxStart /></p>}
      </header>
      <div className="sn-d-p-stats">
        <div><b>{highlights.length}</b><span>{t('profile.stats.highlights')}</span></div>
        <div><b>{currentStreak(days, today)}</b><span>{t('profile.stats.streak')}</span></div>
        <div><b>{longestStreak(days, today)}</b><span>{t('profile.stats.longest')}</span></div>
        <div><b>{days.filter((d) => d.reviewed).length}</b><span>{t('profile.stats.reviews')}</span></div>
        <div><b>{days.filter((d) => d.plan_confirmed).length}</b><span>{t('profile.stats.plans')}</span></div>
      </div>

      <section className="sn-d-p-card" aria-label={t('profile.gridLabel')}>
        {days.length === 0 ? <p className="sn-d-p-empty">{t('profile.gridUnavailable')}</p> : (
          <div className="sn-d-p-grid">
            <div className="sn-d-p-months" aria-hidden>{months.map((m, i) => <span key={i}>{m}</span>)}</div>
            <div className="sn-d-p-rows">
              <div className="sn-d-p-wd" aria-hidden><span /><span>{wd(1)}</span><span /><span>{wd(3)}</span><span /><span>{wd(5)}</span><span /></div>
              <div className="sn-d-p-cols">
                {weeks.map((w, i) => (
                  <div key={i} className="sn-d-p-col">
                    {Array.from({ length: 7 }, (_, j) => {
                      const d = w[j]
                      if (!d) return <i key={j} className="empty" />
                      const level = gridLevel(d)
                      return <i key={j} data-date={d.date} className={`${level === 'rest' ? 'rest' : `l${level}`} ${d.date === today ? 'today' : ''}`} title={cellTitle(d)} />
                    })}
                  </div>
                ))}
              </div>
            </div>
            <div className="sn-d-p-legend">
              <span>{t('profile.legend')}</span>
              <span className="lg">{t('profile.less')}<i className="l0" /><i className="l1" /><i className="l2" /><i className="l3" /><i className="l4" />{t('profile.more')}<i className="rest" />{t('profile.restDay')}</span>
            </div>
          </div>
        )}
      </section>

      <div className="sn-d-p-two">
        {attention.length > 0 && (
          <section className="sn-d-p-card">
            <h3>{t('profile.attention')}</h3>
            {attention.map((d) => <div key={d.label} className="sn-d-p-bar"><span>{d.label}</span><i style={{ width: `${(d.n / maxDom) * 100}%` }} /><b>{d.n}</b></div>)}
            <p className="sn-d-p-note">{t('profile.attentionNote')}</p>
          </section>
        )}
        <section className="sn-d-p-card">
          <h3>{t('profile.learned')}</h3>
          {learned === null ? null : learned.length === 0 ? <p className="sn-d-p-empty">{t('profile.learnedEmpty')}</p> : learned.map((it) => (
            <div key={it.id} className="sn-d-p-learn">
              {editing?.id === it.id ? (
                <>
                  <textarea value={editing.text} onChange={(e) => setEditing({ id: it.id, text: e.target.value })} rows={2} aria-label={t('profile.edit')} />
                  <button type="button" onClick={() => void act(() => runtimeEditContext(it.id, editing.text.trim()), 'profile.edited')} disabled={!editing.text.trim()}>{t('profile.save')}</button>
                  <button type="button" onClick={() => setEditing(null)}>{t('profile.cancel')}</button>
                </>
              ) : (
                <>
                  <p>{inferenceText(it)}<small>{t('profile.fromReviews', { count: sourceCount(it) })} · {it.supersedes ? t('profile.editedBadge') : it.lifecycle === 'CONFIRMED' ? t('profile.confirmedBadge') : t('profile.suggested')}</small></p>
                  {it.lifecycle !== 'CONFIRMED' && <button type="button" onClick={() => void act(() => runtimeConfirmSelfItem(it.id), 'profile.confirmedToast')}>{t('profile.confirm')}</button>}
                  <button type="button" onClick={() => setEditing({ id: it.id, text: inferenceText(it) })}>{t('profile.edit')}</button>
                  <button type="button" onClick={() => void act(() => runtimeDeleteContext(it.id), 'profile.deleted')}>{t('profile.delete')}</button>
                </>
              )}
            </div>
          ))}
          <p className="sn-d-p-note">{t('profile.learnedNote')}</p>
        </section>
      </div>

      <section className="sn-d-p-card">
        <h3>{t('profile.recent')}</h3>
        {reviews === null ? null : sentences.length === 0 ? <p className="sn-d-p-empty">{t('profile.recentEmpty')}</p>
          : sentences.map((r) => (
            <div key={r.id} className="sn-d-p-review">
              <b>{fmt(r.date, { month: 'short', day: 'numeric' })}</b>
              <span>{r.learned}</span>
              {cased[r.id]
                ? <em className="sn-d-p-cased" role="status">{t(`profile.${cased[r.id]}`)}</em>
                : <button type="button" className="sn-d-p-case" onClick={() => void makeCase(r)}>{t('profile.makeCase')}</button>}
            </div>
          ))}
        {sentences.length > 0 && <p className="sn-d-p-note">{t('profile.caseNote')}</p>}
      </section>
    </div>
  )
}
