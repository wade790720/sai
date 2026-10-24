import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeContext, runtimeDailyDraft, type DailyItemDraft, type DailySource } from '../../../lib/runtimeApi'
import { useHighlights } from '../highlight/HighlightStore'
import { useToast } from '../shell/Toast'
import { useDaily } from './DailyStore'
import { basisOf, currentStreak, dotKind, MAX_ITEMS, parseLocal, type Basis } from './model'
import { AddItemForm, ItemTextEditor } from './PlanEdit'
import './daily.css'

/**
 * The Daily Sync island at the top of Home (V4 production plan, M4).
 * Collapsed: the last 7 days, today n/3, the streak. Click to open; Esc or
 * leaving it with the mouse closes it. Every plan item shows its basis in one
 * line, unless that would only repeat the item (a project of the same name).
 */
export function DailyIsland({ onProfile }: { onProfile: () => void }) {
  const { t, i18n } = useTranslation('saiDaily')
  const { today, plan, review, days, savePlan, tick, setJournal } = useDaily()
  const { items: highlights, inspect } = useHighlights()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [proposal, setProposal] = useState<DailyItemDraft[] | null>(null)
  const [noSources, setNoSources] = useState(false)
  const [busy, setBusy] = useState(false)
  const [projects, setProjects] = useState<Map<string, string>>(new Map())
  /** The item whose text is open for editing: a confirmed item's id, or `d<index>` in the draft. */
  const [editing, setEditing] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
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

  // DAILY-DRAFT-CLARITY: one line, "Basis: …". A highlight opens in the inspector; its text is the tooltip.
  const basisLine = (b: Basis | null) => {
    if (!b) return null
    if (b.kind === 'EXCERPT') return <small className="basis"><button type="button" title={b.quote} onClick={() => inspect(b.id)}>{t('basis.EXCERPT')}</button></small>
    return <small className="basis">{b.kind === 'PROJECT' ? t('basis.PROJECT', { name: b.name }) : t('basis.unknown')}</small>
  }
  const basis = (it: { text: string; source: DailySource }) => basisLine(basisOf(it.source, it.text, projects, highlights))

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
  const move = (i: number, d: number) => {
    setEditing(null)
    setProposal((p) => {
      if (!p || i + d < 0 || i + d >= p.length) return p
      const next = [...p]
      ;[next[i], next[i + d]] = [next[i + d], next[i]]
      return next
    })
  }
  const confirm = async () => {
    if (!proposal?.length) return
    setBusy(true)
    if (!(await savePlan(proposal, 'CONFIRMED'))) { setProposal(null); setEditing(null); setAdding(false) }
    setBusy(false)
  }
  const restToday = async () => {
    setBusy(true)
    if (!(await savePlan([], 'REST'))) { setProposal(null); setNoSources(false) }
    setBusy(false)
  }
  // Draft edits stay on this page until Confirm; edits to a confirmed plan save at once (a new revision).
  const editDraft = (i: number, text: string) => {
    setProposal((p) => p && p.map((it, j) => (j === i ? { ...it, text } : it)))
    setEditing(null)
    return Promise.resolve(null)
  }
  const editConfirmed = async (id: string, text: string) => {
    if (!confirmed) return null
    const err = await savePlan(confirmed.items.map((it) => (it.id === id ? { ...it, text } : it)), 'CONFIRMED')
    if (!err) setEditing(null)
    return err
  }
  // A person's own item: the runtime writes `why` from the source.
  const add = async (text: string, source: DailySource) => {
    const item = { text, source, why: '' }
    if (!confirmed) {
      setProposal((p) => [...(p ?? []), item])
      setAdding(false)
      return null
    }
    const err = await savePlan([...confirmed.items, item], 'CONFIRMED')
    if (!err) setAdding(false)
    return err
  }
  const addControl = (count: number) => (adding
    ? <AddItemForm onAdd={add} onCancel={() => setAdding(false)} />
    : count < MAX_ITEMS && (
      <div className="sn-d-actions"><button type="button" onClick={() => { setEditing(null); setAdding(true) }}>{t('island.addItem')}</button></div>
    ))
  const editButton = (key: string, text: string) => (
    <button type="button" onClick={() => { setAdding(false); setEditing(key) }} aria-label={t('island.edit', { text })}>✎</button>
  )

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
                    {editing === it.id ? (
                      <ItemTextEditor initial={it.text} onSave={(text) => editConfirmed(it.id, text)} onCancel={() => setEditing(null)} />
                    ) : (
                      <>
                        <label>
                          <input type="checkbox" checked={it.done} onChange={(e) => void tick(it, e.target.checked)} aria-label={t('island.tick', { text: it.text })} />
                          <span className="txt">{it.text}{basis(it)}</span>
                        </label>
                        <span className="mv">{editButton(it.id, it.text)}</span>
                      </>
                    )}
                  </li>
                ))}
              </ol>
              {addControl(confirmed.items.length)}
            </>
          ) : proposal ? (
            <>
              <div className="sn-d-head"><span>{t('island.draftHead')}</span><em>{t('island.draftHint')}</em></div>
              <ol className="sn-d-plan">
                {proposal.map((it, i) => (
                  <li key={`${it.source.kind}:${it.source.ref}:${i}`}>
                    <span className="pri">P{i + 1}</span>
                    {editing === `d${i}` ? (
                      <ItemTextEditor initial={it.text} onSave={(text) => editDraft(i, text)} onCancel={() => setEditing(null)} />
                    ) : (
                      <span className="txt">{it.text}{basis(it)}</span>
                    )}
                    <span className="mv">
                      {editButton(`d${i}`, it.text)}
                      <button type="button" onClick={() => move(i, -1)} disabled={i === 0} aria-label={t('island.up')}>↑</button>
                      <button type="button" onClick={() => move(i, 1)} disabled={i === proposal.length - 1} aria-label={t('island.down')}>↓</button>
                      <button type="button" onClick={() => { setEditing(null); setProposal(proposal.filter((_, j) => j !== i)) }} aria-label={t('island.remove')}>×</button>
                    </span>
                  </li>
                ))}
              </ol>
              {proposal.length === 0 && !adding && <p className="sn-d-line">{t('island.allRemoved')}</p>}
              {addControl(proposal.length)}
              <div className="sn-d-actions">
                <button type="button" className="primary" onClick={() => void confirm()} disabled={busy || proposal.length === 0}>{t('island.confirm')}</button>
                <button type="button" onClick={() => { setProposal(null); setEditing(null); setAdding(false) }}>{t('island.discard')}</button>
              </div>
            </>
          ) : (
            <>
              <p className="sn-d-line">{noSources ? t('island.noSources') : rest ? t('island.restLine') : t('island.empty')}</p>
              <div className="sn-d-actions">
                <button type="button" className="primary" onClick={() => void draft()} disabled={busy}>{busy ? t('island.drafting') : t('island.draft')}</button>
                <button type="button" onClick={() => { setProposal([]); setAdding(true) }} disabled={busy}>{t('island.addOwn')}</button>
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
