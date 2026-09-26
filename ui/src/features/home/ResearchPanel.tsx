import { createContext, useContext, useEffect, useState } from 'react'
import { FlaskConical, History, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  runtimeResearchCancel,
  runtimeResearchList,
  runtimeResearchRun,
  type ResearchSummary,
} from '../../lib/runtimeApi'

/**
 * LIVING-004B — the minimal Research UI.
 *
 * - The switch arms Research for the NEXT send only (I3). Arming sends nothing;
 *   the page turns it off again when that send finishes.
 * - While a send is pending, the banner shows its research run's real state
 *   (persisted by the runtime at each stage) and offers a cooperative cancel.
 * - The card under an answer and the history panel are read-only.
 */

export type ResearchUi = {
  armed: boolean
  setArmed: (on: boolean) => void
  /** client_turn_id of the send in flight, if any. */
  activeKey: string | null
}

const ResearchContext = createContext<ResearchUi | null>(null)
export const ResearchProvider = ResearchContext.Provider
export const useResearch = () => useContext(ResearchContext)

const TERMINAL = new Set(['COMPLETED', 'PARTIAL', 'CANCELLED', 'TIMED_OUT', 'FAILED'])

export function ResearchSwitch({ disabled }: { disabled: boolean }) {
  const research = useResearch()
  const { t } = useTranslation('home')
  const [historyOpen, setHistoryOpen] = useState(false)
  if (!research) return null
  return (
    <span className="sai-research__tools">
      <button
        type="button"
        className={`sai-research__switch${research.armed ? ' is-on' : ''}`}
        aria-pressed={research.armed}
        disabled={disabled}
        onClick={() => research.setArmed(!research.armed)}
        title={t('research.switchHint')}
      >
        <FlaskConical size={14} strokeWidth={1.8} aria-hidden />
        <span>{t('research.mode')}</span>
      </button>
      <button
        type="button"
        className="sai-research__history-btn"
        aria-expanded={historyOpen}
        aria-label={t('research.history')}
        title={t('research.history')}
        onClick={() => setHistoryOpen((v) => !v)}
      >
        <History size={14} strokeWidth={1.8} aria-hidden />
      </button>
      {historyOpen && <ResearchHistory onClose={() => setHistoryOpen(false)} />}
    </span>
  )
}

/** Live state of the send in flight — only when that send IS a research run. */
export function ResearchLive() {
  const research = useResearch()
  const { t } = useTranslation('home')
  const key = research?.activeKey ?? null
  const [run, setRun] = useState<ResearchSummary | null>(null)
  // Keyed by client_turn_id, so a new send never shows the previous run's state.
  const [cancelledKey, setCancelledKey] = useState<string | null>(null)
  const cancelling = key !== null && cancelledKey === key

  useEffect(() => {
    if (!key) return
    let alive = true
    const poll = async () => {
      try {
        const runs = await runtimeResearchList(5)
        if (alive) setRun(runs.find((r) => r.client_turn_id === key) ?? null)
      } catch {
        // unreachable for a moment: keep what is on screen
      }
    }
    void poll()
    const id = setInterval(() => void poll(), 1500)
    return () => {
      alive = false
      clearInterval(id)
    }
  }, [key])

  if (!key || !run || run.client_turn_id !== key || TERMINAL.has(run.state)) return null
  const handled = run.sources.filter((s) => s.acquisition_mode === 'FRESH_FETCH' || s.acquisition_mode === 'CACHE_REINCLUSION').length
  const total = run.planned_sources ?? 0
  return (
    <div className="sai-research__live" role="status">
      <span>
        {t('research.active')} · {t(`research.state.${run.state}`)}
        {total > 0 && ` · ${t('research.progress', { done: Math.min(handled, total), total })}`}
      </span>
      <button
        type="button"
        disabled={cancelling}
        onClick={() => {
          setCancelledKey(key)
          void runtimeResearchCancel(key).catch(() => setCancelledKey(null))
        }}
      >
        {cancelling ? t('research.cancelRequested') : t('research.cancel')}
      </button>
    </div>
  )
}

