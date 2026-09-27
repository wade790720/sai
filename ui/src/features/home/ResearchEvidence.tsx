import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import {
  runtimeResearchClaimPreview,
  runtimeResearchClaimPropose,
  type ResearchClaim,
  type ResearchClaimPreview,
  type ResearchEvidence,
  type ResearchSummary,
} from '../../lib/runtimeApi'

/**
 * LIVING-004D — the claim-to-evidence view under a research answer.
 *
 * Every relation shown here is the model's reading (MODEL_DERIVED). A quote
 * that exists is not support, support is not independence, and none of it is
 * external verification. An evidence entry links to its current-run source;
 * a claim with no eligible current-run source shows no citation.
 * "Propose as Knowledge Candidate" opens a preview; only its Save button writes
 * (one CLAIM Knowledge Candidate, OQ-028), and confirming it later happens in the
 * Personal Universe.
 */

export const sourceAnchor = (runId: string, cite: string) => `rs-${runId}-${cite}`

export function ClaimEvidence({ run }: { run: ResearchSummary }) {
  const { t } = useTranslation('home')
  const [open, setOpen] = useState<number | null>(null)
  const [preview, setPreview] = useState<number | null>(null)
  if (!run.claims?.length) return null
  const cited = new Set(run.sources.map((s) => s.cite_id).filter(Boolean))
  return (
    <section className="sai-research__claims" aria-label={t('research.evidence.title')}>
      <p className="sai-research__muted">{t('research.evidence.title')} · {t('research.evidence.modelDerived')}</p>
      <ul>
        {run.claims.map((c, i) => (
          <li key={`${i}-${c.claim}`} className="sai-research__claim">
            <button
              type="button"
              className="sai-research__claim-head"
              aria-expanded={open === i}
              onClick={() => setOpen(open === i ? null : i)}
            >
              <span>{c.claim}</span>
              <span className={`sai-research__verdict is-${c.status.toLowerCase()}`}>{t(`research.claim.${c.status}`)}</span>
            </button>
            {open === i && <ClaimDetail run={run} claim={c} cited={cited} onPropose={() => setPreview(i)} />}
          </li>
        ))}
      </ul>
      {preview !== null && <ProposalPreview run={run} index={preview} onClose={() => setPreview(null)} />}
    </section>
  )
}

function ClaimDetail({ run, claim, cited, onPropose }: { run: ResearchSummary; claim: ResearchClaim; cited: Set<string | null | undefined>; onPropose: () => void }) {
  const { t } = useTranslation('home')
  const groups: [string, ResearchEvidence[] | undefined][] = [
    ['supporting', claim.supporting],
    ['challenging', claim.challenging],
    ['context', claim.context],
    ['unmatched', claim.unmatched],
  ]
  return (
    <div className="sai-research__claim-body">
      <p className="sai-research__muted">
        {t('research.evidence.independent', { n: claim.independent_sources ?? 0 })} · {t('research.evidence.notVerified')}
      </p>
      {groups.map(([k, list]) =>
        list && list.length ? (
          <div key={k}>
            <p className="sai-research__evidence-title">{t(`research.evidence.${k}`)}</p>
            <ul className="sai-research__evidence">
              {list.map((e, j) => (
                <EvidenceItem key={j} run={run} e={e} available={Boolean(e.cite_id && cited.has(e.cite_id))} />
              ))}
            </ul>
          </div>
        ) : null,
      )}
      {(claim.unresolved?.length ?? 0) > 0 && (
        <ul className="sai-research__limits">
          {claim.unresolved!.map((u) => <li key={u}>{t(`research.unresolved.${u}`, { defaultValue: u })}</li>)}
        </ul>
      )}
      {(claim.limitations?.length ?? 0) > 0 && (
        <ul className="sai-research__limits">
          {claim.limitations!.map((l) => <li key={l}>{t(`research.evidenceLimit.${l}`, { defaultValue: l })}</li>)}
        </ul>
      )}
      <button type="button" className="sai-research__propose" onClick={onPropose}>
        {t('research.proposal.button')}
      </button>
    </div>
  )
}

function EvidenceItem({ run, e, available }: { run: ResearchSummary; e: ResearchEvidence; available: boolean }) {
  const { t } = useTranslation('home')
  const go = () => {
    const el = document.getElementById(sourceAnchor(run.research_run_id, e.cite_id!))
    el?.focus()
    el?.scrollIntoView({ block: 'nearest' })
  }
  const meta = [
    t(`research.evidence.relation.${e.relation}`, { defaultValue: e.relation }),
    e.downgrade_reason ? t(`research.evidenceLimit.${e.downgrade_reason}`, { defaultValue: e.downgrade_reason }) : null,
    e.group ?? null,
    e.period?.length ? t('research.evidence.period', { p: e.period.join('–') }) : null,
    e.source_role && e.source_role !== 'UNKNOWN' ? t(`research.evidence.role.${e.source_role}`) : null,
  ].filter(Boolean)
  return (
    <li>
      {e.cite_id && available ? (
        <button type="button" className="sai-research__cite-link" onClick={go}>[{e.cite_id}]</button>
      ) : (
        <span className="sai-research__muted">{t('research.evidence.sourceUnavailable')}</span>
      )}{' '}
      <q>{e.quote}</q>
      {!e.quote_found && <span className="sai-research__muted"> · {t('research.evidence.quoteMissing')}</span>}
      <span className="sai-research__muted"> · {meta.join(' · ')}</span>
    </li>
  )
}

