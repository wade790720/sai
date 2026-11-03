import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import type { TFunction } from 'i18next'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  runtimeDomainReport, runtimeDomainReportPreview, runtimeDomainReports, runtimeDomainReportStart,
  runtimeLibraryJob, runtimeLibraryJobCancel, runtimeLibraryJobRetry, runtimeLibraryJobs,
  type DomainReport, type DomainReportPreview, type DomainReportSummary,
} from '../../../lib/runtimeApi'
import { jobActive } from './library/model'
import { citeDetail, citeIdOf, currentPhase, latestJob, phaseDone, REPORT_PHASES, type ReportJob } from './domainReportModel'

const POLL_MS = 5000
/** The card lists the newest few; the reader's version picker has them all. */
const SHOWN_VERSIONS = 3

/** The research report block on a Domain card: start (after consent), progress, and reading.
 *  Nothing is sent before the Owner presses the button under the preview that says what is sent. */
export function DomainReportPanel({ domainId, t }: { domainId: string; t: TFunction }) {
  const [reports, setReports] = useState<DomainReportSummary[] | null>(null)
  const [job, setJob] = useState<ReportJob | null>(null)
  const [asking, setAsking] = useState(false)
  const [question, setQuestion] = useState('')
  const [price, setPrice] = useState('')
  const [preview, setPreview] = useState<DomainReportPreview | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [reading, setReading] = useState<string | null>(null)

  const load = useCallback(async () => {
    const [rs, jobs] = await Promise.all([runtimeDomainReports(domainId), runtimeLibraryJobs()])
    setReports([...rs].sort((a, b) => b.version - a.version))
    setJob(latestJob(jobs as ReportJob[], domainId))
  }, [domainId])

  useEffect(() => {
    let live = true
    load().catch(() => { if (live) setReports([]) })
    return () => { live = false }
  }, [load])

  // A running report: re-read the job; when it ends, re-read the versions.
  useEffect(() => {
    if (!job || !jobActive(job)) return
    const timer = setInterval(() => {
      runtimeLibraryJob(job.id).then((j) => {
        setJob((prev) => ({ ...prev, ...j }) as ReportJob)
        if (!jobActive(j)) void load()
      }, () => undefined)
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [job, load])

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setFailed(false)
    try { await work() } catch { setFailed(true) }
    setBusy(false)
  }
  const close = () => { setAsking(false); setPreview(null); setQuestion(''); setPrice('') }

  if (reports === null) return null
  const active = job !== null && jobActive(job)
  const ended = job !== null && !active && job.state !== 'SUCCEEDED'

  return (
    <div className="dr-panel" data-testid="dr-panel">
      <div className="i-sub">{t('report.title')}</div>

      {active && job && (
        <div data-testid="dr-progress">
          <ol className="dr-phases">
            {REPORT_PHASES.map((p) => (
              <li key={p} className={phaseDone(job, p) ? 'done' : p === currentPhase(job) ? 'now' : ''}>{t(`report.phase.${p}`)}</li>
            ))}
          </ol>
          <p className="i-hint">{t('report.running')}</p>
          <div className="i-actions">
            <button type="button" disabled={busy} onClick={() => void run(async () => setJob({ ...job, ...(await runtimeLibraryJobCancel(job.id)) }))}>{t('report.cancel')}</button>
          </div>
        </div>
      )}

      {ended && job && (
        <div data-testid="dr-ended">
          <p className="i-hint i-err">{t(`report.state.${job.state}`, { defaultValue: job.state })}{job.reason ? ` · ${job.reason}` : ''}</p>
          <div className="i-actions">
            <button type="button" disabled={busy} onClick={() => void run(async () => setJob({ ...job, ...(await runtimeLibraryJobRetry(job.id)) }))}>{t('report.retry')}</button>
          </div>
        </div>
      )}

      {reports.length > 0 && (
        <ul className="dr-versions">
          {reports.slice(0, SHOWN_VERSIONS).map((r) => (
            <li key={r.id}>
              <button type="button" onClick={() => setReading(r.id)}>
                <b>v{r.version}</b><span>{r.created_at.slice(0, 10)}</span>{r.mock && <em>MOCK</em>}
              </button>
            </li>
          ))}
        </ul>
      )}
      {reports.length > SHOWN_VERSIONS && <p className="i-hint">{t('report.older', { count: reports.length - SHOWN_VERSIONS })}</p>}
      {reports.length === 0 && !active && !asking && <p className="i-hint">{t('report.none')}</p>}

      {!active && !asking && (
        <div className="i-actions">
          <button type="button" className="primary" data-testid="dr-start" onClick={() => setAsking(true)}>{t(reports.length ? 'report.again' : 'report.start')}</button>
        </div>
      )}

      {asking && !preview && (
        <form data-testid="dr-ask" onSubmit={(e) => { e.preventDefault(); void run(async () => setPreview(await runtimeDomainReportPreview(domainId, question))) }}>
          <label className="dr-field">
            <span>{t('report.question')}</span>
            <textarea rows={3} maxLength={500} value={question} placeholder={t('report.questionHint')} onChange={(e) => setQuestion(e.target.value)} />
          </label>
          <div className="i-actions">
            <button type="submit" className="primary" disabled={busy}>{t('report.showPreview')}</button>
            <button type="button" onClick={close}>{t('report.back')}</button>
          </div>
        </form>
      )}

      {preview && (
        <Consent preview={preview} t={t} price={price} setPrice={setPrice} busy={busy}
          onCancel={close}
          onAgree={() => void run(async () => {
            const n = Number(price)
            setJob(await runtimeDomainReportStart(preview, n > 0 ? n : undefined) as ReportJob)
            close()
          })} />
      )}

      {failed && <p className="i-hint i-err">{t('report.failed')}</p>}
      {reading && <Reader key={reading} id={reading} versions={reports} t={t} onPick={setReading} onClose={() => setReading(null)} />}
    </div>
  )
}

function Consent({ preview, t, price, setPrice, busy, onAgree, onCancel }: {
  preview: DomainReportPreview
  t: TFunction
  price: string
  setPrice: (v: string) => void
  busy: boolean
  onAgree: () => void
  onCancel: () => void
}) {
  const b = preview.budget
  return (
    <div className="dr-consent" data-testid="dr-consent">
      <dl>
        <dt>{t('report.q')}</dt><dd>{preview.question || t('report.qAuto')}</dd>
        <dt>{t('report.models')}</dt><dd>{preview.providers.map((p) => `${p.provider} / ${p.models[0] ?? ''}`).join('、') || '—'}</dd>
        <dt>{t('report.search')}</dt><dd>{t('report.searchLine', { n: preview.search.max_searches, provider: preview.search.provider ?? '—' })}</dd>
        <dt>{t('report.limits')}</dt><dd>{t('report.limitsLine', { calls: b.max_calls, minutes: b.deadline_minutes })}</dd>
      </dl>
      <p className="i-hint">{preview.sends}</p>
      {preview.blocked.length > 0 ? (
        <>
          {preview.blocked.map((code) => <p key={code} className="i-hint i-err" data-testid="dr-blocked">{t(`report.blocked.${code}`, { defaultValue: code })}</p>)}
          <div className="i-actions"><button type="button" onClick={onCancel}>{t('report.back')}</button></div>
        </>
      ) : (
        <>
          <label className="dr-field">
            <span>{t('report.price', { usd: b.max_cost_usd })}</span>
            <input type="number" min="0" step="0.01" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} />
          </label>
          <div className="i-actions">
            <button type="button" className="primary" disabled={busy} data-testid="dr-agree" onClick={onAgree}>{t('report.agree')}</button>
            <button type="button" onClick={onCancel}>{t('report.back')}</button>
          </div>
        </>
      )}
    </div>
  )
}

function Reader({ id, versions, t, onPick, onClose }: {
  id: string
  versions: DomainReportSummary[]
  t: TFunction
  onPick: (id: string) => void
  onClose: () => void
}) {
  const [report, setReport] = useState<DomainReport | null>(null)
  const [failed, setFailed] = useState(false)
  const [open, setOpen] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    runtimeDomainReport(id).then((r) => { if (live) setReport(r) }, () => { if (live) setFailed(true) })
    return () => { live = false }
  }, [id])

  useEffect(() => {
    // Capture phase: Escape closes only the reader, not the map's open card behind it.
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose() } }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [onClose])

  const components: Components = {
    a: ({ href, children }) => {
      const cid = citeIdOf(textOf(children))
      if (cid && report) {
        return (
          <button type="button" className="dr-cite" aria-expanded={open === cid} onClick={() => setOpen(open === cid ? null : cid)}>{cid}</button>
        )
      }
      return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
    },
    // The wrapper scrolls sideways so the table itself can keep table layout.
    table: ({ children }) => <div className="dr-table"><table>{children}</table></div>,
  }
  const detail = report && open ? citeDetail(report, open) : null

  return createPortal(
    <div className="sn-dr-reader" role="dialog" aria-modal="true" aria-label={t('report.title')} data-testid="dr-reader">
      <div className="dr-sheet">
        <header>
          <select aria-label={t('report.version')} value={id} onChange={(e) => onPick(e.target.value)}>
            {versions.map((v) => <option key={v.id} value={v.id}>v{v.version} · {v.created_at.slice(0, 10)}</option>)}
          </select>
          <button type="button" className="dr-close" aria-label={t('actions.close')} onClick={onClose}>×</button>
        </header>
        {detail && (
          <aside className="dr-detail" data-testid="dr-detail">
            <a href={detail.source.url} target="_blank" rel="noopener noreferrer"><b>[{detail.source.cite_id}]</b> {detail.source.title}</a>
            <div className="dr-meta">{detail.source.publisher ?? ''}{detail.source.published_at ? ` · ${detail.source.published_at.slice(0, 10)}` : ''}</div>
            {detail.quotes.map((q, i) => (
              <blockquote key={i} className={q.stance}>
                <span>{t(`report.${q.stance}`)}：{q.claim}</span>
                “{q.quote}”
              </blockquote>
            ))}
          </aside>
        )}
        <article>
          {failed && <p className="i-err">{t('report.failed')}</p>}
          {!report && !failed && <p>{t('report.loading')}</p>}
          {report && <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{report.markdown}</ReactMarkdown>}
        </article>
      </div>
    </div>,
    document.body,
  )
}

function textOf(children: ReactNode): string {
  if (typeof children === 'string' || typeof children === 'number') return String(children)
  if (Array.isArray(children)) return children.map(textOf).join('')
  return ''
}
