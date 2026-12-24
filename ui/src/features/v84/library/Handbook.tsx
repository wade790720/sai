import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Link } from '../../../components/Link'
import { Spinner } from '../../../components/Spinner'
import { engineName, LOCAL, modelName, providerName } from '../../../lib/engineName'
import {
  RuntimeHttpError, runtimeHandbook, runtimeHandbookJob, runtimeHandbookStart, runtimeStanding,
  type HandbookDocument, type HandbookJob, type HandbookOverview, type HandbookPreview, type StandingState,
} from '../../../lib/runtimeApi'
import { autoGrowthReason } from '../../sai-home/knowledge/library/autoGrowth'
import { HandbookReading } from './HandbookReading'
import { KeptScope, useKeptFlag } from './kept'
import type { LibraryContext } from './LibraryScreens'
import { monthDay } from './model'
import { StandingPaused } from './Standing'
import { useJobPoll } from './useJobPoll'

const POLL_MS = 3000
/** 48 seconds at most between two reads of a run that cannot be read. */
const MAX_DOUBLINGS = 4

type Press = 'new' | 'continue' | 'restart'

const stepName = (t: TFunction, step: string) => t([`handbook.step.${step.split(':')[0]}`, 'handbook.step.other'])
const whyName = (t: TFunction, reason: string) => t([`handbook.why.${reason}`, `autoGrowth.reason.${reason}`, 'handbook.why.other'])
const samePlan = (a: HandbookPreview, b: HandbookPreview) => JSON.stringify(a) === JSON.stringify(b)
/** The runtime goes on with a stopped run only while this holds; otherwise a press makes a new version. */
const goesOn = (job: HandbookJob, preview: HandbookPreview) => job.scope === preview.scope && job.provider === preview.provider
const lostLine = (t: TFunction, { step, reason }: { step: string; reason: string }) => t('handbook.lost', { step: stepName(t, step), why: whyName(t, reason) })

/** The handbook (跨書整理, the long version) of one region: ask, watch, read, answer. `onMade`: a run ended, so its claims may be new. */
export function Handbook({ regionId, ctx, onMade }: { regionId: string; ctx: LibraryContext; onMade: () => void }) {
  return <KeptScope key={regionId} value={`${regionId}/handbook`}><HandbookSection regionId={regionId} ctx={ctx} onMade={onMade} /></KeptScope>
}