function ProposalPreview({ run, index, onClose }: { run: ResearchSummary; index: number; onClose: () => void }) {
  const { t } = useTranslation('home')
  const [p, setP] = useState<ResearchClaimPreview | null>(null)
  const [failed, setFailed] = useState(false)
  const [draft, setDraft] = useState<string | null>(null)
  const [saved, setSaved] = useState<'new' | 'existing' | null>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const opener = useRef<Element | null>(null)

  // The parent re-renders while the dialog is open (polling); onClose is a new
  // function each time. Keep it in a ref so the effect runs once per claim —
  // otherwise every re-render refetched and yanked focus out of the dialog.
  const close = useRef(onClose)
  useEffect(() => {
    close.current = onClose
  })
  useEffect(() => {
    opener.current = document.activeElement
    let alive = true
    runtimeResearchClaimPreview(run.research_run_id, index)
      .then((x) => alive && setP(x))
      .catch(() => alive && setFailed(true))
    dialog.current?.focus()
    const onKey = (ev: KeyboardEvent) => ev.key === 'Escape' && close.current()
    window.addEventListener('keydown', onKey)
    return () => {
      alive = false
      window.removeEventListener('keydown', onKey)
      ;(opener.current as HTMLElement | null)?.focus?.()
    }
  }, [run.research_run_id, index])

  const wording = () => (draft ?? '').trim() || undefined
  const update = () => {
    setSaved(null)
    runtimeResearchClaimPreview(run.research_run_id, index, wording()).then(setP).catch(() => setFailed(true))
  }
  // The only write: the person's click. Saving the same wording again returns the same Candidate.
  const save = () => {
    runtimeResearchClaimPropose(run.research_run_id, index, wording())
      .then((r) => setSaved(r.existing ? 'existing' : 'new'))
      .catch(() => setFailed(true))
  }
  const already = saved ?? (p?.proposed_candidate_id ? 'existing' : null)
  const origin = p?.provenance.origin
  // A portal: the conversation surface is transformed, which would trap a fixed dialog.
  return createPortal(
    <div className="sai-research__dialog" role="dialog" aria-modal="true" aria-labelledby="sai-proposal-title" tabIndex={-1} ref={dialog}>
      <header>
        <strong id="sai-proposal-title">{t('research.proposal.title')}</strong>
        <button type="button" onClick={onClose}>{t('research.close')}</button>
      </header>
      <p className="sai-research__muted">{t('research.proposal.readOnly')}</p>
      {failed && <p role="alert">{t('research.unavailable')}</p>}
      {!p && !failed && <p role="status">{t('research.proposal.loading')}</p>}
      {p && (
        <div aria-live="polite">
          <label className="sai-research__proposal-label">
            {t('research.proposal.wording')}
            <textarea value={draft ?? p.wording} onChange={(ev) => setDraft(ev.target.value)} rows={3} />
          </label>
          <button type="button" onClick={update}>{t('research.proposal.update')}</button>
          <ul className="sai-research__limits">
            <li>{t(`research.proposal.origin.${origin}`, { defaultValue: origin })}</li>
            {p.provenance.revised_from && <li>{t('research.proposal.lineage', { claim: p.provenance.revised_from.claim })}</li>}
            {p.edited && <li>{t('research.proposal.originalEvidence')}</li>}
            <li>{t('research.claim.' + p.status)}</li>
            <li>{t(p.edited ? 'research.proposal.countsOriginal' : 'research.proposal.counts', { s: p.supporting.length, c: p.challenging.length })}</li>
            <li>{t('research.proposal.confirmMeans')}</li>
            <li>{t('research.evidence.notVerified')}</li>
            {p.unresolved.map((u) => <li key={u}>{t(`research.unresolved.${u}`, { defaultValue: u })}</li>)}
            {p.limitations.map((l) => <li key={l}>{t(`research.evidenceLimit.${l}`, { defaultValue: l })}</li>)}
            {p.reasons.map((r) => <li key={r}><b>{t(`research.proposal.reason.${r}`, { defaultValue: r })}</b></li>)}
          </ul>
          {p.save_blocked && (
            <p role="note" className="sai-research__blocked">
              {t(`research.proposal.blocked.${p.save_blocked}`, { defaultValue: p.save_blocked })}
            </p>
          )}
          {already ? (
            <p role="status">{t(already === 'new' ? 'research.proposal.saved' : 'research.proposal.savedExisting')}</p>
          ) : (
            p.can_save && (
              <button type="button" className="sai-research__propose" onClick={save}>
                {t('research.proposal.save')}
              </button>
            )
          )}
        </div>
      )}
    </div>,
    document.body,
  )
}
