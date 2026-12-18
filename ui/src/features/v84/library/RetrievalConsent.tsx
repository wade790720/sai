import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  RuntimeHttpError, runtimeLibraryGrantRevoke, runtimeLibraryRetrieval, runtimeLibraryRetrievalGrant, runtimeLibraryRetrievalRetry, type LibraryRetrieval,
} from '../../../lib/runtimeApi'
import { asRetrievalFallback } from '../../../lib/retrievalFallback'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Link } from '../../../components/Link'
import { Spinner } from '../../../components/Spinner'

type View = LibraryRetrieval | 'missing' | 'failed' | null

const LOOPBACK = ['127.0.0.1', 'localhost', '::1']
const FAILURES = ['disk_full', 'no_network', 'python', 'vc_redist', 'gpu']
const PROBLEMS = ['grant_expired', 'token_budget', 'cost_budget', 'engine_changed', 'download']

function stateOf(view: View) {
  const preview = view !== null && typeof view === 'object' ? view : null
  const on = preview !== null && preview.grant !== null && preview.problem === null
  const setup = on && preview.setup ? preview.setup : null
  const failed = setup?.state === 'failed'
  const settling = setup !== null && !failed && setup.state !== 'ready'
  const pending = on && !settling && !failed ? preview.index.pending : 0
  return { preview, on, setup, failed, settling, pending }
}

/**
 * 用語意找資料: the consent for hybrid retrieval. Everything shown (service, host, models, counts) comes from
 * GET /v1/library/retrieval, and the grant sends exactly those values back.
 */