function HandbookSection({ regionId, ctx, onMade }: { regionId: string; ctx: LibraryContext; onMade: () => void }) {
  const { t, i18n } = useTranslation('saiShell')
  const language = i18n.language
  const { sources } = ctx.lib
  const [data, setData] = useState<HandbookOverview | null>(null)
  const [failed, setFailed] = useState(false)
  const [job, setJob] = useState<HandbookJob | null>(null)
  const [plan, setPlan] = useState<Press | null>(null)
  const [standing, setStanding] = useState<StandingState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reading, setReading] = useKeptFlag('reading')
  /** Reads of the running job that failed since the last good one. */
  const [misses, setMisses] = useState(0)
  const asked = useRef(0)

  /** What was read, or null when the read failed. */
  const load = useCallback((): Promise<HandbookOverview | null> => {
    const turn = ++asked.current
    return runtimeHandbook(regionId, language).then((next) => {
      if (turn === asked.current) { setData(next); setJob(next.job); setFailed(false); setMisses(0) }
      return next
    }, () => { if (turn === asked.current) setFailed(true); return null })
  }, [regionId, language])
  // A source that was added, moved or deleted changes what a run would send and what the handbook may show.
  useEffect(() => { void load(); return () => { asked.current += 1 } }, [load, sources])

  // Only a 404 says that there is no such run. After any other failure it may still work, so it stays on the page.
  const readJob = (id: string) => runtimeHandbookJob(id).catch((err: unknown) => {
    if (err instanceof RuntimeHttpError && err.status === 404) throw err
    setMisses((n) => n + 1)
    throw new Error('handbook job: not read', { cause: err })
  })
  useJobPoll(job, readJob, {
    every: POLL_MS * 2 ** Math.min(misses, MAX_DOUBLINGS), running: (j) => j.state === 'RUNNING',
    setJob: (next) => { setMisses(0); setJob(next) },
    onDone: () => { void load(); onMade() },
    onStop: () => { void load() },
  })

  /** `shown` is the plan the person saw, not the newest one, so the runtime refuses a run that would differ from it. */
  const start = async (press: Press, covered: boolean, shown: HandbookPreview) => {
    setBusy(true); setError(null)
    try {
      const started = await runtimeHandbookStart(regionId, language, shown, { standing: covered, restart: press === 'restart' })
      asked.current += 1
      setJob(started); setPlan(null)
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code || 'failed' : 'no_contact'
      // The grant went off, or does not cover every source: this run asks for its own consent.
      if (covered && (code === 'standing_off' || code === 'standing_uncovered')) { setStanding(null); setPlan(press); return }
      setPlan(null)
      setError(code === 'standing_stopped' ? autoGrowthReason(t, language, { reason: (err as RuntimeHttpError).reason ?? 'other', until: null }) : t([`handbook.startError.${code}`, 'handbook.startError.failed']))
      if (code === 'standing_stopped') window.dispatchEvent(new Event('sai:library'))
      const next = await load()
      if (code === 'consent_mismatch' && next && next.job?.state !== 'RUNNING') setPlan(press)
    } finally { setBusy(false) }
  }
  const send = async (kind: Press, covered: boolean, shown: HandbookPreview) => {
    // Under the grant the request carries no plan for the runtime to compare, so it is compared here.
    if (covered) {
      setBusy(true)
      const next = await load()
      setBusy(false)
      if (!next || !samePlan(next.preview, shown)) return
    }
    await start(kind, covered, shown)
  }
  // A run shows its plan first. Only the missing steps of a stopped one were agreed to already, so under the grant
  // that press goes on at once.
  const press = async (kind: Press) => {
    setBusy(true); setError(null)
    const [now, next] = await Promise.all([runtimeStanding().catch(() => null), load()])
    setBusy(false)
    if (!next || next.job?.state === 'RUNNING') return
    const grant = now?.on ? now : null
    setStanding(grant)
    const covered = grant && !grant.paused && grant.provider === next.preview.provider
    if (kind === 'continue' && covered && next.job && goesOn(next.job, next.preview)) void start(kind, true, next.preview)
    else setPlan(kind)
  }

  const head = <h3>{t('handbook.heading')}</h3>
  const retry = <Link onClick={() => void load()}>{t('library.retry')}</Link>
  if (!data) return (
    <section className="sec" data-n="lbook" data-testid="v85-handbook">
      {head}
      {failed
        ? <p className="lerr" role="alert">{t('handbook.loadFailed')} {retry}</p>
        : <p className="lnone" role="status">{t('handbook.loading')}</p>}
    </section>
  )

  const { preview, handbook } = data
  const running = job?.state === 'RUNNING'
  const blocked = preview.ok ? null : preview.error ?? 'other'
  // A page that could not be read again may hide a run at work, so it offers none.
  const ready = !running && !blocked && !failed
  const idle = ready && !plan
  // The answers are stored by now, so they stand on the page whether or not it can be read again.
  const answered = async (next: HandbookDocument) => {
    setData((prev) => prev?.handbook?.id === next.id ? { ...prev, handbook: next } : prev)
    await load()
  }
  const again = (label: string) => idle && !job?.resumable && <Button data-testid="v85-handbook-make" disabled={busy} onClick={() => void press('new')}>{label}</Button>
  return (
    <section className="sec" data-n="lbook" data-testid="v85-handbook">
      {head}
      {failed && !running && <p className="lerr" role="alert" data-testid="v85-handbook-unread">{t('handbook.refreshFailed')} {retry}</p>}
      {!handbook && !running && <p className="lnone">{t('handbook.intro')}</p>}
      {blocked && !running && (
        <p className="why" data-testid="v85-handbook-blocked" data-reason={blocked}>
          {t([`handbook.blocked.${blocked}`, 'handbook.blocked.other'], { count: preview.count, min: preview.min, max: preview.max })}
          {blocked === 'no_model' && <> <Link data-go="doc:settings">{t('handbook.toSettings')}</Link></>}
        </p>
      )}
      {running && job && <Running job={job} unread={misses > 0} />}
      {!running && job?.resumable && <Stopped job={job} same={goesOn(job, preview)} calls={preview.calls ?? 0} idle={idle} busy={busy} onPress={(kind) => void press(kind)} />}
      {error && <p className="lerr" role="alert" data-testid="v85-handbook-error">{error}</p>}
      {plan && ready && <Plan preview={preview} standing={standing} busy={busy} onCancel={() => setPlan(null)} onSend={(covered) => void send(plan, covered, preview)} />}
      {handbook ? <>
        <Condition handbook={handbook} newer={data.newer_partial} title={(id) => titleOf(t, handbook, id)}>{handbook.stale_reason && again(t('handbook.again'))}</Condition>
        <div className="libacts">
          <Button variant="primary" data-testid="v85-handbook-read" aria-expanded={reading} onClick={() => setReading(!reading)}>{t(reading ? 'handbook.close' : 'handbook.read')}</Button>
          {!handbook.stale_reason && again(t('handbook.again'))}
        </div>
        {reading && <HandbookReading handbook={handbook} onAnswered={answered} />}
      </> : <div className="libacts">{again(t('handbook.make'))}</div>}
    </section>
  )
}

