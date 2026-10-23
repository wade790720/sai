import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  runtimeHomeState,
  runtimeOutcomes,
  runtimeProposals,
  runtimeSetProposalStatus,
  type AdjustmentProposal,
  type GrowthOutcome,
} from '../../../lib/runtimeApi'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../shell/Toast'
import { currentOutcomes } from './model'
import './growth.css'

type Data = { runs: GrowthOutcome[]; reflections: GrowthOutcome[]; patterns: number | null; proposals: AdjustmentProposal[] }

/**
 * Growth: Outcome → Case → Pattern → Proposal, as the runtime has it today.
 * Read-only except the one human action the runtime offers: approve or reject a proposal.
 */
export function GrowthView() {
  const { t, i18n } = useTranslation('saiGrowth')
  const toast = useToast()
  const [data, setData] = useState<Data | null>(null)
  const pal = PALETTES[readTheme()]

  const load = useCallback(() => {
    void Promise.allSettled([runtimeOutcomes(100), runtimeProposals(50), runtimeHomeState()]).then(([o, p, h]) => {
      const n = h.status === 'fulfilled' ? Number(h.value.recent_learning) : NaN
      setData({
        ...currentOutcomes(o.status === 'fulfilled' ? o.value : []),
        proposals: p.status === 'fulfilled' ? p.value : [],
        patterns: Number.isFinite(n) ? n : null,
      })
    })
  }, [])
  useEffect(load, [load])

  const decide = async (id: string, status: 'APPROVED' | 'REJECTED') => {
    try {
      await runtimeSetProposalStatus(id, status)
      toast(t(status === 'APPROVED' ? 'proposals.approvedToast' : 'proposals.rejectedToast'))
    } catch {
      toast(t('error.save'))
    }
    load()
  }

  const date = (iso: string) => new Date(iso).toLocaleDateString(i18n.language, { month: 'short', day: 'numeric' })
  const outcomes = data ? [...data.reflections, ...data.runs].sort((a, b) => b.created_at.localeCompare(a.created_at)) : []
  const pending = data?.proposals.filter((p) => p.status === 'PROPOSED').length ?? 0

  return (
    <div className="sn-g" style={{ ['--ce' as string]: pal.experience, ['--cs' as string]: pal.skills }}>
      <header className="sn-g-head">
        <h1>{t('title')}</h1>
        <p>{t('subtitle')}</p>
      </header>
      <p className="sn-g-boundary" role="note">{t('boundary')}</p>

      <div className="sn-g-stats">
        <div><b>{data?.reflections.length ?? '–'}</b><span>{t('stats.reflections')}</span></div>
        <div><b>{data?.runs.length ?? '–'}</b><span>{t('stats.runs')}</span></div>
        <div><b>{data?.patterns ?? '–'}</b><span>{t('stats.patterns')}</span></div>
        <div><b>{data ? pending : '–'}</b><span>{t('stats.pending')}</span></div>
      </div>

      <section className="sn-g-card exp" aria-label={t('outcomes.title')}>
        <h3>{t('outcomes.title')}</h3>
        {data === null ? null : outcomes.length === 0 ? <p className="sn-g-empty">{t('outcomes.empty')}</p> : outcomes.map((o) => (
          <div key={o.id} className="sn-g-row">
            <b>{date(o.created_at)}</b>
            <span className={`sn-g-chip ${o.origin === 'DAILY_REVIEW' ? 'refl' : 'run'}`}>
              {o.origin === 'DAILY_REVIEW' ? t('outcomes.reflection') : t('outcomes.run', { type: o.outcome_type })}
            </span>
            <p>{o.origin === 'DAILY_REVIEW' ? o.result : o.feedback || o.result}</p>
          </div>
        ))}
        <p className="sn-g-note">{t('outcomes.note')}</p>
      </section>

      <section className="sn-g-card exp" aria-label={t('patterns.title')}>
        <h3>{t('patterns.title')}</h3>
        <p className="sn-g-empty">{data?.patterns ? t('patterns.count', { count: data.patterns }) : t('patterns.empty')}</p>
        <p className="sn-g-note">{t('patterns.how')}</p>
        <p className="sn-g-note">{t('patterns.notListed')}</p>
      </section>

      <section className="sn-g-card" aria-label={t('proposals.title')}>
        <h3>{t('proposals.title')}</h3>
        {data === null ? null : data.proposals.length === 0 ? <p className="sn-g-empty">{t('proposals.empty')}</p> : data.proposals.map((p) => (
          <div key={p.id} className="sn-g-prop">
            <div className="sn-g-prop-top">
              <span className={`sn-g-chip st-${p.status.toLowerCase()}`}>{t(`status.${p.status}`)}</span>
              <span className="sn-g-meta">{t('proposals.meta', { scope: p.target_scope, confidence: Math.round(p.confidence * 100), runs: p.source_run_ids.length, date: date(p.created_at) })}</span>
            </div>
            <p><small>{t('proposals.observation')}</small>{p.observation}</p>
            <p><small>{t('proposals.change')}</small>{p.proposed_change}</p>
            {p.risk && <p><small>{t('proposals.risk')}</small>{p.risk}</p>}
            {p.status === 'PROPOSED' && (
              <div className="sn-g-actions">
                <button type="button" className="primary" onClick={() => void decide(p.id, 'APPROVED')}>{t('proposals.approve')}</button>
                <button type="button" onClick={() => void decide(p.id, 'REJECTED')}>{t('proposals.reject')}</button>
              </div>
            )}
          </div>
        ))}
        <p className="sn-g-note">{t('proposals.note')}</p>
      </section>

      <section className="sn-g-card sk" aria-label={t('skills.title')}>
        <h3>{t('skills.title')}</h3>
        <p className="sn-g-empty">{t('skills.empty')}</p>
      </section>
    </div>
  )
}
