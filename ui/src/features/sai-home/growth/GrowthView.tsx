import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  runtimeMemory,
  runtimeNorthStar,
  runtimeOutcomes,
  runtimeProposals,
  runtimeSelfReview,
  runtimeSetMemoryStatus,
  runtimeSetProposalStatus,
  runtimeSkills,
  type AdjustmentProposal,
  type GrowthOutcome,
  type MemoryItem,
  type NorthStar,
  type SkillSummary,
} from '../../../lib/runtimeApi'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../shell/Toast'
import { currentOutcomes, memoryText, outcomeWord, proposalText } from './model'
import './growth.css'

type Data = {
  runs: GrowthOutcome[]
  reflections: GrowthOutcome[]
  proposals: AdjustmentProposal[]
  cases: MemoryItem[]
  /** PATTERN and PROCEDURE records, newest first. */
  patterns: MemoryItem[]
  north: NorthStar | null
  skills: SkillSummary[]
}

const value = <T,>(r: PromiseSettledResult<T>, fallback: T) => (r.status === 'fulfilled' ? r.value : fallback)
/** The newest RUN outcomes a Self Review looks at. */
const REVIEW_OUTCOMES = 20

/**
 * Growth: Outcome → Case → Pattern → Proposal → Skill (ADR-068).
 * Every change here is the person's click: confirm or reject a pattern, ask
 * for a self review, decide a proposal, turn a confirmed pattern into a skill.
 */
