/**
 * The region page's own record: every version of its summary, and its claims for the Owner to review (ADR-112).
 * Keyed by region id (SAI-383): a rename keeps both. A claim is in a region when one of its evidence sources is.
 * Reading this page never calls a model. The semantic support check runs only when the Owner sends it.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import {
  RuntimeHttpError, runtimeCancelClaimCheck, runtimeClaimAct, runtimeClaimCheckJob, runtimeClaimCheckState, runtimeClaimVersions, runtimeLibraryClaims, runtimeRegionClaims, runtimeStartClaimCheck, runtimeSummaryVersions,
  type ClaimAction, type ClaimCheckJob, type ClaimCheckKind, type ClaimCheckOutcome, type ClaimCheckRecord, type ClaimCheckState, type ClaimEvidenceView, type ClaimVersionRow, type ClaimIntegrity,
  type ClaimStatus, type SummaryVersion, type TopicClaim,
} from '../../../lib/runtimeApi'
import { MoreHorizontal } from 'lucide-react'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Menu } from '../../../components/Menu'
import { RowButton } from '../../../components/RowButton'
import { Textarea } from '../../../components/Textarea'
import { DEV_MODE } from '../../../lib/devMode'
import { diff } from '../replica/engine'
import { monthDay } from './model'

export function SummaryVersions({ regionId, language, stamp }: { regionId: string | null; language: string; stamp?: string }) {
  const { t } = useTranslation('saiShell')
  const [versions, setVersions] = useState<SummaryVersion[] | null | undefined>(undefined)
  const [sel, setSel] = useState(0)
  useEffect(() => {
    if (!regionId) return
    let live = true
    runtimeSummaryVersions(`region:${regionId}`, language).then(
      (rows) => { if (live) { setVersions(rows); setSel(rows.length) } },
      () => { if (live) setVersions(null) })
    return () => { live = false }
  }, [regionId, language, stamp])

  const body = () => {
    if (!regionId) return <p className="lnone">{t('library.ver.none')}</p>
    if (versions === undefined) return <p className="lnone" role="status">{t('library.ver.loading')}</p>
    if (versions === null) return <p className="lerr" role="alert">{t('library.ver.failed')}</p>
    if (!versions.length) return <p className="lnone">{t('library.ver.none')}</p>
    const cur = versions[sel - 1] ?? versions[versions.length - 1]
    const prev = versions[cur.n - 2]
    return <>
      <div className="opts opts--before" role="group" aria-label={t('library.ver.heading')}>{versions.map((v) => (
        <Button key={v.id} variant="text" aria-pressed={v.n === cur.n} data-testid="v85-version" onClick={() => setSel(v.n)}>
          <b>{t('library.versionN', { n: v.n })}</b><span>{monthDay(v.at)}</span>
        </Button>))}
      </div>
      {prev
        ? <p className="ess" data-testid="v85-version-diff" dangerouslySetInnerHTML={{ __html: diff(prev.text, cur.text) }} />
        : <p className="ess">{cur.text}</p>}
      <p className="why">{prev ? <><b>{t('library.versionRange', { from: prev.n, to: cur.n })}</b>{t('library.ver.whyChanged')}</> : <b>{t('library.ver.first')}</b>}{t(`library.ver.why.${cur.why}`, { defaultValue: cur.why })}</p>
    </>
  }
  return <section className="sec" data-n="lvers" data-testid="v85-versions"><h3>{t('library.ver.heading')}</h3>{body()}</section>
}

/** r3 §5: the Owner actions each status allows. A disputed confirmed claim also takes confirm (still holds). */
const ACTIONS: Record<ClaimStatus, ClaimAction[]> = {
  candidate: ['confirm', 'edit', 'correct', 'reject', 'archive'],
  confirmed: ['correct', 'reject', 'retire', 'archive'],
  rejected: ['correct', 'archive'],
  retired: ['restore', 'correct', 'archive'],
  archived: ['restore'],
}
const actionsFor = (c: TopicClaim): ClaimAction[] =>
  c.status === 'confirmed' && c.review === 'disputed' ? ['confirm', ...ACTIONS.confirmed] : ACTIONS[c.status]
