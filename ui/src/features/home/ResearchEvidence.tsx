import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Link } from '../../components/Link'
import { RowButton } from '../../components/RowButton'
import { Textarea } from '../../components/Textarea'
import { sourceAnchor } from './researchAnchor'
import {
  runtimeResearchClaimPreview,
  runtimeResearchClaimPropose,
  type ResearchClaim,
  type ResearchClaimPreview,
  type ResearchEvidence,
  type Citation,
  type ResearchSummary,
} from '../../lib/runtimeApi'

/*
 * LIVING-004D: every relation shown here is the model's reading (MODEL_DERIVED). A quote
 * that exists is not support, support is not independence, and none of it is external
 * verification. Only the preview's Save writes (one CLAIM Knowledge Candidate, OQ-028);
 * confirming it happens in the Personal Universe.
 */

const CHALLENGED = new Set(['CONTESTED', 'TEXTUALLY_CHALLENGED', 'QUOTE_MISMATCH'])

export function ClaimEvidence({ run, citations }: { run: ResearchSummary; citations?: readonly Citation[] }) {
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
            <RowButton className="sai-research__claim-head" aria-expanded={open === i} onClick={() => setOpen(open === i ? null : i)}>
              <span>{c.claim}</span>
              <Badge tone={CHALLENGED.has(c.status) ? 'warning' : 'neutral'}>{t(`research.claim.${c.status}`)}</Badge>
            </RowButton>
            {open === i && <ClaimDetail run={run} claim={c} cited={cited} citations={citations} onPropose={() => setPreview(i)} />}
          </li>
        ))}
      </ul>
      {preview !== null && <ProposalPreview run={run} index={preview} onClose={() => setPreview(null)} />}
    </section>
  )
}

function ClaimDetail({ run, claim, cited, citations, onPropose }: { run: ResearchSummary; claim: ResearchClaim; cited: Set<string | null | undefined>; citations?: readonly Citation[]; onPropose: () => void }) {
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
                <EvidenceItem key={j} run={run} e={e} available={Boolean(e.cite_id && cited.has(e.cite_id))} citations={citations} />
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
      <Button className="sai-research__propose" onClick={onPropose}>
        {t('research.proposal.button')}
      </Button>
    </div>
  )
}

function EvidenceItem({ run, e, available, citations }: { run: ResearchSummary; e: ResearchEvidence; available: boolean; citations?: readonly Citation[] }) {
  const { t } = useTranslation('home')
  const go = () => {
    const el = document.getElementById(sourceAnchor(run.research_run_id, e.cite_id!))
    el?.focus()
    el?.scrollIntoView({ block: 'nearest' })
  }
  const cited = citations?.find((c) => c.cite_id && e.cite_id && c.cite_id.toUpperCase() === e.cite_id.toUpperCase())
  const mark = citations ? (cited ? String(cited.display_id || cited.id || '') : '') : (e.cite_id || '')
  const meta = [
    t(`research.evidence.relation.${e.relation}`, { defaultValue: e.relation }),
    e.downgrade_reason ? t(`research.evidenceLimit.${e.downgrade_reason}`, { defaultValue: e.downgrade_reason }) : null,
    e.group ?? null,
    e.period?.length ? t('research.evidence.period', { p: e.period.join('–') }) : null,
    e.source_role && e.source_role !== 'UNKNOWN' ? t(`research.evidence.role.${e.source_role}`) : null,
  ].filter(Boolean)
  return (
    <li>
      {e.cite_id && available && mark ? (
        <Link className="sai-research__cite-link" onClick={go}>[{mark}]</Link>
      ) : e.cite_id && available ? (
        <Link className="sai-research__cite-link" onClick={go}>↗</Link>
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
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let alive = true
    runtimeResearchClaimPreview(run.research_run_id, index)
      .then((x) => alive && setP(x))
      .catch(() => alive && setFailed(true))
    return () => {
      alive = false
    }
  }, [run.research_run_id, index])

  const wording = () => (draft ?? '').trim() || undefined
  const update = () => {
    setSaved(null)
    setFailed(false)
    runtimeResearchClaimPreview(run.research_run_id, index, wording()).then(setP).catch(() => setFailed(true))
  }
  const save = () => {
    setFailed(false)
    setSaving(true)
    runtimeResearchClaimPropose(run.research_run_id, index, wording())
      .then((r) => setSaved(r.existing ? 'existing' : 'new'))
      .catch(() => setFailed(true))
      .finally(() => setSaving(false))
  }
  const already = saved ?? (p?.proposed_candidate_id ? 'existing' : null)
  const origin = p?.provenance.origin
  return (
    <Dialog open onClose={onClose} title={t('research.proposal.title')} closeLabel={t('research.close')}>
      <div className="sai-research__dialog">
      <p className="sai-research__muted">{t('research.proposal.readOnly')}</p>
      {failed && <p role="alert">{t('research.unavailable')}</p>}
      {!p && !failed && <p role="status">{t('research.proposal.loading')}</p>}
      {p && (
        <div aria-live="polite">
          <label className="sai-research__proposal-label">
            {t('research.proposal.wording')}
            <Textarea value={draft ?? p.wording} onChange={(ev) => setDraft(ev.target.value)} rows={3} />
          </label>
          <Button onClick={update}>{t('research.proposal.update')}</Button>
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
              <Button variant="primary" className="sai-research__propose" disabled={saving} onClick={save}>
                {t('research.proposal.save')}
              </Button>
            )
          )}
        </div>
      )}
      </div>
    </Dialog>
  )
}