const titleOf = (t: TFunction, handbook: HandbookDocument, id: string) => handbook.sources.find((s) => s.id === id)?.title ?? t('handbook.sourceRemoved')

/** What the shown version is, and everything that makes it less than a complete, current handbook. */
function Condition({ handbook, newer, title, children }: { handbook: HandbookDocument; newer: HandbookOverview['newer_partial']; title: (id: string) => string; children?: ReactNode }) {
  const { t } = useTranslation('saiShell')
  return <>
    <div className="meta" data-testid="v85-handbook-meta">
      {[t('handbook.version', { version: handbook.version }), monthDay(handbook.at), engineName(handbook.provider, handbook.models.join(t('library.listSep')))].filter(Boolean).join(' · ')}
    </div>
    {handbook.status === 'PARTIAL' && (
      <div data-testid="v85-handbook-partial" role="status">
        <p className="lerr">{t('handbook.partial')}</p>
        <Reasons reasons={handbook.reasons} title={title} />
      </div>
    )}
    {newer && (
      <div data-testid="v85-handbook-newer" role="status">
        <p className="why">{t('handbook.newerPartial', { version: newer.version })}</p>
        <Reasons reasons={newer.reasons} title={title} />
      </div>
    )}
    {handbook.stale_reason && (
      <div className="lstale" data-testid="v85-handbook-stale" data-reason={handbook.stale_reason}>
        <p role="status">{t(`handbook.stale.${handbook.stale_reason}`)}</p>
        {children}
      </div>
    )}
  </>
}

function Reasons({ reasons, title }: { reasons: HandbookDocument['reasons']; title: (id: string) => string }) {
  const { t } = useTranslation('saiShell')
  const lines = reasons.map((r) => r.code === 'step_lost'
    ? lostLine(t, { step: r.step ?? '', reason: r.reason ?? '' })
    : t([`handbook.reason.${r.code}`, 'handbook.reason.other'], { titles: (r.source_ids ?? []).map(title).join(t('library.listSep')) }))
  return <ul className="hbwhys">{[...new Set(lines)].map((line) => <li key={line}>{line}</li>)}</ul>
}

function Running({ job, unread }: { job: HandbookJob; unread: boolean }) {
  const { t } = useTranslation('saiShell')
  return (
    <div data-testid="v85-handbook-running" data-step={job.step ?? ''}>
      <div className="lprog">
        <Spinner size="sm" label={t('handbook.running')} />
        <span role="status">{t([`handbook.doing.${job.step}`, 'handbook.running'])}{job.total !== null && ` · ${t('handbook.progress', { done: job.done, total: job.total })}`}</span>
      </div>
      {unread && <p className="lerr" role="status" data-testid="v85-handbook-run-unread">{t('handbook.runUnread')}</p>}
      <p className="why">{t('handbook.runningNote')}</p>
    </div>
  )
}

/** A run that stopped or lost a step. What each button costs stands beside it, before the press. `same`: going on sends
 * the missing steps only; otherwise it is a new version. */