/** Taking no stand is normal: a candidate shows one primary action, a confirmed claim none; the rest sit in a menu.
 * The other statuses are rare and keep their few actions on the card. */
const MENU_STATUS: ClaimStatus[] = ['candidate', 'confirmed']
const PRIMARY: Partial<Record<ClaimStatus, ClaimAction>> = { candidate: 'confirm' }

const ACT_ERRORS = ['stale_version', 'bad_transition', 'duplicate_of', 'text_empty', 'text_too_long']

/** The four counts, never merged: only the first one is support. */
const BUCKETS = [
  ['support_count', 'support'],
  ['quote_only_count', 'quote_only'],
  ['mismatch_count', 'mismatch'],
  ['counter_count', 'counter'],
] as const

function evidenceNote(e: ClaimEvidenceView, t: TFunction): string {
  if (!e.current) return t('library.claim.note.old')
  if (e.quote_check.label !== 'SUPPORTED') return t('library.claim.note.quoteFailed')
  if (e.side === 'counter' && e.model && !e.counted) return t('library.claim.note.modelNotCounter')
  // Why a mismatch is never asked again: the model already answered, or a local check is certain.
  if (e.counted === 'mismatch') return `${t('library.claim.bucket.mismatch')} · ${t(e.model_label ? 'library.claim.note.mismatchModel' : 'library.claim.note.mismatchLocal')}`
  const hit = BUCKETS.find(([, key]) => key === e.counted)
  return hit ? t(`library.claim.bucket.${hit[1]}`) : t('library.claim.note.none')
}

function freshnessText(e: ClaimEvidenceView, t: TFunction): string | null {
  const check = e.source_check
  if (!check || check.state === 'current') return null
  if (check.state === 'unknown') return t('library.claim.freshness.unknown')
  const reason = check.reason ? t(`library.claim.freshness.${check.reason}`) : ''
  return reason ? `${t('library.claim.freshness.needsReview')} · ${reason}` : t('library.claim.freshness.needsReview')
}

/** Why a counter counts: the local check that found the two sides opposite, or the model. */
const COUNTER_BY = new Set(['numbers', 'negation', 'direction', 'unit', 'condition', 'hedge', 'model'])

/** counter_count counts every evidence the store buckets as counter, on either side: a claim's own quote whose
 * wording a check finds opposite counts too. */
const countedCounter = (c: TopicClaim) => [...c.support, ...c.counter].filter((e) => e.counted === 'counter')

/** counter_count counts each source once (independence_key), so the counter side groups quotes by source. */
function bySource(list: ClaimEvidenceView[]): ClaimEvidenceView[][] {
  const groups = new Map<string, ClaimEvidenceView[]>()
  for (const e of list) groups.set(e.ref.independence_key, [...(groups.get(e.ref.independence_key) ?? []), e])
  return [...groups.values()]
}

function CounterBy({ e, testId }: { e: ClaimEvidenceView; testId: string }) {
  const { t } = useTranslation('saiShell')
  return e.set_by && COUNTER_BY.has(e.set_by) ? <small data-testid={testId}>{t(`library.claim.counterBy.${e.set_by}`)}</small> : null
}

function Evidence({ e, title }: { e: ClaimEvidenceView; title: (id: string) => string }) {
  const { t } = useTranslation('saiShell')
  const freshness = freshnessText(e, t)
  return (
    <blockquote data-testid="v85-claim-evidence" data-counted={e.counted ?? ''}>
      <b>{title(e.ref.source_id)}{DEV_MODE && e.ref.source_rev && ` · ${t('library.claim.sourceRev', { rev: e.ref.source_rev.slice(0, 8) })}`}</b>
      {freshness && <span data-testid="v85-claim-freshness">{freshness}</span>}
      {e.ref.quote && t('library.quote', { text: e.ref.quote })}
      <em>{evidenceNote(e, t)}{e.model && ` · ${t('library.claim.checkedBy', { model: e.model })}`}</em>
    </blockquote>
  )
}

