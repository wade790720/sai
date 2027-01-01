import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Input } from '../../../components/Input'
import {
  RuntimeHttpError, runtimeLibraryAskAgain, runtimeLibraryGrant,
  runtimeLibraryJob, runtimeLibraryJobCancel, runtimeLibraryJobRetry, runtimeLibraryJobs, runtimeLibraryGrantRevoke, runtimeLibraryJobStart,
  runtimeLibraryProposals, runtimeLibraryReorgPreview, type ReorgPreview,
} from '../../../lib/runtimeApi'
import {
  JOB_WAITS, batchProgress, jobActive, jobReasonKey, needsSettings, providerErrorKey, sourcesWithoutSuggestion, waitingForFile, type LibraryJob,
} from '../../sai-home/knowledge/library/model'
import type { LibraryContext } from './LibraryScreens'
import { engineName, modelName, providerName, whereTo } from '../../../lib/engineName'
import { StandingPaused } from './Standing'
import { useJobPoll } from './useJobPoll'
import { useStanding } from './useStanding'

export function ReorgScreen({ ctx }: { ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib } = ctx
  const { setProposals, refresh } = lib
  const [preview, setPreview] = useState<ReorgPreview | null>(null)
  const [consent, setConsent] = useState(false)
  const [calls, setCalls] = useState('')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<'failed' | 'consent' | 'changed' | 'nomodel' | 'held' | 'elsewhere' | null>(null)
  const [job, setJob] = useState<LibraryJob | null>(null)
  const [joined, setJoined] = useState(false)
  const standing = useStanding()
  // Set when the runtime said the grant does not cover this run, before this screen read why.
  const [uncovered, setUncovered] = useState(false)
  // The standing grant covers active sources only, and only a run to the provider it names.
  const coverable = Boolean(standing?.on && preview?.provider && standing.provider === preview.provider
    && !lib.sources?.some((s) => !s.active && preview.source_ids.includes(s.id)))
  // What the screen read now says so too, and it is read again when that changes.
  if (uncovered && !coverable) setUncovered(false)
  const covered = coverable && !uncovered
  const agreed = consent || covered

  const fetchPreview = useCallback(
    () =>
      runtimeLibraryReorgPreview()
        .then((next) => {
          setPreview(next)
          setCalls(String(next.max_calls))
          if (!next.provider && next.count > 0 && !next.saved_job) setNote('nomodel')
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
  // A press can give a job that waits for a model another service, so the consent starts again when the wait begins or ends.
  const waitsForModel = job?.state === 'PENDING' && job.reason === 'waits_for_model'
  const [readFor, setReadFor] = useState(waitsForModel)
  if (readFor !== waitsForModel) { setReadFor(waitsForModel); setConsent(false) }
  useEffect(() => { void fetchPreview() }, [fetchPreview, waitsForModel])
  const finished = job ? batchProgress(job).done : 0
  const jobId = job?.id
  useEffect(() => {
    if (!jobId || finished === 0) return
    runtimeLibraryProposals().then(setProposals).catch(() => undefined)
  }, [jobId, finished, setProposals])
  useJobPoll(job, runtimeLibraryJob, {
    every: 800, running: jobActive, setJob,
    onDone: () => {
      runtimeLibraryProposals().then((rows) => {
        setProposals(rows)
        refresh()
        return loadPreview()
      }).catch(() => setNote('failed'))
    },
    onStop: (gone) => { if (gone) void loadPreview(); else setNote('failed') },
  })

  const reorganize = async () => {
    if (!agreed || !preview) { setNote('consent'); return }
    setBusy(true); setNote(null); setJoined(false)
    try {
      const grant = await runtimeLibraryGrant(preview, covered ? preview.max_calls : Number(calls), covered)
      const started = await runtimeLibraryJobStart(grant.id)
      const join = started.grant_id !== grant.id
      setJoined(join)
      setJob(started)
      if (join) await runtimeLibraryGrantRevoke(grant.id).catch((err) => console.warn('organise: revoking the unused grant failed', err))
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code : null
      if (code === 'standing_uncovered' || code === 'standing_off') setUncovered(true)
      else if (code === 'consent_mismatch') { setNote('changed'); await loadPreview() }
      else if (code === 'sources_busy') await loadPreview()
      else setNote('failed')
      if (covered) window.dispatchEvent(new Event('sai:library'))
    } finally { setBusy(false) }
  }
  const askAgain = async (id: string) => {
    try { await runtimeLibraryAskAgain(id); await loadPreview() } catch { setNote('failed') }
  }
  const cancel = async () => {
    if (!job) return
    try { setJob(await runtimeLibraryJobCancel(job.id)) } catch { setNote('failed') }
  }
  const retry = async (id: string, askedTimes?: number) => {
    setBusy(true); setNote(null); setJoined(false)
    try { setJob(await runtimeLibraryJobRetry(id, askedTimes)) } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code : null
      // Another window already retried this job: it runs, or it ended.
      const elsewhere = code === 'not_retryable'
      setNote(elsewhere ? 'elsewhere' : code === 'consent_mismatch' ? 'changed' : code === 'sources_held' ? 'held' : 'failed')
      if (elsewhere || code === 'consent_mismatch') {
        await loadPreview()
        if (elsewhere || id === job?.id) await runtimeLibraryJob(id).then(setJob, () => setNote('failed'))
      }
    } finally { setBusy(false) }
  }
  const models = (preview?.chain ?? []).map(modelName).filter(Boolean)
  const lead = providerName(preview?.provider, undefined, models[0], preview?.local)
  const engine = models.length > 1 || (models.length === 1 && !lead.includes(models[0]))
    ? t('library.reorgChain', { provider: lead, chain: models.join(' → ') })
    : engineName(preview?.provider, models[0] ?? preview?.model, preview?.local)
  const disclosure = preview && preview.provider && preview.count > 0
    ? t(covered ? 'library.reorgStanding' : 'library.reorgDisclosure', { count: preview.count, provider: engine })
    : null
  const plan = preview && preview.provider && preview.count > 0
    ? t('library.reorgPlan', { batches: preview.batches, size: preview.batch_size, calls: preview.max_calls, retries: preview.retries_per_batch })
    : null
  const active = jobActive(job)
  const locked = active && !waitsForModel
  const progress = job ? batchProgress(job) : null
  // Sai does not write the answer of these by itself: `batches_failed` with one is a row of an earlier version.
  const files = job && !['world_reset', 'batches_failed'].includes(job.reason ?? '') && ['PENDING', 'WAITING_APPROVAL', 'PARTIAL', 'FAILED'].includes(job.state) ? waitingForFile(job) : { unsent: 0, answered: 0 }
  const without = job && !active ? sourcesWithoutSuggestion(job) : []
  const excluded = preview?.excluded_ids ?? []
  const held = preview?.held ?? []
  const heldRetryable = [...new Map(held.filter((h) => h.retryable && h.job_id !== job?.id).map((h) => [h.job_id, h])).values()]
  const callsValid = Number.isInteger(Number(calls)) && Number(calls) >= 1 && Number(calls) <= (preview?.max_calls ?? 0)
  const titleOf = (id: string) => lib.source(id)?.title ?? job?.titles?.[id] ?? t('library.reorgNoTitle')
  const waits = job !== null && held.some((h) => h.job_id === job.id)
  const sentBefore = (times: number | undefined, testId: string, text: 'library.reorgAskedTimes' | 'library.reorgJobAskedTimes') => (times ?? 0) > 0 && <p className="why" data-testid={testId} data-count={times}>{t(text, { count: times })}</p>
  const retryOffer = (id: string, { resend_batches: resend, asked_before: asked, asked_times: times }: { resend_batches?: number; asked_before?: number; asked_times?: number }, testId: string, label: string) => (
    <div key={id} className="opts opts--before">
      {(asked ?? 0) > 0 && <p className="why" data-testid={`${testId}-asked`} data-count={asked}>{t('library.reorgAskedBefore', { count: asked })}</p>}
      {(resend ?? 0) > 0 && <p className="why" data-testid={`${testId}-resend`} data-count={resend}>{t('library.reorgResend', { count: resend })}</p>}
      {sentBefore(times, `${testId}-times`, 'library.reorgJobAskedTimes')}
      <Button data-testid={testId} disabled={busy || active} onClick={() => void retry(id, times)}>{label}</Button>
    </div>
  )
  const saved = preview?.saved_job
  const start = saved ? job?.id !== saved && (
    <div className="lconsent" data-testid="v85-reorg-saved"><p>{t('library.job.saved')}</p>{retryOffer(saved, { asked_times: preview?.asked_times }, 'v85-reorg-saved-retry', t('library.job.retry'))}</div>
  ) : (
    <div className="lconsent" data-testid="v85-reorg-consent">
      {preview?.provider && <small data-testid="v85-reorg-where-to">{whereTo(preview.local)}</small>}
      <h4>{t('library.rp.askTitle')}</h4>
      {preview === null && note !== 'failed' && <p>{t('library.rp.checking')}</p>}
      {preview && preview.count === 0 && <p data-testid="v85-reorg-none">{t(preview.busy ? 'library.reorgBusy' : 'library.reorgNone')}</p>}
      {disclosure && <p data-testid="v85-reorg-disclosure" data-provider={preview?.provider ?? ''} data-count={preview?.count ?? 0}>{disclosure}</p>}
      {plan && <p data-testid="v85-reorg-plan" data-max-calls={preview?.max_calls ?? 0}>{plan}{preview?.naming_calls ? ` ${t(preview.naming_calls > 1 ? 'library.reorgNamingEach' : 'library.reorgNaming', { calls: preview.naming_calls })}` : ''}</p>}
      {plan && held.length > 0 && (
        <div data-testid="v85-reorg-held" data-count={held.length}>
          <p>{t('library.reorgHeld', { count: held.length })}</p>
          <ul>
            {held.map(({ source_id, job_id, job_state }) => (
              <li key={source_id} data-source-id={source_id} data-job-id={job_id}>{titleOf(source_id)}：{t('library.reorgHeldBy', { job: job_id, state: t(`library.job.state.${job_state}`) })}</li>
            ))}
          </ul>
          {held.some((h) => !jobActive({ state: h.job_state })) && <p>{t('library.reorgHeldLater')}</p>}
          {heldRetryable.map((h) => retryOffer(h.job_id, h, 'v85-reorg-held-retry', t('library.job.retryHeld', { job: h.job_id })))}
        </div>
      )}
      {plan && (preview?.resend_batches ?? 0) > 0 && <p data-testid="v85-reorg-resend" data-count={preview?.resend_batches}>{t('library.reorgResend', { count: preview?.resend_batches })}</p>}
      {plan && (preview?.asked_before ?? 0) > 0 && <p data-testid="v85-reorg-asked" data-count={preview?.asked_before}>{t('library.reorgAskedBefore', { count: preview?.asked_before })}</p>}
      {plan && sentBefore(preview?.asked_times, 'v85-reorg-times', 'library.reorgAskedTimes')}
      {plan && (preview?.unread ?? 0) > 0 && <p data-testid="v85-reorg-unread" data-count={preview?.unread}>{t('library.reorgUnread', { count: preview?.unread })}</p>}
      {plan && (preview?.over ?? 0) > 0 && <p data-testid="v85-reorg-over" data-count={preview?.over}>{t('library.reorgOver', { sent: preview?.count, count: preview?.over })}</p>}
      {plan && (preview?.later ?? 0) > 0 && <p data-testid="v85-reorg-later" data-count={preview?.later}>{t('library.reorgLater', { count: preview?.later })}</p>}
      {plan && !active && (preview?.busy ?? 0) > 0 && <p data-testid="v85-reorg-busy" data-count={preview?.busy}>{t('library.reorgBusyMore', { count: preview?.busy })}</p>}
      {covered && standing?.paused && <StandingPaused problem={standing.problem} />}
      {!covered && <label className="tg"><Checkbox data-testid="v85-reorg-agree" checked={consent} disabled={!preview?.provider || !preview.count}
        onChange={(on) => { setConsent(on); setNote(null) }} /> {t('library.reorgConsent')}</label>}
      {plan && !covered && <label className="tg">{t('library.job.callLimit', { max: preview?.max_calls })} <Input variant="number" min={1} max={preview?.max_calls} step={1} required
        data-testid="v85-reorg-calls" value={calls} invalid={!callsValid} onChange={(e) => setCalls(e.target.value)} /></label>}
      {plan && !locked && !covered && callsValid && <p className="why">{t('library.job.grantNote', { calls: Number(calls) })}</p>}
      <div className="opts">
        <Button variant="primary" data-testid="v85-reorg-go" disabled={busy || locked || !agreed || (!covered && !callsValid) || Boolean(covered && standing?.paused) || !preview?.provider || !preview.count}
          onClick={() => void reorganize()}>{busy ? t('library.reorgRunning') : without.length && !waits ? t('library.job.rest') : t('library.reorgStart')}</Button>
      </div>
    </div>
  )

  return (
    <div data-testid="v85-lib-reorg">
      <div className="dateline">{t('library.paneLibrary')} · {t('library.crumb.reorg')}</div>
      <h1 className="greet">{t('library.rp.title')}</h1>
      <p className="sub" data-testid="v85-reorg-where">{t('library.rp.sub')}</p>
      {job && progress && (
        <div className="ljob" data-n="ljob" data-testid="v85-reorg-job" data-state={job.state} data-reason={job.reason ?? ''}
          data-done={progress.done} data-total={progress.total}>
          <span className="lphase"><span className={`ph ${active ? 'run' : 'done'}`}><i />{t('library.job.progress', progress)}</span></span>
          <em>{t(`library.job.state.${job.state}`)}</em>
          {joined && active && <span data-testid="v85-reorg-joined">{t('library.job.joined')}</span>}
        </div>
      )}
      {job && (!active || JOB_WAITS.includes(job.reason ?? '')) && job.state !== 'SUCCEEDED' && (job.reason !== 'file_unreadable' || files.unsent > 0) && (
        <p className={active || job.state === 'CANCELLED' ? 'why' : 'lerr'} data-testid="v85-reorg-job-reason">{t(`library.job.reason.${jobReasonKey(job.reason)}`, { count: files.unsent })}</p>
      )}
      {files.answered > 0 && <p className="why" data-testid="v85-reorg-answer-waits" data-count={files.answered}>{t('library.job.answerWaits', { count: files.answered })}</p>}
      {job?.retryable && retryOffer(job.id, job, 'v85-reorg-retry', t('library.job.retry'))}
      {without.length > 0 && (
        <div className="lerr" data-testid="v85-reorg-without">
          <p>{t(saved === job?.id ? 'library.job.saved' : waits ? 'library.job.withoutHeld' : 'library.job.without', { count: without.length })}</p>
          <ul>
            {without.map(({ id, reason, code }) => (
              <li key={id} data-source-id={id} data-reason={reason} data-code={code ?? ''}>{titleOf(id)}：{reason === 'provider_error'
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
      {job && disclosure && !saved && <details className="lsent2"><summary>{t('library.rp.sent')}</summary><p>{disclosure} {plan}</p></details>}
      {note === 'failed' && <p className="lerr" role="alert">{t('library.reorgFailed')}</p>}
      {note === 'consent' && <p className="lerr" role="alert">{t('library.reorgConsentNeeded')}</p>}
      {note === 'changed' && <p className="lerr" role="alert">{t('library.reorgChanged')}</p>}
      {note === 'held' && <p className="lerr" role="alert">{t('library.job.retryRefused')}</p>}
      {note === 'elsewhere' && <p className="lerr" role="alert">{t('library.job.retryElsewhere')}</p>}
      {note === 'nomodel' && <p className="lerr" role="alert">{t('library.reorgNoModel')}</p>}
      {start}
      {excluded.length > 0 && (
        <details className="lsent2" data-testid="v85-reorg-excluded">
          <summary>{t('library.rp.excluded', { count: excluded.length })}</summary>
          <ul>
            {excluded.map((id) => (
              <li key={id} data-source-id={id}>{titleOf(id)}{' '}
                <Button variant="text" data-testid="v85-reorg-ask-again" disabled={active}
                  onClick={() => void askAgain(id)}>{t('library.rp.askAgain')}</Button></li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
