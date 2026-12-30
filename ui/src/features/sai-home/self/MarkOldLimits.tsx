import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Dialog } from '../../../components/Dialog'
import { modelName, providerName, whereTo } from '../../../lib/engineName'
import { RuntimeHttpError, runtimeCancelLimitMarks, runtimeLimitMarks, runtimeLimitMarksJob, runtimeMarkBodyLimit, runtimeStartLimitMarks, type LimitMarks, type LimitMarksJob } from '../../../lib/runtimeApi'
import { useJobPoll } from '../../v84/library/useJobPoll'
import type { Act } from './changes'

const ERRORS = ['consent_mismatch', 'marks_running', 'no_answer', 'model_failed', 'host_changed', 'not_saved', 'no_model']

/** 找出身體的限制: a model marks the entries stored before the mark existed, and the person looks at each mark. Nothing
 *  is sent before the person agrees, and a box without a tick only takes Sai's own mark back.
 *  `changed` is any value that is new when the entries were read again. */
export function MarkOldLimits({ act, changed }: { act: Act; changed: unknown }) {
  const { t } = useTranslation('saiSelf')
  const { t: ts } = useTranslation('saiShell')
  const [open, setOpen] = useState(false)
  const [state, setState] = useState<LimitMarks | null>(null)
  const [job, setJob] = useState<LimitMarksJob | null>(null)
  const [agree, setAgree] = useState(false)
  const [not, setNot] = useState<ReadonlySet<string>>(new Set())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => runtimeLimitMarks().then((s) => {
    setState(s)
    setAgree(false)
    if (s.job?.state === 'running') setJob(s.job)
  }, () => setState(null)), [])
  useEffect(() => { void load() }, [load, changed])
  useJobPoll(job, runtimeLimitMarksJob, {
    every: 1000, running: (j) => j.state === 'running', setJob,
    onDone: (j) => { if (j.error) setError(j.error); void act(async () => {}) },
    onStop: () => { setError('failed'); void load() },
  })

  const failed = (e: unknown) => {
    const code = e instanceof RuntimeHttpError ? e.code ?? '' : ''
    setError(ERRORS.includes(code) ? code : 'failed')
  }
  const send = async () => {
    if (!state) return
    setBusy(true)
    setError(null)
    try {
      setJob(await runtimeStartLimitMarks(state.preview))
    } catch (e) {
      failed(e)
      await load()
    }
    setBusy(false)
  }
  const stop = async (id: string) => {
    setBusy(true)
    await runtimeCancelLimitMarks(id).then(setJob, failed)
    setBusy(false)
  }
  const confirm = async () => {
    setBusy(true)
    await act(async () => {
      // Every box starts ticked, so an entry that another window answered meanwhile is left as it was answered.
      const open = new Set((await runtimeLimitMarks()).to_confirm.map((i) => i.id))
      for (const i of waiting) if (open.has(i.id)) await runtimeMarkBodyLimit(i.id, not.has(i.id) ? null : true)
    }, 'old.saved', 'old.saveFailed')
    await load()
    setBusy(false)
  }

  const running = job?.state === 'running' ? job : null
  const waiting = state?.to_confirm ?? []
  const shown = state?.preview
  if (!open && !running && !waiting.length && !shown?.entries) return null
  const to = providerName(shown?.provider, undefined, shown?.models[0], shown?.local)
  return (
    <>
      <Button onClick={() => { setOpen(true); setJob(running); setError(null); setNot(new Set()); void load() }}>
        {waiting.length ? t('old.waiting', { count: waiting.length }) : t('old.button')}
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={t('old.title')} closeLabel={t('close')}><div className="sn-self-marks">
        {error && <p role="alert">{t(`old.error.${ERRORS.includes(error) ? error : 'failed'}`)}</p>}
        {job?.state === 'cancelled' && <p role="status">{t('old.cancelled')}</p>}
        {job?.state === 'done' && <p role="status">{t('old.done', { count: job.answered, limits: job.limits })}</p>}
        {running && (
          <div role="status">
            <p>{ts('library.check.progress', { n: Math.min(running.done + 1, running.total), total: running.total, seconds: running.elapsed_s })}</p>
            <Button disabled={busy} onClick={() => void stop(running.id)}>{ts('library.cancel')}</Button>
          </div>
        )}
        {!running && waiting.length > 0 && (
          <section aria-label={t('old.confirmTitle')}>
            <h3>{t('old.confirmTitle')}</h3>
            <p className="sn-g-meta">{t('old.confirmHint')}</p>
            <ul className="sn-self-items">{waiting.map((i) => (
              <li key={i.id} className="sn-self-item">
                <label className="sn-rv-check">
                  <Checkbox checked={!not.has(i.id)} disabled={busy} onChange={(on) => setNot((was) => {
                    const next = new Set(was)
                    if (on) next.delete(i.id)
                    else next.add(i.id)
                    return next
                  })} />
                  {i.content || i.title}
                </label>
                {not.has(i.id) && <p className="sn-g-meta" role="status">{t('old.unticked')}</p>}
              </li>
            ))}</ul>
            <div className="sn-g-actions"><Button variant="primary" disabled={busy} onClick={() => void confirm()}>{t('old.confirm')}</Button></div>
          </section>
        )}
        {!running && shown && shown.entries > 0 && (
          <section aria-label={t('old.sendTitle', { count: shown.entries })}>
            <h3>{t('old.sendTitle', { count: shown.entries })}</h3>
            {shown.error === 'no_model' ? <p>{t('old.error.no_model')}</p> : <>
              <p><b>{whereTo(shown.local)}</b></p>
              <p>{t('old.what', { count: shown.entries, to, host: shown.egress_host })}</p>
              <p>{t('old.after')}</p>
              <p className="sn-g-meta">{ts('library.check.plan', { count: shown.calls, models: shown.models.map(modelName).filter(Boolean).join(' → ') || ts('library.check.defaultModel', { provider: to }), tokens: shown.tokens_est.toLocaleString() })}</p>
              <label className="sn-rv-check"><Checkbox checked={agree} disabled={busy} onChange={setAgree} />{ts('library.check.agree', { provider: to })}</label>
              <div className="sn-g-actions"><Button variant="primary" disabled={!agree || busy} onClick={() => void send()}>{t('old.send')}</Button></div>
            </>}
          </section>
        )}
      </div></Dialog>
    </>
  )
}
