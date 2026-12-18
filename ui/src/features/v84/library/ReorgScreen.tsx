import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import {
  RuntimeHttpError, runtimeLibraryAcceptAll, runtimeLibraryAskAgain, runtimeLibraryDecide, runtimeLibraryGrant,
  runtimeLibraryJob, runtimeLibraryJobCancel, runtimeLibraryJobs, runtimeLibraryGrantRevoke, runtimeLibraryJobStart,
  runtimeLibraryProposals, runtimeLibraryReorgPreview, type ReorgPreview,
} from '../../../lib/runtimeApi'
import {
  batchProgress, jobActive, jobReasonKey, needsSettings, proposalChanges, providerErrorKey, sourcesWithoutSuggestion,
  type LibraryJob, type LibraryProposal,
} from '../../sai-home/knowledge/library/model'
import type { LibraryContext } from './LibraryScreens'
import { engineName, modelName, providerName } from '../../../lib/engineName'

export function ReorgScreen({ ctx }: { ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib } = ctx
  const { setProposals, refresh } = lib
  const [preview, setPreview] = useState<ReorgPreview | null>(null)
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<'failed' | 'none' | 'consent' | 'changed' | 'nomodel' | null>(null)
  const [job, setJob] = useState<LibraryJob | null>(null)
  const [joined, setJoined] = useState(false)
  const [blocked, setBlocked] = useState<Record<string, string>>({})
  const [decided, setDecided] = useState<{ p: LibraryProposal; v: 'accept' | 'reject' }[]>([])
  const proposals = lib.proposals

  const fetchPreview = useCallback(
    () =>
      runtimeLibraryReorgPreview()
        .then((next) => {
          setPreview(next)
          if (!next.provider && next.count > 0) setNote('nomodel')
        })
        .catch(() => {
          setPreview(null)
          setNote('failed')
        }),
    [],
  )
  const loadPreview = useCallback(async () => {
    setConsent(false)
    await fetchPreview()
  }, [fetchPreview])
  useEffect(() => { void fetchPreview() }, [fetchPreview])
  useEffect(() => {
    let gone = false
    runtimeLibraryJobs()
      .then((jobs) => {
        const last = jobs.find((j) => j.v === 2)
        if (!gone && last && (jobActive(last) || sourcesWithoutSuggestion(last).length > 0)) setJob(last)
      })
      .catch(() => undefined)
    return () => { gone = true }
  }, [])
  const finished = job ? batchProgress(job).done : 0
  const jobId = job?.id
  useEffect(() => {
    if (!jobId || finished === 0) return
    runtimeLibraryProposals().then(setProposals).catch(() => undefined)
  }, [jobId, finished, setProposals])
  useEffect(() => {
    if (!job || !jobActive(job)) return
    const id = window.setTimeout(() => {
      runtimeLibraryJob(job.id).then(async (next) => {
        setJob(next)
        if (jobActive(next)) return
        const rows = await runtimeLibraryProposals()
        setProposals(rows)
        setBlocked({})
        if (rows.length === 0 && next.state === 'SUCCEEDED') setNote('none')
        await loadPreview()
      }).catch(() => setNote('failed'))
    }, 800)
    return () => window.clearTimeout(id)
  }, [job, setProposals, loadPreview])

  const reorganize = async () => {
    if (!consent || !preview) { setNote('consent'); return }
    setBusy(true); setNote(null); setJoined(false)
    try {
      const grant = await runtimeLibraryGrant(preview)
      const started = await runtimeLibraryJobStart(grant.id)
      const join = started.grant_id !== grant.id
      setJoined(join)
      setJob(started)
      if (join) await runtimeLibraryGrantRevoke(grant.id).catch((err) => console.warn('organise: revoking the unused grant failed', err))
    } catch (err) {
      if (err instanceof RuntimeHttpError && err.code === 'consent_mismatch') { setNote('changed'); await loadPreview() } else setNote('failed')
    } finally { setBusy(false) }
  }
  const askAgain = async (id: string) => {
    try { await runtimeLibraryAskAgain(id); await loadPreview() } catch { setNote('failed') }
  }
  const cancel = async () => {
    if (!job) return
    try { setJob(await runtimeLibraryJobCancel(job.id)) } catch { setNote('failed') }
  }
  const decide = async (p: LibraryProposal, v: 'accept' | 'reject') => {
    try {
      await runtimeLibraryDecide(p.id, v)
      setProposals((prev) => prev.filter((x) => x.id !== p.id))
      setDecided((list) => [...list, { p, v }])
      if (v === 'accept') refresh()
    } catch (err) {
      const why = err instanceof RuntimeHttpError && err.code === 'region_full' ? err.code : 'stale'
      setBlocked((prev) => ({ ...prev, [p.id]: why }))
    }
  }
  const acceptAll = async () => {
    setBusy(true)
    try {
      const result = await runtimeLibraryAcceptAll()
      const left: Record<string, string> = { ...(result.over_cap ?? {}) }
      for (const id of result.stale) left[id] = 'stale'
      setBlocked(left)
      setDecided((list) => [...list, ...proposals.filter((x) => !(x.id in left)).map((p) => ({ p, v: 'accept' as const }))])
      setProposals((prev) => prev.filter((x) => x.id in left))
      refresh()
    } catch { setNote('failed') } finally { setBusy(false) }
  }

  const engine = preview?.provider
    ? preview.chain?.length ? t('library.reorgChain', { provider: providerName(preview.provider), chain: preview.chain.map(modelName).filter(Boolean).join(' → ') })
      : engineName(preview.provider, preview.model)
    : ''
  const disclosure = preview && preview.provider && preview.count > 0 ? t('library.reorgDisclosure', { count: preview.count, provider: engine }) : null
  const plan = preview && preview.provider && preview.count > 0
    ? t('library.reorgPlan', { batches: preview.batches, size: preview.batch_size, calls: preview.max_calls, retries: preview.retries_per_batch })
    : null
  const active = jobActive(job)
  const progress = job ? batchProgress(job) : null
  const without = job && !active ? sourcesWithoutSuggestion(job) : []
  const excluded = preview?.excluded_ids ?? []
  const held = preview?.held ?? []
  const waits = job !== null && held.some((h) => h.job_id === job.id)
  const start = (
    <div className="lconsent" data-testid="v85-reorg-consent">
      <small>{t('library.consentLeaves')}</small>
      <h4>{t('library.rp.askTitle')}</h4>
      {preview === null && note !== 'failed' && <p>{t('library.rp.checking')}</p>}
      {preview && preview.count === 0 && <p>{t('library.reorgNone')}</p>}
      {disclosure && <p data-testid="v85-reorg-disclosure" data-provider={preview?.provider ?? ''} data-count={preview?.count ?? 0}>{disclosure}</p>}
      {plan && <p data-testid="v85-reorg-plan" data-max-calls={preview?.max_calls ?? 0}>{plan}{preview?.naming_calls ? ` ${t('library.reorgNaming')}` : ''}</p>}
      {plan && held.length > 0 && (
        <div data-testid="v85-reorg-held" data-count={held.length}>
          <p>{t('library.reorgHeld', { count: held.length })}</p>
          <ul>
            {held.map(({ source_id, job_id, job_state }) => (
              <li key={source_id} data-source-id={source_id} data-job-id={job_id}>{lib.source(source_id)?.title ?? source_id}：{t('library.reorgHeldBy', { job: job_id, state: t(`library.job.state.${job_state}`) })}</li>
            ))}
          </ul>
          {held.some((h) => !jobActive({ state: h.job_state })) && <p>{t('library.reorgHeldLater')}</p>}
        </div>
      )}
      {plan && (preview?.resend_batches ?? 0) > 0 && <p data-testid="v85-reorg-resend" data-count={preview?.resend_batches}>{t('library.reorgResend', { count: preview?.resend_batches })}</p>}
      <label className="tg"><Checkbox data-testid="v85-reorg-agree" checked={consent} disabled={!preview?.provider || !preview.count}
        onChange={(on) => { setConsent(on); setNote(null) }} /> {t('library.reorgConsent')}</label>
      {preview && preview.count > 0 && !active && <p className="why">{t('library.job.grantNote', { calls: preview.max_calls })}</p>}
      <div className="opts">
        <Button variant="primary" data-testid="v85-reorg-go" disabled={busy || active || !consent || !preview?.provider || !preview.count}
          onClick={() => void reorganize()}>{busy ? t('library.reorgRunning') : without.length && !waits ? t('library.job.rest') : t('library.reorgStart')}</Button>
      </div>
    </div>
  )

  return (
    <div data-testid="v85-lib-reorg">
      <div className="dateline">{t('library.paneLibrary')} · {t('library.crumb.reorg')}</div>
      <h1 className="greet">{t('library.rp.title')}</h1>
      <p className="sub">{proposals.length ? t('library.rp.subPending') : decided.length ? t('library.rp.subDecided') : t('library.rp.subNone')}</p>
      {job && progress && (
        <div className="ljob" data-n="ljob" data-testid="v85-reorg-job" data-state={job.state} data-reason={job.reason ?? ''}
          data-done={progress.done} data-total={progress.total}>
          <span className="lphase"><span className={`ph ${active ? 'run' : 'done'}`}><i />{t('library.job.progress', progress)}</span></span>
          <em>{t(`library.job.state.${job.state}`)}</em>
          {joined && active && <span data-testid="v85-reorg-joined">{t('library.job.joined')}</span>}
        </div>
      )}
      {job && !active && job.state !== 'SUCCEEDED' && (
        <p className={job.state === 'CANCELLED' ? 'why' : 'lerr'} data-testid="v85-reorg-job-reason">{t(`library.job.reason.${jobReasonKey(job.reason)}`)}</p>
      )}
      {without.length > 0 && (
        <div className="lerr" data-testid="v85-reorg-without">
          <p>{t(waits ? 'library.job.withoutHeld' : 'library.job.without', { count: without.length })}</p>
          <ul>
            {without.map(({ id, reason, code }) => (
              <li key={id} data-source-id={id} data-reason={reason} data-code={code ?? ''}>{lib.source(id)?.title ?? id}：{reason === 'provider_error'
                ? t('library.job.why.provider_error', { detail: t(`library.job.errorCode.${providerErrorKey(code)}`), code: code || '—' })
                : t(`library.job.why.${reason}`, { defaultValue: t('library.job.why.other') })}</li>
            ))}
          </ul>
          {without.some((w) => needsSettings(w.code)) && <p data-testid="v85-reorg-settings-hint">{t('library.job.settingsHint')}</p>}
        </div>
      )}
      {active && <div className="opts opts--before"><Button onClick={() => void cancel()}>{t('library.job.cancel')}</Button></div>}
      {job?.state === 'SUCCEEDED' && (job.result?.counts?.region_full ?? 0) > 0 && (
        <p className="lerr">{t('library.reorgOverLimit', { count: job.result?.counts?.region_full })}</p>
      )}
      {job && disclosure && <details className="lsent2"><summary>{t('library.rp.sent')}</summary><p>{disclosure} {plan}</p></details>}
      {note === 'failed' && <p className="lerr" role="alert">{t('library.reorgFailed')}</p>}
      {note === 'consent' && <p className="lerr" role="alert">{t('library.reorgConsentNeeded')}</p>}
      {note === 'changed' && <p className="lerr" role="alert">{t('library.reorgChanged')}</p>}
      {note === 'nomodel' && <p className="lerr" role="alert">{t('library.reorgNoModel')}</p>}
      {note === 'none' && <p className="why">{t('library.reorgNone')}</p>}
      {proposals.length === 0 || without.length > 0
        ? start
        : <details className="lsent2"><summary>{t('library.rp.again')}</summary>{start}</details>}
      {excluded.length > 0 && (
        <details className="lsent2" data-testid="v85-reorg-excluded">
          <summary>{t('library.rp.excluded', { count: excluded.length })}</summary>
          <ul>
            {excluded.map((id) => (
              <li key={id} data-source-id={id}>{lib.source(id)?.title ?? id}{' '}
                <Button variant="text" data-testid="v85-reorg-ask-again" disabled={active}
                  onClick={() => void askAgain(id)}>{t('library.rp.askAgain')}</Button></li>
            ))}
          </ul>
        </details>
      )}
      {(proposals.length > 0 || decided.length > 0) && <h3 className="sh">{t('library.rp.heading', { count: proposals.length })}</h3>}
      {proposals.map((p) => <PendingProposal key={p.id} p={p} blocked={blocked[p.id]} onDecide={(v) => void decide(p, v)} />)}
      {decided.map(({ p, v }) => <DecidedProposal key={p.id} p={p} done={v} />)}
      {proposals.length > 1 && <div className="opts opts--after"><Button data-testid="v85-reorg-accept-all" disabled={busy} onClick={() => void acceptAll()}>{t('library.reorgAcceptAll')}</Button></div>}
    </div>
  )
}