function SourceList({ run }: { run: ResearchSummary }) {
  const { t } = useTranslation('home')
  if (run.sources.length === 0) return <p className="sai-research__muted">{t('research.noSources')}</p>
  return (
    <ul className="sai-research__sources">
      {run.sources.map((s, i) => (
        <li key={i}>
          {s.cite_id && <span className="sai-research__cite">[{s.cite_id}]</span>}{' '}
          <span>{s.title || s.host || s.url}</span>{' '}
          {s.acquisition_mode === 'CANDIDATE_RECALL' ? (
            // LIVING-004B.1: a recalled Candidate shows its own trust class, never "read in this run".
            <>
              <span className={`sai-research__state is-${(s.trust || 'UNKNOWN').toLowerCase()}`}>
                {t(`research.trust.${s.trust || 'UNKNOWN'}`)}
              </span>
              {s.candidate_status === 'CONFIRMED' && <span className="sai-research__muted"> · {t('research.confirmed')}</span>}
              <span className="sai-research__muted"> · {t('research.recalled')}</span>
            </>
          ) : (
            <span className={`sai-research__state is-${s.state.toLowerCase()}`}>{t(`research.source.${s.state}`)}</span>
          )}
          {s.failure_code && (
            <span className="sai-research__muted"> · {t(`research.failure.${s.failure_code}`, { defaultValue: t('research.failure.OTHER') })}</span>
          )}
          {s.acquisition_mode === 'CACHE_REINCLUSION' && (
            <span className="sai-research__muted"> · {t('research.reincluded', { at: (s.original_fetched_at || '').slice(0, 10) })}</span>
          )}
        </li>
      ))}
    </ul>
  )
}

/** What the source text says about each claim — never a verdict on truth. */
function ClaimList({ run }: { run: ResearchSummary }) {
  const { t } = useTranslation('home')
  if (!run.claims?.length) return null
  return (
    <>
      <p className="sai-research__muted">{t('research.claimsTitle')}</p>
      <ul className="sai-research__limits">
        {run.claims.map((c) => (
          <li key={c.claim}>
            {c.claim} — {t(`research.claim.${c.status}`)}{' '}
            {c.cite_ids.map((id) => <span key={id} className="sai-research__cite">[{id}]</span>)}
          </li>
        ))}
      </ul>
    </>
  )
}

function Limits({ run }: { run: ResearchSummary }) {
  const { t } = useTranslation('home')
  if (run.limitations.length === 0) return null
  return (
    <ul className="sai-research__limits">
      {run.limitations.map((l) => <li key={l}>{t(`research.limit.${l}`, { defaultValue: l })}</li>)}
    </ul>
  )
}

/** Under a research answer: what ran, what was read, what could not be, and why it stopped. */
export function ResearchCard({ run }: { run: ResearchSummary }) {
  const { t } = useTranslation('home')
  return (
    <details className="sai-research__card">
      <summary>
        {t('research.title')} · {t(`research.state.${run.state}`)}
        {run.stop_reason && run.stop_reason !== 'COMPLETED' && run.stop_reason !== run.state
          ? ` · ${t(`research.stop.${run.stop_reason}`)}`
          : ''}
      </summary>
      <SourceList run={run} />
      <ClaimList run={run} />
      <Limits run={run} />
      <p className="sai-research__muted">{t('research.textNotTruth')}</p>
    </details>
  )
}

function ResearchHistory({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation('home')
  const [runs, setRuns] = useState<ResearchSummary[] | null>(null)
  const [detail, setDetail] = useState<ResearchSummary | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    runtimeResearchList(20).then(setRuns).catch(() => setFailed(true))
  }, [])

  return (
    <div className="sai-research__history" role="dialog" aria-label={t('research.history')}>
      <header>
        <strong>{t('research.history')}</strong>
        <button type="button" onClick={onClose} aria-label={t('research.close')}>
          <X size={14} aria-hidden />
        </button>
      </header>
      {failed && <p className="sai-research__muted">{t('research.unavailable')}</p>}
      {runs && runs.length === 0 && <p className="sai-research__muted">{t('research.empty')}</p>}
      {detail ? (
        <div>
          <button type="button" className="sai-research__back" onClick={() => setDetail(null)}>← {t('research.back')}</button>
          <p className="sai-research__request">{detail.request}</p>
          <p className="sai-research__muted">
            {t(`research.state.${detail.state}`)} · {(detail.created_at || '').replace('T', ' ').slice(0, 16)}
            {detail.terminal_at ? ` → ${detail.terminal_at.replace('T', ' ').slice(11, 16)}` : ''}
            {detail.stop_reason && detail.stop_reason !== detail.state ? ` · ${t(`research.stop.${detail.stop_reason}`)}` : ''}
          </p>
          <SourceList run={detail} />
          <ClaimList run={detail} />
          <Limits run={detail} />
          <p className="sai-research__muted">{t('research.historyNotEvidence')}</p>
        </div>
      ) : (
        <ul className="sai-research__runs">
          {(runs ?? []).map((r) => (
            <li key={r.research_run_id}>
              <button type="button" onClick={() => void runtimeResearchRun(r.research_run_id).then(setDetail).catch(() => setFailed(true))}>
                <span>{r.request}</span>
                <span className="sai-research__muted">{t(`research.state.${r.state}`)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
