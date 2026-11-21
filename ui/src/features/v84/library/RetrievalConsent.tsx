import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  RuntimeHttpError, runtimeLibraryGrantRevoke, runtimeLibraryRetrieval, runtimeLibraryRetrievalGrant, type LibraryRetrieval,
} from '../../../lib/runtimeApi'
import { asRetrievalFallback } from '../../../lib/retrievalFallback'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Link } from '../../../components/Link'

type View = LibraryRetrieval | 'missing' | 'failed' | null

/** A service on this computer: the consent says the text does not leave it. */
const LOOPBACK = ['127.0.0.1', 'localhost', '::1']
const PROBLEMS = ['grant_expired', 'token_budget', 'cost_budget', 'engine_changed']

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

  const load = useCallback(async () => {
    try { setView(await runtimeLibraryRetrieval()) } catch (err) {
      setView(err instanceof RuntimeHttpError && err.code === 'not_available' ? 'missing' : 'failed')
    }
  }, [])
  useEffect(() => { void load() }, [load])

  const preview = view !== null && typeof view === 'object' ? view : null
  const on = preview !== null && preview.grant !== null && preview.problem === null
  const pending = on ? preview.index.pending : 0
  // The first build runs in the background after the grant: show it filling, and stop after three polls
  // in a row add nothing (one embed batch can outlast a single poll).
  const lastPending = useRef<number | null>(null)
  const idlePolls = useRef(0)
  const [stalled, setStalled] = useState(false)
  useEffect(() => {
    if (pending === 0) { lastPending.current = null; idlePolls.current = 0; setStalled(false); return }
    if (lastPending.current !== null) {
      idlePolls.current = pending >= lastPending.current ? idlePolls.current + 1 : 0
      if (idlePolls.current >= 3) setStalled(true)
    }
    lastPending.current = pending
  }, [pending, preview])
  const building = pending > 0 && !stalled
  useEffect(() => {
    if (!building) return
    const id = window.setInterval(() => void load(), 4000)
    return () => window.clearInterval(id)
  }, [building, load])

  const turnOn = async () => {
    if (!preview) return
    setBusy(true); setNote(null)
    try { await runtimeLibraryRetrievalGrant(preview); setAgree(false); await load() } catch (err) {
      // The service changed since the person read it: show the new details and ask again, never resend.
      if (err instanceof RuntimeHttpError && err.code === 'consent_mismatch') { setNote('changed'); setAgree(false); await load() } else setNote('failed')
    } finally { setBusy(false) }
  }
  const turnOff = async () => {
    if (!preview?.grant) return
    setBusy(true); setNote(null)
    try { await runtimeLibraryGrantRevoke(preview.grant.id); await load() } catch { setNote('failed') } finally { setBusy(false) }
  }

  const n = (value: number) => value.toLocaleString(i18n.language)
  const grant = preview?.grant ?? null
  const problem = preview?.problem ? (PROBLEMS.includes(preview.problem) ? preview.problem : 'other') : null
  const fallback = asRetrievalFallback(preview?.fallback)
  const state = on ? 'on' : preview ? (problem ? 'lapsed' : 'off') : String(view)

  return (
    <section className="lconsent" data-testid="v85-retrieval" data-state={state} aria-label={t('library.retrieval.title')}>
      <h4>{t('library.retrieval.title')}</h4>
      {view === null && <p>{t('library.retrieval.loading')}</p>}
      {view === 'missing' && <p data-testid="v85-retrieval-missing">{t('library.retrieval.missing')}</p>}
      {view === 'failed' && <p className="lerr" role="alert">{t('library.retrieval.failed')} <Link onClick={() => void load()}>{t('library.retrieval.retry')}</Link></p>}
      {preview && <>
        <p>{t('library.retrieval.lead')}</p>
        <p data-testid="v85-retrieval-sent" data-provider={preview.provider} data-host={preview.egress_host}>
          {t(LOOPBACK.includes(preview.egress_host) ? 'library.retrieval.sentLocal' : 'library.retrieval.sent', {
            host: preview.egress_host, passages: n(preview.scope.passages), chars: n(preview.scope.chars),
            embed: preview.models[0], rerank: preview.models[1],
          })}
        </p>
        <p>{t('library.retrieval.notSent')}</p>
        <p data-testid="v85-retrieval-index">{t('library.retrieval.index', { rows: n(preview.index.rows), pending: n(preview.index.pending) })}</p>
        {fallback && <p className="lerr" role="status" data-testid="v85-retrieval-fallback" data-reason={fallback}>{t(`library.retrieval.fallback.${fallback}`)}</p>}
        {problem && <p className="lerr" role="alert" data-testid="v85-retrieval-problem" data-problem={preview.problem}>{t(`library.retrieval.problem.${problem}`, { provider: preview.provider })}</p>}
        {on && grant && <>
          <p data-testid="v85-retrieval-on">{t('library.retrieval.on', {
            date: new Date(grant.expires_at).toLocaleDateString(i18n.language), used: n(grant.used_tokens_est), max: n(grant.max_tokens),
          })}</p>
          <p className="why">{t('library.retrieval.onNote')}</p>
        </>}
        {grant && <div className="opts"><Button data-testid="v85-retrieval-close" disabled={busy} onClick={() => void turnOff()}>{t('library.retrieval.close')}</Button></div>}
      </>}
      {/* Not installed: a consent that can never work is not offered. */}
      {!on && fallback !== 'not_installed' && (preview || view === 'missing') && <>
        <label className="tg"><Checkbox data-testid="v85-retrieval-agree" checked={agree} disabled={busy || !preview}
          onChange={(on) => { setAgree(on); setNote(null) }} /> {t('library.retrieval.agree')}</label>
        <div className="opts"><Button variant="primary" data-testid="v85-retrieval-open" disabled={busy || !preview || !agree} onClick={() => void turnOn()}>
          {busy ? t('library.retrieval.opening') : t('library.retrieval.open')}</Button></div>
      </>}
      {note && <p className="lerr" role="alert" data-testid="v85-retrieval-note">{t(`library.retrieval.${note}`)}</p>}
    </section>
  )
}