export function RetrievalConsent() {
  const { t, i18n } = useTranslation('saiShell')
  const [view, setView] = useState<View>(null)
  const [agree, setAgree] = useState(false)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<'changed' | 'failed' | null>(null)
  const [detail, setDetail] = useState(false)

  const lastPending = useRef<number | null>(null)
  const idlePolls = useRef(0)
  const [stalled, setStalled] = useState(false)
  // Each answer counts as one poll: three in a row with no fewer pending rows stop the polling.
  const show = useCallback((next: View) => {
    setView(next)
    const { pending } = stateOf(next)
    if (pending === 0) { lastPending.current = null; idlePolls.current = 0; setStalled(false); return }
    if (lastPending.current !== null) {
      idlePolls.current = pending >= lastPending.current ? idlePolls.current + 1 : 0
      if (idlePolls.current >= 3) setStalled(true)
    }
    lastPending.current = pending
  }, [])
  const load = useCallback(() => runtimeLibraryRetrieval()
    .then(show)
    .catch((err: unknown) => show(err instanceof RuntimeHttpError && err.code === 'not_available' ? 'missing' : 'failed')), [show])
  useEffect(() => { void load() }, [load])

  const { preview, on, setup, failed, settling, pending } = stateOf(view)
  const polling = settling || (pending > 0 && !stalled)
  useEffect(() => {
    if (!polling) return
    const id = window.setInterval(() => void load(), 4000)
    return () => window.clearInterval(id)
  }, [polling, load])

  const turnOn = async () => {
    if (!preview) return
    setBusy(true); setNote(null)
    try { await runtimeLibraryRetrievalGrant(preview); setAgree(false); await load() } catch (err) {
      if (err instanceof RuntimeHttpError && err.code === 'consent_mismatch') { setNote('changed'); setAgree(false); await load() } else setNote('failed')
    } finally { setBusy(false) }
  }
  const retry = async () => {
    setBusy(true); setNote(null)
    try { await runtimeLibraryRetrievalRetry(); await load() } catch { setNote('failed') } finally { setBusy(false) }
  }
  const turnOff = async () => {
    if (!preview?.grant) return
    setBusy(true); setNote(null)
    try { await runtimeLibraryGrantRevoke(preview.grant.id); await load() } catch { setNote('failed') } finally { setBusy(false) }
  }

  const n = (value: number) => value.toLocaleString(i18n.language)
  const grant = preview?.grant ?? null
  const problem = preview?.problem ? (PROBLEMS.includes(preview.problem) ? preview.problem : 'other') : null
  const reason = asRetrievalFallback(preview?.fallback)
  const fallback = reason === 'unreachable' && (settling || failed || problem === 'download') ? null : reason
  const phase = setup?.state === 'installing' ? setup.step ?? 'environment' : setup?.state === 'downloading' ? 'models' : 'starting'
  const state = on ? 'on' : preview ? (problem ? 'lapsed' : 'off') : String(view)
  const statusOff = Boolean(preview && !on && !problem && !fallback && !settling && setup?.state !== 'failed')

  return (
    <section className="lconsent" data-testid="v85-retrieval" data-state={state} data-open={detail ? 'true' : 'false'} aria-label={t('library.retrieval.title')}>
      <h4>{t('library.retrieval.title')}</h4>
      {view === null && <p>{t('library.retrieval.loading')}</p>}
      {view === 'missing' && <p data-testid="v85-retrieval-missing">{t('library.retrieval.missing')}</p>}
      {view === 'failed' && <p className="lerr" role="alert">{t('library.retrieval.failed')} <Link onClick={() => void load()}>{t('library.retrieval.retry')}</Link></p>}
      {statusOff && <p data-testid="v85-retrieval-status">{t('library.retrieval.statusOff')}</p>}
      {preview && <>
        {settling && <p role="status" data-testid="v85-retrieval-setup" data-phase={phase}>
          <span aria-hidden="true"><Spinner size="sm" label="" /></span> {t(`library.retrieval.setup.${phase}`)}{phase !== 'starting' && <><br />{t('library.retrieval.setup.meanwhile')}</>}</p>}
        {setup?.state === 'failed' && <>
          <p className="lerr" role="alert" data-testid="v85-retrieval-setup-failed" data-reason={setup.reason}>
            {t(`library.retrieval.setupFailed.${FAILURES.includes(setup.reason ?? '') ? setup.reason : 'stopped'}`)}{setup.log && <><br />{t('library.retrieval.setupFailed.log', { path: setup.log })}</>}</p>
          <div className="opts"><Button variant="primary" data-testid="v85-retrieval-setup-retry" disabled={busy} onClick={() => void retry()}>{t('library.retrieval.retry')}</Button></div>
        </>}
        {fallback && <p className="lerr" role="status" data-testid="v85-retrieval-fallback" data-reason={fallback}>{t(`library.retrieval.fallback.${fallback}`)}</p>}
        {problem && <p className="lerr" role="alert" data-testid="v85-retrieval-problem" data-problem={preview.problem}>{t(`library.retrieval.problem.${problem}`, { provider: preview.provider })}</p>}
        {on && grant && <p data-testid="v85-retrieval-on">{t('library.retrieval.on', {
          date: new Date(grant.expires_at).toLocaleDateString(i18n.language), used: n(grant.used_tokens_est), max: n(grant.max_tokens),
        })}</p>}
        {grant && <div className="opts"><Button data-testid="v85-retrieval-close" disabled={busy} onClick={() => void turnOff()}>{t('library.retrieval.close')}</Button></div>}
        {detail && <>
          <p>{t('library.retrieval.lead')}</p>
          <p data-testid="v85-retrieval-sent" data-provider={preview.provider} data-host={preview.egress_host}>
            {t(LOOPBACK.includes(preview.egress_host) ? 'library.retrieval.sentLocal' : 'library.retrieval.sent', {
              host: preview.egress_host, passages: n(preview.scope.passages), chars: n(preview.scope.chars),
              embed: preview.models[0], rerank: preview.models[1],
            })}
          </p>
          <p>{t('library.retrieval.notSent')}</p>
          {!on && LOOPBACK.includes(preview.egress_host) && <p data-testid="v85-retrieval-download">{t('library.retrieval.download')}</p>}
          <p data-testid="v85-retrieval-index">{t('library.retrieval.index', { rows: n(preview.index.rows), pending: n(preview.index.pending) })}</p>
          {on && <p className="why">{t('library.retrieval.onNote')}</p>}
          {!on && <>
            <label className="tg"><Checkbox data-testid="v85-retrieval-agree" checked={agree} disabled={busy}
              onChange={(next) => { setAgree(next); setNote(null) }} /> {t('library.retrieval.agree')}</label>
            <div className="opts"><Button variant="primary" data-testid="v85-retrieval-open" disabled={busy || !agree} onClick={() => void turnOn()}>
              {busy ? t('library.retrieval.opening') : t('library.retrieval.open')}</Button></div>
          </>}
        </>}
        <div className="opts"><Button variant="text" data-testid="v85-retrieval-detail" aria-expanded={detail} onClick={() => setDetail(!detail)}>
          {detail ? t('library.retrieval.hideDetail') : t('library.retrieval.detail')}</Button></div>
      </>}
      {view === 'missing' && <>
        <label className="tg"><Checkbox data-testid="v85-retrieval-agree" checked={agree} disabled
          onChange={() => {}} /> {t('library.retrieval.agree')}</label>
        <div className="opts"><Button variant="primary" data-testid="v85-retrieval-open" disabled>{t('library.retrieval.open')}</Button></div>
      </>}
      {note && <p className="lerr" role="alert" data-testid="v85-retrieval-note">{t(`library.retrieval.${note}`)}</p>}
    </section>
  )
}
