import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeContext, runtimeDailyDraft, type DailyItemDraft, type DailySource } from '../../../lib/runtimeApi'
import { useHighlights } from '../highlight/HighlightStore'
import { useToast } from '../shell/Toast'
import { useDaily } from './DailyStore'
import { currentStreak, dotKind, parseLocal } from './model'
import './daily.css'

const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)

/**
 * The Daily Sync island at the top of Home (V4 production plan, M4).
 * Collapsed: the last 7 days, today n/3, the streak. Click to open; Esc or
 * leaving it with the mouse closes it. Every plan item shows its source.
 */
export function DailyIsland({ onProfile }: { onProfile: () => void }) {
  const { t, i18n } = useTranslation('saiDaily')
  const { today, plan, review, days, savePlan, tick, setJournal } = useDaily()
  const { items: highlights } = useHighlights()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [proposal, setProposal] = useState<DailyItemDraft[] | null>(null)
  const [noSources, setNoSources] = useState(false)
  const [busy, setBusy] = useState(false)
  const [projects, setProjects] = useState<Map<string, string>>(new Map())
  const root = useRef<HTMLDivElement>(null)
  const pill = useRef<HTMLButtonElement>(null)

  // Project titles for the source chips; highlights come from the page's one list.
  useEffect(() => {
    if (!open) return
    void runtimeContext('PROJECT').then((xs) => setProjects(new Map(xs.map((x) => [x.id, x.title || x.content]))), () => undefined)
  }, [open])

  const week = days.slice(-7)
  const confirmed = plan?.status === 'CONFIRMED' ? plan : null
  const rest = plan?.status === 'REST'
  const streak = currentStreak(days, today)
  const everCheckedIn = days.some((d) => d.plan_confirmed || d.reviewed)
  const weekday = (date: string) => parseLocal(date).toLocaleDateString(i18n.language, { weekday: 'narrow' })

  const sourceLabel = (s: DailySource) => {
    if (s.kind === 'PROJECT') return `${t('source.PROJECT')} · ${projects.get(s.ref) ?? t('source.unknown')}`
    const ex = highlights.find((h) => h.id === s.ref)
    return `${t('source.EXCERPT')} · ${ex ? `“${clip(ex.quote, 60)}”` : t('source.unknown')}`
  }

  const draft = async () => {
    setBusy(true)
    try {
      const items = await runtimeDailyDraft(today)
      setNoSources(items === null)
      setProposal(items)
    } catch {
      toast(t('error.load'))
    } finally {
      setBusy(false)
    }
  }
  const move = (i: number, d: number) => setProposal((p) => {
    if (!p || i + d < 0 || i + d >= p.length) return p
    const next = [...p]
    ;[next[i], next[i + d]] = [next[i + d], next[i]]
    return next
  })
  const confirm = async () => {
    if (!proposal?.length) return
    setBusy(true)
    if (await savePlan(proposal, 'CONFIRMED')) setProposal(null)
    setBusy(false)
  }
  const restToday = async () => {
    setBusy(true)
    if (await savePlan([], 'REST')) { setProposal(null); setNoSources(false) }
    setBusy(false)
  }

  const doneN = confirmed?.items.filter((i) => i.done).length ?? 0
  const status = confirmed ? t('island.today', { done: doneN, total: confirmed.items.length }) : rest ? t('island.rest') : t('island.noPlan')

  return (
    <div
      ref={root}
      className={`sn-d-island ${open ? 'open' : ''}`}
      // A keyboard user working inside the island keeps it open; a mouse click does not count as that (:focus-visible).
      onMouseLeave={() => { if (!root.current?.querySelector(':focus-visible')) setOpen(false) }}
      onKeyDown={(e) => { if (e.key === 'Escape' && open) { setOpen(false); pill.current?.focus() } }}
    >
      <button ref={pill} type="button" className="sn-d-pill" aria-label={t('island.label')} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className="sn-d-week" aria-hidden>
          {week.map((d) => <i key={d.date} className={`${dotKind(d)} ${d.date === today ? 'today' : ''}`} />)}
        </span>
        <span className="sn-d-today">{status}</span>
        <span className="sn-d-streak">{streak > 0 ? t('island.streak', { count: streak }) : everCheckedIn ? t('island.welcome') : ''}</span>
      </button>

      <div className="sn-d-body" inert={!open}>
        <div className="sn-d-inner">
          {week.length > 0 && (
            <div className="sn-d-days">
              {week.map((d) => (
                <div key={d.date} className={`sn-d-day ${d.date === today ? 'today' : ''} ${dotKind(d) === 'rest' ? 'rest' : ''}`}>
                  <b>{weekday(d.date)}</b>
                  <span className={d.plan_confirmed ? 'on' : ''}>{t('island.plan')}</span>
                  <span className={d.reviewed ? 'on' : ''}>{t('island.review')}</span>
                </div>
              ))}
            </div>
          )}

          {confirmed ? (
            <>
              <div className="sn-d-head"><span>{t('island.head')}</span><em>{t('island.confirmed')}</em></div>
              <ol className="sn-d-plan">
                {confirmed.items.map((it, i) => (
                  <li key={it.id} className={it.done ? 'done' : ''}>
                    <span className="pri">P{i + 1}</span>
                    <label>
                      <input type="checkbox" checked={it.done} onChange={(e) => void tick(it, e.target.checked)} aria-label={t('island.tick', { text: it.text })} />
                      <span className="txt">{it.text}<small><b className="chip">{sourceLabel(it.source)}</b> {t(`why.${it.source.kind}`)}</small></span>
                    </label>
                  </li>
                ))}
              </ol>
            </>
          ) : proposal ? (
            <>
              <div className="sn-d-head"><span>{t('island.draftHead')}</span><em>{t('island.draftHint')}</em></div>
              <ol className="sn-d-plan">
                {proposal.map((it, i) => (
                  <li key={`${it.source.kind}:${it.source.ref}`}>
                    <span className="pri">P{i + 1}</span>
                    <span className="txt">{it.text}<small><b className="chip">{sourceLabel(it.source)}</b> {t(`why.${it.source.kind}`)}</small></span>
                    <span className="mv">
                      <button type="button" onClick={() => move(i, -1)} disabled={i === 0} aria-label={t('island.up')}>↑</button>
                      <button type="button" onClick={() => move(i, 1)} disabled={i === proposal.length - 1} aria-label={t('island.down')}>↓</button>
                      <button type="button" onClick={() => setProposal(proposal.filter((_, j) => j !== i))} aria-label={t('island.remove')}>×</button>
                    </span>
                  </li>
                ))}
              </ol>
              {proposal.length === 0 && <p className="sn-d-line">{t('island.allRemoved')}</p>}
              <div className="sn-d-actions">
                <button type="button" className="primary" onClick={() => void confirm()} disabled={busy || proposal.length === 0}>{t('island.confirm')}</button>
                <button type="button" onClick={() => setProposal(null)}>{t('island.discard')}</button>
              </div>
            </>
          ) : (
            <>
              <p className="sn-d-line">{noSources ? t('island.noSources') : rest ? t('island.restLine') : t('island.empty')}</p>
              <div className="sn-d-actions">
                <button type="button" className="primary" onClick={() => void draft()} disabled={busy}>{busy ? t('island.drafting') : t('island.draft')}</button>
                {!rest && <button type="button" onClick={() => void restToday()} disabled={busy}>{t('island.restToday')}</button>}
              </div>
            </>
          )}

          <div className="sn-d-actions foot">
            <button type="button" className="review" onClick={() => { setOpen(false); setJournal(true) }}>{review ? t('island.editReview') : t('island.writeReview')}</button>
            <button type="button" className="link" onClick={onProfile}>{t('island.year')}</button>
          </div>
          <p className="sn-d-note">{t('island.note')}</p>
        </div>
      </div>
    </div>
  )
}
