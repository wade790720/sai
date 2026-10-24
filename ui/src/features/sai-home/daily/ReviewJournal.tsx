import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeDailyRecall, type DailyRecall, type DailyRecallAnswer } from '../../../lib/runtimeApi'
import { useDaily } from './DailyStore'

const ANSWERS: DailyRecallAnswer[] = ['USED', 'NOT_USED', 'NOT_NEEDED']
const clip = (s: string, n = 80) => (s.length <= n ? s : `${s.slice(0, n - 1)}…`)

/**
 * DAILY-RECALL-001: one old highlight and one question, above the review form.
 * The runtime picks it (no model call); a day already answered shows nothing.
 */
function RecallCard() {
  const { t } = useTranslation('saiDaily')
  const { today, answerRecall } = useDaily()
  const [recall, setRecall] = useState<DailyRecall | null>(null)
  const [answered, setAnswered] = useState<DailyRecallAnswer | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let live = true
    runtimeDailyRecall(today).then((r) => { if (live) setRecall(r) }, () => undefined)
    return () => { live = false }
  }, [today])
  if (answered) return <p className="sn-d-recall done" role="status">{t(`recall.thanks.${answered}`)}</p>
  if (!recall) return null
  const at = new Date(recall.created_at)
  const source = recall.source.label || t(`recall.source.${recall.source.kind}`, { defaultValue: t('recall.source.chat') })
  const answer = async (a: DailyRecallAnswer) => {
    setBusy(true)
    const ok = await answerRecall(recall.recall_id, a)
    setBusy(false)
    if (ok) setAnswered(a)
  }
  return (
    <div className="sn-d-recall" role="group" aria-label={t('recall.label')}>
      <p>{t('recall.question', { date: `${at.getMonth() + 1}/${at.getDate()}`, quote: clip(recall.quote), source })}</p>
      <div className="sn-d-recall-actions">
        {ANSWERS.map((a) => <button key={a} type="button" disabled={busy} onClick={() => void answer(a)}>{t(`recall.answer.${a}`)}</button>)}
      </div>
      <small>{t('recall.deleteNote')}</small>
    </div>
  )
}

/**
 * The evening review (modal). Done and deferred come from today's plan; the
 * person writes what got in the way, one sentence learned, and their energy.
 * The learned sentence becomes an Outcome (ADR-065).
 */
export function ReviewJournal() {
  const { t } = useTranslation('saiDaily')
  const { plan, review, saveReview, setJournal } = useDaily()
  const [blocked, setBlocked] = useState(review?.blocked ?? '')
  const [learned, setLearned] = useState(review?.learned ?? '')
  const [energy, setEnergy] = useState(review?.energy ?? 3)
  const [busy, setBusy] = useState(false)
  const first = useRef<HTMLTextAreaElement>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const energyRefs = useRef<(HTMLButtonElement | null)[]>([])
  // Focus moves in on open and back on close; an opener that is now hidden (the closed island) hands over to the island pill.
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null
    first.current?.focus()
    return () => {
      const back = opener && opener.isConnected && !opener.closest('[inert]') ? opener : document.querySelector<HTMLElement>('.sn-d-pill')
      back?.focus()
    }
  }, [])

  const items = plan?.status === 'CONFIRMED' ? plan.items : []
  const done = items.filter((i) => i.done).map((i) => i.text)
  const deferred = items.filter((i) => !i.done).map((i) => i.text)
  const close = () => setJournal(false)

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { close(); return }
    if (e.key !== 'Tab' || !dialog.current) return
    // Focus stays inside the dialog: Tab from the last control goes to the first, Shift+Tab the other way.
    const all = [...dialog.current.querySelectorAll<HTMLElement>('button, textarea, [tabindex]')].filter((el) => el.tabIndex >= 0 && !el.hasAttribute('disabled'))
    const [head, tail] = [all[0], all[all.length - 1]]
    if (e.shiftKey && document.activeElement === head) { e.preventDefault(); tail?.focus() }
    else if (!e.shiftKey && document.activeElement === tail) { e.preventDefault(); head?.focus() }
  }

  // One tab stop for the energy group; arrow keys move the choice (WAI-ARIA radio group).
  const onEnergyKey = (e: KeyboardEvent) => {
    const next = { ArrowRight: energy + 1, ArrowUp: energy + 1, ArrowLeft: energy - 1, ArrowDown: energy - 1, Home: 1, End: 5 }[e.key]
    if (next === undefined) return
    e.preventDefault()
    const n = Math.min(5, Math.max(1, next))
    setEnergy(n)
    energyRefs.current[n - 1]?.focus()
  }

  const save = async () => {
    setBusy(true)
    // The toast says when Sai noticed a pattern; Profile lists it with its sources.
    const saved = await saveReview({ done, deferred, blocked, learned, energy })
    setBusy(false)
    if (saved !== null) close()
  }

  return (
    <div className="sn-d-modal" onKeyDown={onKeyDown}>
      <div ref={dialog} className="sn-d-journal" role="dialog" aria-modal="true" aria-label={t('journal.title')}>
        <div className="sn-d-j-head"><span className="moon" aria-hidden />{t('journal.title')}<button type="button" onClick={close} aria-label={t('journal.close')}>×</button></div>
        <RecallCard />
        <h2>{t('journal.heading')}</h2>
        <div className="sn-d-j-sec"><span>{t('journal.done')}</span>
          {done.length ? <ul>{done.map((x) => <li key={x}>✓ {x}</li>)}</ul> : <p className="muted">{t('journal.doneEmpty')}</p>}
          {deferred.length > 0 && <p className="muted">{t('journal.deferred')}: {deferred.join(' · ')}</p>}
        </div>
        <label className="sn-d-j-sec"><span>{t('journal.blocked')}</span>
          <textarea ref={first} value={blocked} onChange={(e) => setBlocked(e.target.value)} rows={2} maxLength={500} placeholder={t('journal.blockedHint')} />
        </label>
        <label className="sn-d-j-sec"><span>{t('journal.learned')}</span>
          <textarea value={learned} onChange={(e) => setLearned(e.target.value)} rows={2} maxLength={500} placeholder={t('journal.learnedPlaceholder')} />
          <small>{t('journal.learnedHint')}</small>
        </label>
        <div className="sn-d-j-sec" role="radiogroup" aria-label={t('journal.energy')}><span>{t('journal.energy')}</span>
          <div className="sn-d-j-energy" onKeyDown={onEnergyKey}>
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} ref={(el) => { energyRefs.current[n - 1] = el }} type="button" role="radio" tabIndex={n === energy ? 0 : -1} aria-checked={n === energy} className={n <= energy ? 'on' : ''} onClick={() => setEnergy(n)} aria-label={t('journal.energyN', { n })} />
            ))}
          </div>
        </div>
        <div className="sn-d-j-actions">
          <span>{t('journal.privacy')}</span>
          <button type="button" onClick={close}>{t('journal.later')}</button>
          <button type="button" className="primary" onClick={() => void save()} disabled={busy}>{t('journal.save')}</button>
        </div>
      </div>
    </div>
  )
}