/** The claim's earlier wordings and decisions; read only when the Owner opens the evidence. */
function History({ id }: { id: string }) {
  const { t } = useTranslation('saiShell')
  const [rows, setRows] = useState<ClaimVersionRow[] | null | undefined>(undefined)
  useEffect(() => {
    let live = true
    runtimeClaimVersions(id).then((r) => { if (live) setRows(r) }, () => { if (live) setRows(null) })
    return () => { live = false }
  }, [id])
  return <>
    <small>{t('library.claim.historyHead')}</small>
    {rows === undefined ? <p>{t('library.claim.historyLoading')}</p> : rows === null ? <p>{t('library.claim.historyFailed')}</p>
      : rows.map((v) => <p key={v.version} data-testid="v85-claim-version">{t('library.claim.historyRow', { n: v.version, event: t(`library.claim.event.${v.event}`, { defaultValue: v.event }), day: monthDay(v.at), text: v.text })}</p>)}
  </>
}

interface CardProps {
  c: TopicClaim
  title: (id: string) => string
  onDone: (next: TopicClaim) => void
  onStale: () => void
}

function useClaimAct({ c, onDone, onStale }: CardProps) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const act = async (action: ClaimAction, text?: string): Promise<boolean> => {
    setBusy(true); setError(null)
    try {
      onDone(await runtimeClaimAct(c.id, action, c.version, action === 'correct' ? text : undefined))
      return true
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code ?? '' : ''
      setError(ACT_ERRORS.includes(code) ? code : 'failed')
      if (code === 'stale_version' || code === 'bad_transition') onStale()
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, act }
}