function ProposalBody({ p, blocked }: { p: LibraryProposal; blocked?: string }) {
  const { t } = useTranslation('saiShell')
  const changes = proposalChanges(p)
  return (
    <div className="pt">
      <b>{changes.title ? t('library.rp.renamed', { from: p.from.title, to: p.to.title }) : p.from.title}</b>
      <p className="pmv" data-testid="v85-proposal-target">
        {changes.region
          ? <><span>{p.from.region_name ?? t('library.rp.unplaced')}</span><i>→</i><span className="to">{p.to.new_region ? t('library.rp.newRegion', { name: p.to.new_region }) : p.to.region_name}</span></>
          : !p.to.region_id && <span>{t('library.rp.noFit')}</span>}
      </p>
      {p.reason && <small>{t('library.reorgReason', { reason: p.reason })}</small>}
      {blocked && <p className="lerr" data-testid="v85-proposal-blocked" data-reason={blocked}>{t(blocked === 'stale' ? 'library.reorgStale' : `library.noCode.${blocked}`)}</p>}
    </div>
  )
}

function PendingProposal({ p, blocked, onDecide }: { p: LibraryProposal; blocked?: string; onDecide: (v: 'accept' | 'reject') => void }) {
  const { t } = useTranslation('saiShell')
  return (
    <div className="prop" data-testid="v85-proposal" data-proposal-id={p.id}>
      <ProposalBody p={p} blocked={blocked} />
      <div className="opts">
        <Button variant="primary" data-testid="v85-proposal-accept" disabled={Boolean(blocked)} onClick={() => onDecide('accept')}>{t('library.reorgAccept')}</Button>
        <Button variant="text" data-testid="v85-proposal-skip" onClick={() => onDecide('reject')}>{t('library.reorgSkip')}</Button>
      </div>
    </div>
  )
}

function DecidedProposal({ p, done }: { p: LibraryProposal; done: 'accept' | 'reject' }) {
  const { t } = useTranslation('saiShell')
  return (
    <div className="prop done" data-testid="v85-proposal" data-proposal-id={p.id}>
      <ProposalBody p={p} />
      <Badge dot tone={done === 'accept' ? 'accent' : 'neutral'}>{done === 'accept' ? t('library.rp.accepted') : t('library.rp.skipped')}</Badge>
    </div>
  )
}