function Stopped({ job, same, calls, idle, busy, onPress }: { job: HandbookJob; same: boolean; calls: number; idle: boolean; busy: boolean; onPress: (kind: Press) => void }) {
  const { t } = useTranslation('saiShell')
  const ended = job.state === 'DONE' ? (job.status === 'COMPLETE' ? 'claims' : 'partial') : job.state
  // The reasons of a stored version stand with it; the claims are not part of it, so only this line names them.
  const lost = ended === 'partial' ? job.lost.filter((l) => l.step.startsWith('claims:')) : job.lost
  const lines = lost.length ? lost.map((l) => lostLine(t, l)) : job.error ? [whyName(t, job.error)] : []
  return (
    <div className="lconsent" data-testid="v85-handbook-stopped" data-state={job.state}>
      <p role="status">{t(`handbook.ended.${ended}`)}</p>
      {lines.length > 0 && <ul className="hbwhys">{[...new Set(lines)].map((line) => <li key={line}>{line}</li>)}</ul>}
      {idle && <>
        {job.uncertain && <p data-testid="v85-handbook-uncertain">{t('handbook.uncertain')}</p>}
        <p data-testid="v85-handbook-continue-note">{t(same ? 'handbook.continueNote' : 'handbook.continueAsNew', { calls })}</p>
        <div className="opts"><Button variant="primary" data-testid="v85-handbook-continue" disabled={busy} onClick={() => onPress('continue')}>{t('handbook.continue')}</Button></div>
        <p data-testid="v85-handbook-restart-note">{t(same ? 'handbook.restartNote' : 'handbook.againNote', { calls })}</p>
        <div className="opts"><Button data-testid="v85-handbook-restart" disabled={busy} onClick={() => onPress('restart')}>{t(same ? 'handbook.restart' : 'handbook.again')}</Button></div>
      </>}
    </div>
  )
}

/** What a run would send, to which service and in how many calls at most. Nothing leaves before its button. */
function Plan({ preview, standing, busy, onCancel, onSend }: {
  preview: HandbookPreview; standing: StandingState | null; busy: boolean; onCancel: () => void; onSend: (covered: boolean) => void
}) {
  const { t } = useTranslation('saiShell')
  const [agree, setAgree] = useState(false)
  const [shown, setShown] = useState(preview)
  const [changed, setChanged] = useState(false)
  // The tick is for the plan it was given on.
  if (shown !== preview) {
    setShown(preview)
    if (!samePlan(shown, preview)) { setAgree(false); setChanged(true) }
  }
  const cancel = <Button variant="text" disabled={busy} onClick={onCancel}>{t('library.cancel')}</Button>
  if (standing?.paused) return <div><StandingPaused problem={standing.problem} /><div className="opts">{cancel}</div></div>
  const other = Boolean(standing?.provider && standing.provider !== preview.provider)
  const provider = other ? standing?.provider : preview.provider
  const engine = providerName(provider, undefined, other ? null : preview.model)
  const chain = other ? '' : (preview.chain ?? []).map(modelName).filter((name) => name && !engine.includes(name)).join(t('library.listSep'))
  const rows = preview.sources ?? []
  return (
    <div className="lconsent" data-testid="v85-handbook-plan">
      <small>{t(provider === LOCAL ? 'handbook.plan.local' : 'library.consentLeaves')}</small>
      {changed && <p className="lerr" role="status" data-testid="v85-handbook-plan-changed">{t('handbook.plan.changed')}</p>}
      <p data-testid="v85-handbook-plan-engine">
        {t('handbook.plan.engine', { engine: [engine, chain].filter(Boolean).join(' · '), calls: preview.calls })}
      </p>
      <p>{t('handbook.plan.sources', { count: rows.length })}</p>
      <ul className="hbwhys">
        {rows.map((s) => <li key={s.id}>{s.title} · {t(s.shown === 'whole' ? 'handbook.chars.whole' : 'handbook.chars.part', { read: s.chars_read, total: s.chars_total })}</li>)}
      </ul>
      {rows.some((s) => s.shown !== 'whole') && <p data-testid="v85-handbook-plan-partly">{t('handbook.plan.partly')}</p>}
      {!!preview.answers && <p>{t('handbook.plan.answers', { count: preview.answers })}</p>}
      {other && <p>{t('handbook.plan.other')}</p>}
      {standing
        ? <p>{t('handbook.plan.standing')}</p>
        : <label className="tg"><Checkbox data-testid="v85-handbook-agree" checked={agree} onChange={setAgree} /> {t('handbook.plan.agree')}</label>}
      <div className="opts">
        <Button variant="primary" data-testid="v85-handbook-send" disabled={busy || (!standing && !agree)} onClick={() => onSend(Boolean(standing))}>{t('handbook.plan.go')}</Button>
        {cancel}
      </div>
    </div>
  )
}