function ClaimCard(props: CardProps) {
  const { t } = useTranslation('saiShell')
  const { c, title } = props
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<null | 'correct' | 'edit'>(null)
  const [text, setText] = useState(c.text)
  const { busy, error, act: send } = useClaimAct(props)
  const act = async (action: ClaimAction) => { if (await send(action, text)) setEditing(null) }
  const disputed = c.status === 'confirmed' && c.review === 'disputed'
  // One hint for every confirmed claim with a counter, disputed or not: the decision itself lives in the menu.
  const counterHint = c.status === 'confirmed' && c.counter_count > 0
  const label = (a: ClaimAction) => a === 'confirm' && disputed ? t('library.claim.stillHolds') : t(`library.claim.action.${a}`)
  const pick = (a: ClaimAction) => { if (a === 'correct' || a === 'edit') setEditing(a); else void act(a) }
  const actions = actionsFor(c)
  const inMenu = MENU_STATUS.includes(c.status)
  const primary = inMenu ? actions.filter((a) => a === PRIMARY[c.status]) : actions
  const rest = inMenu ? actions.filter((a) => a !== PRIMARY[c.status]) : []
  const counts = BUCKETS.filter(([field]) => c[field] > 0)
  // The sides follow the counts above: 反例 n lists exactly the n sources counted as counter, whichever list holds them.
  const counter = countedCounter(c)
  const notCounter = [...c.support, ...c.counter].filter((e) => e.counted !== 'counter')
  return (
    <div className={`claim${disputed ? ' red' : c.status === 'candidate' ? ' pencil' : ' ink'}`} data-testid="v85-claim" data-claim-id={c.id} data-status={c.status} data-review={c.review}>
      <p>{c.text}</p>
      <small>{t(`library.claim.status.${c.status}`)} · {t('library.versionN', { n: c.version })}{counterHint && <span data-testid="v85-claim-counter-hint"> · {t('library.claim.hasCounter')}</span>}</small>
      {counts.length > 0 && <small className="lcounts" data-testid="v85-claim-counts">{counts.map(([field, key]) => (
        <span key={key} data-testid={`v85-claim-${key}`}>{t(`library.claim.bucket.${key}`)} {c[field]}</span>))}
      </small>}
      {c.conditions.length > 0 && <small>{t('library.claim.conditions', { list: c.conditions.join(t('library.listSep')) })}</small>}
      {editing
        ? <div className="lconsent">
          <label><small>{t(editing === 'edit' ? 'library.claim.editedWording' : 'library.claim.correctedWording')}</small><Textarea data-testid="v85-claim-text" value={text} maxLength={400} rows={3} onChange={(e) => setText(e.target.value)} /></label>
          <div className="opts">
            <Button variant="primary" disabled={busy} onClick={() => void act(editing)}>{t(editing === 'edit' ? 'library.claim.saveEdit' : 'library.claim.saveNew')}</Button>
            <Button variant="text" onClick={() => { setEditing(null); setText(c.text) }}>{t('library.cancel')}</Button>
          </div>
        </div>
        : <div className="opts">
          {primary.map((a) => (
            <Button key={a} variant={inMenu ? 'primary' : 'secondary'} data-action={a} disabled={busy} onClick={() => pick(a)}>{label(a)}</Button>))}
          {rest.length > 0 && <Menu icon label={t('library.claim.moreActions')} disabled={busy}
            testId="v85-claim-menu" items={rest.map((a) => ({ key: a, label: label(a), onSelect: () => pick(a) }))}>
            <MoreHorizontal size={16} strokeWidth={1.8} aria-hidden />
          </Menu>}
          <Button variant="text" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? t('library.claim.hideEvidence') : t('library.claim.seeEvidence', { count: c.support.length + c.counter.length })}
          </Button>
        </div>}
      {error && <p className="lerr" role="alert">{t(`library.claim.error.${error}`)}</p>}
      {open && <div className="lwhy">
        <small>{t('library.claim.sideSupport')}</small>
        {notCounter.length ? notCounter.map((e) => <Evidence key={e.id} e={e} title={title} />) : <em>{t('library.claim.none')}</em>}
        <small>{t('library.claim.sideCounter')}</small>
        {counter.length ? bySource(counter).map((g) => <div key={g[0].ref.independence_key} data-testid="v85-claim-counter-source">
          {g.map((e) => <div key={e.id}>
            <Evidence e={e} title={title} />
            <CounterBy e={e} testId="v85-claim-counter-by" />
          </div>)}
        </div>) : <em>{t('library.claim.none')}</em>}
        {c.version > 1 && <History id={c.id} />}
      </div>}
    </div>
  )
}

const CHECK_ID: Record<ClaimCheckKind, string> = { support: 'v85-support', contradiction: 'v85-contra' }
const OUTCOMES: ClaimCheckOutcome[] = ['supports', 'not_supported', 'opposite', 'unclear', 'no_answer']
const POLL_MS = 1000

