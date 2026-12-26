import { useEffect, useRef, useState } from 'react'
import { FlaskConical, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { IconButton } from '../../components/IconButton'
import { Link } from '../../components/Link'
import { Radio } from '../../components/Radio'
import { RowButton } from '../../components/RowButton'
import { Tooltip } from '../../components/Tooltip'
import {
  runtimeResearchCancel,
  runtimeResearchList,
  runtimeResearchRun,
  type Citation,
  type ResearchSummary,
} from '../../lib/runtimeApi'
import { ClaimEvidence } from './ResearchEvidence'
import { sourceAnchor } from './researchAnchor'
import { useResearch } from './useResearch'

/* LIVING-004B: Research is armed for the next send only (I3), and arming sends nothing. */

const TERMINAL = new Set(['COMPLETED', 'PARTIAL', 'CANCELLED', 'TIMED_OUT', 'FAILED'])
const HANDLED = new Set(['FRESH_FETCH', 'CACHE_REINCLUSION', 'SEARCH_DISCOVERY'])

/** `onOff` runs after research turns off: the mark is gone, so the focus needs a new place. */
export function ResearchChip({ disabled, onOff }: { disabled: boolean; onOff: () => void }) {
  const research = useResearch()
  const { t } = useTranslation('home')
  if (!research?.armed) return null
  return (
    <>
      <Tooltip label={t('research.switchHint')}>
        <Button variant="text" aria-pressed aria-label={t('research.markLabel')} disabled={disabled} onClick={() => { research.setArmed(false); onOff() }}>
          <FlaskConical size={14} strokeWidth={1.8} aria-hidden />
          <span>{t('research.mode')}</span>
          <X size={14} strokeWidth={1.8} aria-hidden />
        </Button>
      </Tooltip>
      {research.searchStatus?.available && <SearchChoice />}
    </>
  )
}

/* LIVING-004C: starting research is not permission to search the web, so the person picks per run. */
function SearchChoice() {
  const research = useResearch()
  const { t } = useTranslation('home')
  if (!research?.searchStatus) return null
  const st = research.searchStatus
  const web = research.searchChoice === 'web'
  const unit = t(`research.search.unit.${st.budget_unit}`, { defaultValue: st.budget_unit })
  return (
    <div className="sai-research__search" role="radiogroup" aria-label={t('research.search.choiceLabel')}>
      {(['existing', 'web'] as const).map((c) => (
        <label key={c} className="sai-research__search-option">
          <Radio name="sai-research-search" checked={research.searchChoice === c} onChange={() => research.setSearchChoice(c)} />
          <span>{t(`research.search.${c}`)}</span>
        </label>
      ))}
      {web && (
        <ul className="sai-research__consent" aria-live="polite">
          <li>{t('research.search.consent.provider', { provider: t(`research.search.providerName.${st.provider}`, { defaultValue: st.provider }) })}</li>
          <li>{t('research.search.consent.scope')}</li>
          <li>{t('research.search.consent.leaves')}</li>
          <li>{t('research.search.consent.never')}</li>
          {st.provider === 'tavily' && <li>{t('research.search.consent.retentionTavily')}</li>}
          <li>{t('research.search.consent.max', { n: st.max_searches_per_run,
            cost: +(st.max_searches_per_run * st.cost_per_search).toFixed(3), unit })}</li>
          <li>{t('research.search.consent.duration')}</li>
        </ul>
      )}
    </div>
  )
}

/** Live state of the send in flight, only when that send IS a research run. */
export function ResearchLive() {
  const research = useResearch()
  const { t } = useTranslation('home')
  const key = research?.activeKey ?? null
  const [run, setRun] = useState<ResearchSummary | null>(null)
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
  const handled = run.sources.filter((s) => HANDLED.has(s.acquisition_mode ?? '')).length
  const total = run.planned_sources ?? 0
  return (
    <div className="sai-research__live" role="status">
      <span>
        {t('research.active')} · {t(`research.state.${run.state}`)}
        {total > 0 && ` · ${t('research.progress', { done: Math.min(handled, total), total })}`}
      </span>
      <Button
        disabled={cancelling}
        onClick={() => {
          setCancelledKey(key)
          void runtimeResearchCancel(key).catch(() => setCancelledKey(null))
        }}
      >
        {cancelling ? t('research.cancelRequested') : t('research.cancel')}
      </Button>
    </div>
  )
}

const NEEDS_LOOK = new Set(['FAILED', 'UNSUPPORTED', 'UNVERIFIED_LEGACY'])

function answerCiteNumber(citeId: string | undefined, citations: readonly Citation[] | undefined): string | null {
  if (!citeId || !citations) return null
  const hit = citations.find((c) => c.cite_id && c.cite_id.toUpperCase() === citeId.toUpperCase())
  const n = hit ? String(hit.display_id || hit.id || '') : ''
  return n || null
}

function SourceList({ run, citations }: { run: ResearchSummary; citations?: readonly Citation[] }) {
  const { t } = useTranslation('home')
  if (run.sources.length === 0) return <p className="sai-research__muted">{t('research.noSources')}</p>
  return (
    <ul className="sai-research__sources">
      {run.sources.map((s, i) => {
        const n = citations ? answerCiteNumber(s.cite_id, citations) : s.cite_id
        return (
          <li key={i} id={s.cite_id ? sourceAnchor(run.research_run_id, s.cite_id) : undefined} tabIndex={s.cite_id ? -1 : undefined}>
            {n && <span className="sai-research__cite">[{n}]</span>}{' '}
            <span>{s.title || s.host || s.url}</span>{' '}
            {s.acquisition_mode === 'SEARCH_DISCOVERY' && (
              <span className="sai-research__muted">{t('research.search.found')} · </span>
            )}
            {s.acquisition_mode === 'CANDIDATE_RECALL' ? (
              // LIVING-004B.1: a recalled Candidate shows its own trust class, never "read in this run".
              <>
                <Badge tone={NEEDS_LOOK.has(s.trust || '') ? 'warning' : 'neutral'}>{t(`research.trust.${s.trust || 'UNKNOWN'}`)}</Badge>
                {s.candidate_status === 'CONFIRMED' && <span className="sai-research__muted"> · {t('research.confirmed')}</span>}
                <span className="sai-research__muted"> · {t('research.recalled')}</span>
              </>
            ) : (
              <Badge tone={NEEDS_LOOK.has(s.state) ? 'warning' : 'neutral'}>{t(`research.source.${s.state}`)}</Badge>
            )}
            {s.failure_code && (
              <span className="sai-research__muted"> · {t(`research.failure.${s.failure_code}`, { defaultValue: t('research.failure.OTHER') })}</span>
            )}
            {s.acquisition_mode === 'CACHE_REINCLUSION' && (
              <span className="sai-research__muted"> · {t('research.reincluded', { at: (s.original_fetched_at || '').slice(0, 10) })}</span>
            )}
          </li>
        )
      })}
    </ul>
  )
}

function SearchAudit({ run }: { run: ResearchSummary }) {
  const { t } = useTranslation('home')
  const s = run.search
  if (!s?.requested) return null
  if (s.refused && !s.calls) {
    return <p className="sai-research__muted">{t(`research.search.refused.${s.refused}`, { defaultValue: t('research.search.refused.OTHER') })}</p>
  }
  return (
    <>
      <p className="sai-research__muted">
        {t('research.search.summary', { n: s.calls, cost: +(s.cost || 0).toFixed(3),
          unit: t(`research.search.unit.${s.unit ?? 'credits'}`, { defaultValue: s.unit ?? '' }) })}
        {s.refused_queries > 0 && ` · ${t('research.search.blocked', { n: s.refused_queries })}`}
        {s.unfetched_leads > 0 && ` · ${t('research.search.unfetched', { n: s.unfetched_leads })}`}
      </p>
      <ul className="sai-research__limits">
        {s.queries.map((q, i) => (
          <li key={i}>
            <span className="sai-research__cite">{q.query}</span>{' '}
            <span className="sai-research__muted">
              · {t(`research.search.status.${q.status}`, { defaultValue: q.status })}
              {q.sources > 0 && ` · ${t('research.search.sources', { n: q.sources })}`}
            </span>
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

export function ResearchCard({ run, citations }: { run: ResearchSummary; citations?: readonly Citation[] }) {
  const { t } = useTranslation('home')
  return (
    <details className="sai-research__card">
      <summary>
        {t('research.title')} · {t(`research.state.${run.state}`)}
        {run.stop_reason && run.stop_reason !== 'COMPLETED' && run.stop_reason !== run.state
          ? ` · ${t(`research.stop.${run.stop_reason}`)}`
          : ''}
      </summary>
      <SourceList run={run} citations={citations} />
      <SearchAudit run={run} />
      <ClaimEvidence run={run} citations={citations} />
      <Limits run={run} />
      <p className="sai-research__muted">{t('research.textNotTruth')}</p>
    </details>
  )
}

/** Opens with the focus on its close button; Escape closes it. `onClose` puts the focus back where the panel was opened. */
export function ResearchHistory({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation('home')
  const [runs, setRuns] = useState<ResearchSummary[] | null>(null)
  const [detail, setDetail] = useState<ResearchSummary | null>(null)
  const [failed, setFailed] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  // Only the last pick may fill the detail: an earlier, slower answer must not replace it.
  const picked = useRef<string | null>(null)
  const open = (id: string) => {
    picked.current = id
    setFailed(false)
    void runtimeResearchRun(id).then(
      (run) => { if (picked.current === id) setDetail(run) },
      () => { if (picked.current === id) setFailed(true) },
    )
  }

  useEffect(() => {
    runtimeResearchList(20).then(setRuns).catch(() => setFailed(true))
  }, [])
  useEffect(() => panel.current?.querySelector<HTMLElement>('button')?.focus(), [])

  return (
    <div role="presentation" className="contents" onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onClose() } }}>
      <div ref={panel} className="sai-research__history" role="dialog" aria-label={t('research.history')}>
        <header>
          <strong>{t('research.history')}</strong>
          <IconButton label={t('research.close')} onClick={onClose}>
            <X size={14} aria-hidden />
          </IconButton>
        </header>
        {failed && <p className="sai-research__muted">{t('research.unavailable')}</p>}
        {runs && runs.length === 0 && <p className="sai-research__muted">{t('research.empty')}</p>}
        {detail ? (
          <div>
            <Link onClick={() => { picked.current = null; setDetail(null) }}>← {t('research.back')}</Link>
            <p className="sai-research__request">{detail.request}</p>
            <p className="sai-research__muted">
              {t(`research.state.${detail.state}`)} · {(detail.created_at || '').replace('T', ' ').slice(0, 16)}
              {detail.terminal_at ? ` → ${detail.terminal_at.replace('T', ' ').slice(11, 16)}` : ''}
              {detail.stop_reason && detail.stop_reason !== detail.state ? ` · ${t(`research.stop.${detail.stop_reason}`)}` : ''}
            </p>
            <SourceList run={detail} />
            <SearchAudit run={{ ...detail, search: summarizeSearch(detail) }} />
            <ClaimEvidence run={detail} />
            <Limits run={detail} />
            <p className="sai-research__muted">{t('research.historyNotEvidence')}</p>
          </div>
        ) : (
          <ul className="sai-research__runs">
            {(runs ?? []).map((r) => (
              <li key={r.research_run_id}>
                <RowButton className="sai-research__run" onClick={() => open(r.research_run_id)}>
                  <span>{r.request}</span>
                  <span className="sai-research__muted">{t(`research.state.${r.state}`)}</span>
                </RowButton>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

function summarizeSearch(run: ResearchSummary): ResearchSummary['search'] {
  const raw = (run as unknown as { search?: Record<string, unknown> }).search
  if (!raw || 'queries' in raw) return run.search
  const audit = (raw.audit as { query: string | null; origin: string | null; status: string;
    billing_outcome: string | null; source_refs?: unknown[] }[] | undefined) ?? []
  return {
    requested: Boolean(raw.requested), refused: (raw.refused as string | null) ?? null,
    provider: null, max_searches: null, calls: Number(raw.calls ?? 0), cost: Number(raw.cost ?? 0),
    unit: (raw.unit as string | null) ?? null,
    unfetched_leads: Number(raw.unfetched_leads ?? 0),
    queries: audit.filter((r) => r.query).map((r) => ({ query: r.query as string, origin: r.origin, status: r.status,
      billing_outcome: r.billing_outcome, sources: (r.source_refs ?? []).length })),
    refused_queries: audit.filter((r) => r.status === 'REFUSED').length,
  }
}