export function GrowthView({ section, onOpenSkills, onGrowSkill }: {
  /** Open scrolled to this section (the Home proposals badge). */
  section?: 'proposals'
  onOpenSkills: () => void
  onGrowSkill: (patternId: string) => void
}) {
  const { t, i18n } = useTranslation('saiGrowth')
  const toast = useToast()
  const [data, setData] = useState<Data | null>(null)
  const [reviewing, setReviewing] = useState(false)
  const pal = PALETTES[readTheme()]

  const load = useCallback(() => {
    void Promise.allSettled([
      runtimeOutcomes(100), runtimeProposals(50), runtimeMemory('CASE', 50), runtimeMemory('PATTERN', 100),
      runtimeMemory('PROCEDURE', 100), runtimeNorthStar(), runtimeSkills(),
    ]).then(([o, p, c, pt, pr, n, s]) => {
      setData({
        ...currentOutcomes(value(o, [])),
        proposals: value(p, []),
        cases: value(c, []),
        patterns: [...value(pt, []), ...value(pr, [])].sort((a, b) => b.created_at.localeCompare(a.created_at)),
        north: value(n, null),
        skills: value(s, []),
      })
    })
  }, [])
  useEffect(load, [load])
  // After the first load, so the sections above have their height.
  const proposalsRef = useRef<HTMLElement>(null)
  const loaded = data !== null
  useEffect(() => {
    if (loaded && section === 'proposals') proposalsRef.current?.scrollIntoView({ block: 'start' })
  }, [loaded, section])

  const act = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn()
      toast(t(done))
    } catch {
      toast(t('error.save'))
    }
    load()
  }

  const review = async () => {
    if (!data?.runs.length) return
    setReviewing(true)
    try {
      const { proposal } = await runtimeSelfReview(data.runs.slice(0, REVIEW_OUTCOMES).map((o) => o.id))
      toast(t(proposal ? 'review.proposed' : 'review.nothing'))
    } catch {
      toast(t('error.save'))
    }
    setReviewing(false)
    load()
  }

  const date = (iso: string) => new Date(iso).toLocaleDateString(i18n.language, { month: 'short', day: 'numeric' })
  const outcomes = data ? [...data.reflections, ...data.runs].sort((a, b) => b.created_at.localeCompare(a.created_at)) : []
  const pending = data?.proposals.filter((p) => p.status === 'PROPOSED').length ?? 0
  const livePatterns = data?.patterns.filter((p) => p.status !== 'REJECTED').length
  const skillsOn = data?.skills.filter((s) => s.status === 'ENABLED').length ?? 0
  const skillsPending = data?.skills.filter((s) => s.status === 'PENDING_REVIEW').length ?? 0

  return (
    <div className="sn-g" style={{ ['--ce' as string]: pal.experience, ['--cs' as string]: pal.skills }}>
      <header className="sn-g-head">
        <h1>{t('title')}</h1>
        <p>{t('subtitle')}</p>
      </header>
      <p className="sn-g-boundary" role="note">{t('boundary')}</p>

      <section className="sn-g-ns" aria-label={t('northStar.title')}>
        <h3>{t('northStar.title')}</h3>
        <div className="sn-g-ns-tiles">
          <div><b>{data?.north?.recalled ?? '–'}</b><span>{t('northStar.recalled')}</span></div>
          <div><b>{data?.north?.used_in_decision ?? '–'}</b><span>{t('northStar.decided')}</span></div>
          <div className="signal"><b>{data?.north?.not_recalled_60d ?? '–'}</b><span>{t('northStar.stale')}</span><small>{t('northStar.staleNote')}</small></div>
        </div>
        <p className="sn-g-note">{t('northStar.note')}</p>
      </section>

      <div className="sn-g-stats">
        <div><b>{data?.reflections.length ?? '–'}</b><span>{t('stats.reflections')}</span></div>
        <div><b>{data?.runs.length ?? '–'}</b><span>{t('stats.runs')}</span></div>
        <div><b>{livePatterns ?? '–'}</b><span>{t('stats.patterns')}</span></div>
        <div><b>{data ? pending : '–'}</b><span>{t('stats.pending')}</span></div>
      </div>

      <section className="sn-g-card exp" aria-label={t('outcomes.title')}>
        <h3>{t('outcomes.title')}</h3>
        {data === null ? null : outcomes.length === 0 ? <p className="sn-g-empty">{t('outcomes.empty')}</p> : outcomes.map((o) => (
          <div key={o.id} className="sn-g-row">
            <b>{date(o.created_at)}</b>
            <span className={`sn-g-chip ${o.origin === 'DAILY_REVIEW' ? 'refl' : 'run'}`}>
              {o.origin === 'DAILY_REVIEW' ? t('outcomes.reflection') : t('outcomes.run', { type: outcomeWord(t, o.outcome_type) })}
            </span>
            <p>{o.origin === 'DAILY_REVIEW' ? o.result : o.feedback || o.result}</p>
          </div>
        ))}
        <p className="sn-g-note">{t('outcomes.note')}</p>
      </section>

      <section className="sn-g-card exp" aria-label={t('patterns.title')}>
        <h3>{t('patterns.title')}</h3>
        <h4 className="sn-g-sub">{t('memory.patterns')}</h4>
        {data === null ? null : data.patterns.length === 0 ? <p className="sn-g-empty">{t('memory.patternsEmpty')}</p> : data.patterns.map((m) => { const text = memoryText(m, t); return (
          <div key={m.id} className="sn-g-prop sn-g-mem">
            <div className="sn-g-prop-top">
              <span className="sn-g-chip run">{t(`kind.${m.kind}`)}</span>
              <span className={`sn-g-chip st-${m.status.toLowerCase()}`}>{t(`memStatus.${m.status}`)}</span>
              <span className="sn-g-meta">{t('memory.evidence', { count: m.evidence_count })} · {date(m.created_at)}</span>
            </div>
            <p><b>{text.title}</b></p>
            {text.content && text.content !== text.title && <p className="sn-g-dim">{text.content}</p>}
            {m.status === 'CANDIDATE' && (
              <div className="sn-g-actions">
                <button type="button" className="primary" onClick={() => void act(() => runtimeSetMemoryStatus(m.id, 'CONFIRMED'), 'memory.confirmedToast')}>{t('memory.confirm')}</button>
                <button type="button" onClick={() => void act(() => runtimeSetMemoryStatus(m.id, 'REJECTED'), 'memory.rejectedToast')}>{t('memory.reject')}</button>
              </div>
            )}
            {m.status === 'CONFIRMED' && m.kind === 'PATTERN' && (
              <div className="sn-g-actions"><button type="button" className="skill" onClick={() => onGrowSkill(m.id)}>{t('memory.toSkill')}</button></div>
            )}
          </div>
        ) })}
        <h4 className="sn-g-sub">{t('memory.cases')}</h4>
        {data === null ? null : data.cases.length === 0 ? <p className="sn-g-empty">{t('memory.casesEmpty')}</p> : data.cases.map((c) => (
          <div key={c.id} className="sn-g-row">
            <b>{date(c.created_at)}</b>
            <span className="sn-g-chip">{t('memStatus.OBSERVED')}</span>
            <p>{memoryText(c, t).content || c.title}</p>
          </div>
        ))}
        <p className="sn-g-note">{t('memory.caseNote')}</p>
        <p className="sn-g-note">{t('patterns.how')}</p>
      </section>

      <section ref={proposalsRef} className="sn-g-card" aria-label={t('proposals.title')}>
        <h3>{t('proposals.title')}</h3>
        <div className="sn-g-review">
          <button type="button" className="sn-g-link" disabled={reviewing || !data?.runs.length} onClick={() => void review()}>
            {reviewing ? t('review.running') : t('review.button')}
          </button>
          <p className="sn-g-note">{data && !data.runs.length ? t('review.none') : t('review.note')}</p>
        </div>
        {data === null ? null : data.proposals.length === 0 ? <p className="sn-g-empty">{t('proposals.empty')}</p> : data.proposals.map((p) => { const text = proposalText(p, t); return (
          <div key={p.id} className="sn-g-prop">
            <div className="sn-g-prop-top">
              <span className={`sn-g-chip st-${p.status.toLowerCase()}`}>{t(`status.${p.status}`)}</span>
              <span className="sn-g-meta">{t('proposals.meta', { scope: t(`scope.${p.target_scope}`, { defaultValue: p.target_scope }), confidence: Math.round(p.confidence * 100), runs: p.source_run_ids.length, date: date(p.created_at) })}</span>
            </div>
            <p><small>{t('proposals.observation')}</small>{text.observation}</p>
            <p><small>{t('proposals.change')}</small>{text.change}</p>
            {text.risk && <p><small>{t('proposals.risk')}</small>{text.risk}</p>}
            {p.status === 'PROPOSED' && (
              <div className="sn-g-actions">
                <button type="button" className="primary" onClick={() => void act(() => runtimeSetProposalStatus(p.id, 'APPROVED'), 'proposals.approvedToast')}>{t('proposals.approve')}</button>
                <button type="button" onClick={() => void act(() => runtimeSetProposalStatus(p.id, 'REJECTED'), 'proposals.rejectedToast')}>{t('proposals.reject')}</button>
              </div>
            )}
          </div>
        ) })}
        <p className="sn-g-note">{t('proposals.note')}</p>
      </section>

      <section className="sn-g-card sk" aria-label={t('skills.title')}>
        <h3>{t('skills.title')}</h3>
        <p className="sn-g-empty">{data && data.skills.length ? t('skills.counts', { on: skillsOn, pending: skillsPending }) : t('skills.empty')}</p>
        <button type="button" className="sn-g-link" onClick={onOpenSkills}>{t('skills.open')} →</button>
      </section>
    </div>
  )
}