/** Local month/day and time of a stored ISO time. */
function when(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const two = (n: number) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}/${d.getDate()} ${two(d.getHours())}:${two(d.getMinutes())}`
}

/** Scrolls to the claim card and flashes it. False when the claim is not on the page (another status filter). */
export function jumpToClaim(claimId: string): boolean {
  const card = [...document.querySelectorAll<HTMLElement>('[data-testid="v85-claim"]')].find((el) => el.dataset.claimId === claimId)
  if (!card) return false
  card.scrollIntoView?.({ block: 'center' })
  card.classList.remove('flash')
  void card.offsetWidth  // restarts the animation on a second click
  card.classList.add('flash')
  window.setTimeout(() => card.classList.remove('flash'), 1600)
  return true
}

/** The last finished check, kept server side: when, how many were asked, each result and the claim it touches. */
function CheckResult({ rec, kind }: { rec: ClaimCheckRecord; kind: ClaimCheckKind }) {
  const { t } = useTranslation('saiShell')
  const id = CHECK_ID[kind]
  const label = (o: ClaimCheckOutcome) => t(`library.check.outcome.${o}`)
  const list = OUTCOMES.map((o) => [o, rec.results.filter((r) => r.outcome === o).length] as const)
    .filter(([, n]) => n > 0).map(([o, n]) => t('library.check.outcomeN', { label: label(o), count: n })).join(t('library.listSep'))
  const unit = t(`library.check.${kind}.unit`, { count: rec.asked })
  return (
    <div className="lcheck" data-testid={`${id}-result`}>
      <p className="why" data-testid={`${id}-last`}>{rec.asked
        ? t('library.check.last', { when: when(rec.at), count: rec.asked, unit, list })
        : t('library.check.lastNone', { when: when(rec.at), unit })}</p>
      {rec.cancelled && <p className="why" data-testid={`${id}-cancelled`}>{t('library.check.cancelled', { n: rec.calls, total: rec.planned_calls })}</p>}
      {kind === 'contradiction' && !rec.error && !rec.cancelled && !rec.results.some((r) => r.outcome === 'opposite') &&
        <p className="why" data-testid={`${id}-none-found`}>{t('library.check.contradiction.noneFound')}</p>}
      {rec.error && <p className="lerr" role="alert">{rec.asked
        ? t('library.check.stopped', { n: rec.calls, total: rec.planned_calls })
        : t('library.check.error.model_failed')}</p>}
      {rec.results.length > 0 && <>
        <small>{t('library.check.jumpHint')}</small>
        <ul>{rec.results.map((r, i) => (
          <li key={`${r.claim_id}:${i}`}>
            <RowButton className="lcrow" data-testid={`${id}-row`} data-outcome={r.outcome} onClick={() => jumpToClaim(r.claim_id)}>
              <b>{label(r.outcome)}</b><span>{r.text}</span>
            </RowButton>
          </li>))}
        </ul>
      </>}
    </div>
  )
}

function SupportCheck({ regionId, onChecked, kind = 'support' }: { regionId: string; onChecked: () => void; kind?: ClaimCheckKind }) {
  const { t } = useTranslation('saiShell')
  const id = CHECK_ID[kind]
  const [state, setState] = useState<ClaimCheckState | null | undefined>(undefined)
  const [asking, setAsking] = useState(false)
  const [agree, setAgree] = useState(false)
  const [busy, setBusy] = useState(false)
  const [job, setJob] = useState<ClaimCheckJob | null>(null)
  const [stopping, setStopping] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(() => {
    setAgree(false)
    runtimeClaimCheckState(regionId, kind).then((s) => { setState(s); if (s.job) setJob(s.job) }, () => setState(null))
  }, [regionId, kind])
  useEffect(() => { setState(undefined); load() }, [load])
  useEffect(() => {
    if (!job || job.state !== 'running') return
    const timer = window.setTimeout(() => {
      runtimeClaimCheckJob(job.id, kind).then((next) => {
        setJob(next)
        if (next.state === 'running') return
        // A kept run explains a failure in its result box; only a run with no record needs a line here.
        if (next.error && !next.check) setError('failed')
        onChecked()
        load()
      }, (err) => {
        // 404: the runtime restarted and forgot the job; its written answers are in `last`. Another HTTP answer
        // (500, 401, a proxy 502) would come again each poll: stop and say so. A network failure tries again.
        if (!(err instanceof RuntimeHttpError)) setJob({ ...job })
        else if (err.status === 404) { setJob(null); load() } else { setJob(null); setError('failed') }
      })
    }, POLL_MS)
    return () => window.clearTimeout(timer)
  }, [job, kind, onChecked, load])

  const send = async () => {
    const shown = state?.preview
    if (!shown) return
    setBusy(true); setError(null)
    try {
      setJob(await runtimeStartClaimCheck(regionId, shown, kind))
      setAsking(false)
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code ?? '' : ''
      setError(['model_failed', 'consent_mismatch', 'check_running'].includes(code) ? code : 'failed')
      if (code !== 'model_failed') { setAsking(code !== 'check_running'); load() }
    } finally {
      setBusy(false)
    }
  }

  const stop = async (jobId: string) => {
    setStopping(jobId)
    try {
      const next = await runtimeCancelClaimCheck(jobId, kind)
      setJob(next)
      if (next.state !== 'running') { onChecked(); load() }  // it ended before the cancel: nothing left to poll
    } catch (err) {
      setStopping(null)
      if (err instanceof RuntimeHttpError && err.status === 404) { setJob(null); load() }  // the job is gone: nothing runs
      else setError('cancelFailed')
    }
  }

  const shown = state?.preview
  const running = job?.state === 'running' ? job : null
  const nothing = shown?.error === 'nothing_to_check'
  const last = state?.last ?? null
  if (!asking) return (
    <div className="lcheckbox" data-testid={`${id}-box`}>
      <div className="opts">
        <Button data-testid={`${id}-ask`} disabled={nothing || Boolean(running) || state === undefined}
          onClick={() => { setAsking(true); setError(null); load() }}>
          {nothing ? t('library.check.allDone') : shown ? t(`library.check.${kind}.askN`, { count: shown.evidence }) : t(`library.check.${kind}.ask`)}
        </Button>
      </div>
      <p className="why" data-testid={`${id}-explain`}>{t(`library.check.${kind}.explain`)}</p>
      {state === null && <p className="lerr" role="alert">{t('library.check.previewFailed')}</p>}
      {running && <div className="lprog" data-testid={`${id}-progress`} role="status">
        <progress max={Math.max(running.total, 1)} value={running.done} />
        <span>{t('library.check.progress', { n: Math.min(running.done + 1, running.total), total: running.total, seconds: running.elapsed_s })}</span>
      </div>}
      {running && <div className="opts">
        <Button variant="text" data-testid={`${id}-stop`} disabled={stopping === running.id} onClick={() => void stop(running.id)}>
          {stopping === running.id ? t('library.check.stopping') : t('library.cancel')}
        </Button>
      </div>}
      {error && <p className="lerr" role="alert">{t(`library.check.error.${error}`)}</p>}
      {!running && last && <CheckResult rec={last} kind={kind} />}
    </div>
  )
  const body = () => {
    if (state === undefined) return <p className="lnone" role="status">{t('library.check.preparing')}</p>
    if (!shown) return <p className="lerr" role="alert">{t('library.check.previewFailed')}</p>
    if (shown.error === 'no_model') return <p className="why" data-testid={`${id}-nomodel`}>{t('library.check.noModel')}</p>
    if (shown.error === 'nothing_to_check') return <p className="why">{t(`library.check.${kind}.none`)}</p>
    return <>
      <p>{t(`library.check.${kind}.what`, { count: shown.evidence, to: shown.provider ?? '' })}</p>
      <p className="why">{t('library.check.plan', { count: shown.calls, models: shown.models.length ? shown.models.join(' → ') : t('library.check.defaultModel', { provider: shown.provider }), tokens: shown.tokens_est.toLocaleString() })}</p>
      <label className="tg"><Checkbox data-testid={`${id}-agree`} checked={agree} onChange={setAgree} /> {t('library.check.agree', { provider: shown.provider })}</label>
    </>
  }
  const ready = Boolean(shown && shown.ok && agree && !busy)
  return (
    <div className="lconsent" data-testid={`${id}-consent`}>
      <small>{t(`library.check.${kind}.title`)}</small>
      {body()}
      {error && <p className="lerr" role="alert">{t(`library.check.error.${error}`)}</p>}
      <div className="opts">
        <Button variant="primary" data-testid={`${id}-go`} disabled={!ready} onClick={() => void send()}>{busy ? t('library.check.checking') : t('library.check.send')}</Button>
        <Button variant="text" onClick={() => { setAsking(false); setAgree(false) }}>{t('library.cancel')}</Button>
      </div>
    </div>
  )
}

/** A counted counter the Owner has not decided on: a candidate, or a confirmed claim disputed since its review. */
const unresolved = (c: TopicClaim) => c.counter_count > 0 && (c.status === 'candidate' || c.review === 'disputed')

function Contradiction(props: CardProps) {
  const { t } = useTranslation('saiShell')
  const { c, title } = props
  const { busy, error, act } = useClaimAct(props)
  const theirs = countedCounter(c)
  const mine = c.support.filter((e) => e.current && e.quote_check.label === 'SUPPORTED' && e.counted !== 'counter')
  return (
    <div className="claim red" data-testid="v85-contradiction" data-status={c.status}>
      <p>{c.text}</p>
      <small>{t(`library.claim.status.${c.status}`)} · {t('library.claim.counterN', { count: c.counter_count })}{c.conditions.length > 0 && ` · ${t('library.claim.conditions', { list: c.conditions.join(t('library.listSep')) })}`}</small>
      <div className="lwhy">
        <small>{t('library.claim.thisSide')}</small>
        {mine.length ? mine.map((e) => <Evidence key={e.id} e={e} title={title} />) : <em data-testid="v85-contradiction-none">{t('library.claim.none')}</em>}
        <small>{t('library.claim.otherSide')}</small>
        {theirs.map((e) => <div key={e.id}>
          <Evidence e={e} title={title} />
          <CounterBy e={e} testId="v85-contradiction-by" />
          {e.ref.context && e.ref.context.replace(e.ref.quote, '').replace(/[\s。．.!?！？]/g, '') && <small data-testid="v85-contradiction-context">{t('library.claim.context', { text: e.ref.context })}</small>}
        </div>)}
      </div>
      <small>{t('library.claim.decideNote')}</small>
      <div className="opts">
        <Button data-action="confirm" disabled={busy} onClick={() => void act('confirm')}>{t('library.claim.holds')}</Button>
        <Button data-action="reject" disabled={busy} onClick={() => void act('reject')}>{t('library.claim.doesNotHold')}</Button>
      </div>
      {error && <p className="lerr" role="alert">{t(`library.claim.error.${error}`)}</p>}
    </div>
  )
}

function Contradictions({ regionId, claims, title, onDone, onStale }: {
  regionId: string
  claims: TopicClaim[]
  title: (id: string) => string
  onDone: (next: TopicClaim) => void
  onStale: () => void
}) {
  const { t } = useTranslation('saiShell')
  const open = claims.filter(unresolved)
  return (
    <section className="sec" data-n="lcontra" data-testid="v85-contradictions">
      <h3>{t('library.claim.contraHeading')}</h3>
      {open.length
        ? <>
          <p className="why">{t('library.claim.contraNote')}</p>
          {open.map((c) => <Contradiction key={`${c.id}:${c.version}`} c={c} title={title} onDone={onDone} onStale={onStale} />)}
        </>
        : <p className="lnone">{t('library.claim.contraNone')}</p>}
      {claims.length > 0 && <SupportCheck regionId={regionId} onChecked={onStale} kind="contradiction" />}
    </section>
  )
}

export function TopicClaims({ regionId, title, stamp }: { regionId: string | null; title: (id: string) => string; stamp?: string }) {
  const { t } = useTranslation('saiShell')
  const [all, setAll] = useState(false)
  const [data, setData] = useState<{ claims: TopicClaim[]; integrity: ClaimIntegrity } | null | undefined>(undefined)
  const latest = useRef(0)
  const load = useCallback(() => {
    if (!regionId) return
    const mine = ++latest.current
    runtimeRegionClaims(regionId, all).then((d) => { if (mine === latest.current) setData(d) }, () => { if (mine === latest.current) setData(null) })
  }, [regionId, all])
  useEffect(() => { load() }, [load, stamp])
  const replace = (next: TopicClaim) => setData((prev) => prev && { ...prev, claims: prev.claims.map((c) => c.id === next.id ? next : c) })

  const head = <h3>{t('library.claim.heading')}</h3>
  if (!regionId) return <section className="sec" data-n="lclaims" data-testid="v85-claims">{head}<p className="lnone">{t('library.claim.noneYet')}</p></section>
  if (data === undefined) return <section className="sec" data-n="lclaims" data-testid="v85-claims">{head}<p className="lnone" role="status">{t('library.claim.loading')}</p></section>
  if (data === null) return <section className="sec" data-n="lclaims" data-testid="v85-claims">{head}<p className="lerr" role="alert">{t('library.claim.failed')}</p><div className="opts"><Button onClick={load}>{t('library.retry')}</Button></div></section>
  const lost = data.integrity.skipped_lines + data.integrity.invalid_ops
  return (<>
    <Contradictions regionId={regionId} claims={data.claims} title={title} onDone={replace} onStale={load} />
    <section className="sec" data-n="lclaims" data-testid="v85-claims">
      {head}
      <p className="why">{t('library.claim.supportNote')}</p>
      {lost > 0 && <p className="lerr" role="status">{t('library.claim.lost', { count: lost })}</p>}
      {data.claims.length
        ? data.claims.map((c) => <ClaimCard key={`${c.id}:${c.version}`} c={c} title={title} onDone={replace} onStale={load} />)
        : <p className="lnone">{all ? t('library.claim.noneAll') : t('library.claim.noneOpen')}</p>}
      <div className="opts">
        <Button variant="text" data-testid="v85-claims-all" aria-pressed={all} onClick={() => setAll(!all)}>
          {all ? t('library.claim.onlyOpen') : t('library.claim.showAll')}
        </Button>
      </div>
      {data.claims.length > 0 && <SupportCheck regionId={regionId} onChecked={load} />}
    </section>
  </>)
}

/** File-library claim list so every claim, research saves included, can be confirmed or rejected (SAI-320). */
export function LibraryClaims({ title, stamp }: { title: (id: string) => string; stamp?: string }) {
  const { t } = useTranslation('saiShell')
  const [all, setAll] = useState(false)
  const [data, setData] = useState<{ claims: TopicClaim[]; integrity: ClaimIntegrity } | null | undefined>(undefined)
  const latest = useRef(0)
  const load = useCallback(() => {
    const mine = ++latest.current
    runtimeLibraryClaims(all).then((d) => { if (mine === latest.current) setData(d) }, () => { if (mine === latest.current) setData(null) })
  }, [all])
  useEffect(() => { load() }, [load, stamp])
  const replace = (next: TopicClaim) => setData((prev) => prev && { ...prev, claims: prev.claims.map((c) => c.id === next.id ? next : c) })
  const head = <h3>{t('library.claim.libraryHeading')}</h3>
  if (data === undefined) {
    return <section className="sec" data-n="llibclaims" data-testid="v85-library-claims">{head}<p className="lnone" role="status">{t('library.claim.loading')}</p></section>
  }
  if (data === null) {
    return (
      <section className="sec" data-n="llibclaims" data-testid="v85-library-claims">
        {head}
        <p className="lerr" role="alert">{t('library.claim.failed')}</p>
        <div className="opts"><Button onClick={load}>{t('library.retry')}</Button></div>
      </section>
    )
  }
  const integrity = data.integrity ?? { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 }
  const lost = integrity.skipped_lines + integrity.invalid_ops
  return (
    <section className="sec" data-n="llibclaims" data-testid="v85-library-claims">
      {head}
      <p className="why">{t('library.claim.libraryNote')}</p>
      {lost > 0 && <p className="lerr" role="status">{t('library.claim.lost', { count: lost })}</p>}
      {data.claims.length
        ? data.claims.map((c) => <ClaimCard key={`${c.id}:${c.version}`} c={c} title={title} onDone={replace} onStale={load} />)
        : <p className="lnone">{all ? t('library.claim.noneAll') : t('library.claim.noneOpen')}</p>}
      <div className="opts">
        <Button variant="text" data-testid="v85-library-claims-all" aria-pressed={all} onClick={() => setAll(!all)}>
          {all ? t('library.claim.onlyOpen') : t('library.claim.showAll')}
        </Button>
      </div>
    </section>
  )
}
