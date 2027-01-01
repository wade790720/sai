/**
 * The region page's own record: every version of its summary, and its claims (ADR-112, ADR-137).
 * Keyed by region id (SAI-383): a rename keeps both. A claim is in a region when one of its evidence sources is.
 * No claim asks to be confirmed: the person takes a wrong one away. The only question is two sources that a model
 * read as opposite. Reading this page never calls a model; the checks run only when the Owner sends them.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import {
  RuntimeHttpError, runtimeCancelClaimCheck, runtimeClaimAct, runtimeClaimCheckJob, runtimeClaimCheckState, runtimeClaimVersions, runtimeLibraryClaims, runtimeRegionClaims, runtimeStartClaimCheck, runtimeSummaryVersions,
  type ClaimAction, type ClaimCheckJob, type ClaimCheckKind, type ClaimCheckOutcome, type ClaimCheckRecord, type ClaimCheckState, type ClaimEvidenceView, type ClaimVersionRow, type ClaimIntegrity,
  type ClaimStatus, type SummaryVersion, type TopicClaim,
} from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Link } from '../../../components/Link'
import { Menu } from '../../../components/Menu'
import { RowButton } from '../../../components/RowButton'
import { Textarea } from '../../../components/Textarea'
import { DEV_MODE } from '../../../lib/devMode'
import { diff } from '../replica/diff'
import { KeptScope, keepLeft, useKeptFlag, useKeptKey, useReturnToLeft } from './kept'
import { monthDay, plainEssence, sourceRoute } from './model'
import { modelName, providerName, whereTo } from '../../../lib/engineName'
import { EssenceProse } from './EssenceProse'
import { useJobPoll } from './useJobPoll'

export function SummaryVersions({ regionId, language, stamp }: { regionId: string | null; language: string; stamp?: string }) {
  const { t } = useTranslation('saiShell')
  const [versions, setVersions] = useState<SummaryVersion[] | null | undefined>(undefined)
  const [sel, setSel] = useState(0)
  useEffect(() => {
    if (!regionId) return
    let live = true
    runtimeSummaryVersions(`region:${regionId}`, language).then(
      (rows) => { if (live) { setVersions(rows); setSel(rows.at(-1)?.n ?? 0) } },
      () => { if (live) setVersions(null) })
    return () => { live = false }
  }, [regionId, language, stamp])

  // A version that is not shown now leaves a gap in the numbers.
  const place = versions?.findIndex((v) => v.n === sel) ?? -1
  const cur = versions?.at(place)
  const prev = place > 0 ? versions?.[place - 1] : undefined
  const before = prev && plainEssence(prev.text)
  const after = cur && plainEssence(cur.text)
  const changed = useMemo(() => (before !== undefined && after !== undefined ? diff(before, after) : ''), [before, after])
  if (!regionId || versions === undefined || (versions && !cur)) return null
  const body = () => {
    if (versions === null || !cur) return <p className="lerr" role="alert">{t('library.ver.failed')}</p>
    return <>
      <div className="opts opts--before" role="group" aria-label={t('library.ver.heading')}>{versions.map((v) => (
        <Button key={v.id} variant="text" aria-pressed={v.n === cur.n} data-testid="v85-version" onClick={() => setSel(v.n)}>
          <b>{t('library.versionN', { n: v.n })}</b><span>{monthDay(v.at)}</span>
        </Button>))}
      </div>
      {prev
        ? <p className="ess" data-testid="v85-version-diff" dangerouslySetInnerHTML={{ __html: changed }} />
        : <EssenceProse text={cur.text} />}
      <p className="why">{prev ? <><b>{t('library.versionRange', { from: prev.n, to: cur.n })}</b>{t('library.ver.whyChanged')}</> : cur.n === 1 && <b>{t('library.ver.first')}</b>}{t(`library.ver.why.${cur.why}`, { defaultValue: cur.why })}</p>
    </>
  }
  return <section className="sec" data-n="lvers" data-testid="v85-versions"><h3>{t('library.ver.heading')}</h3>{body()}</section>
}

/** What 詳細資料 offers. A live claim also has 不對 in plain sight. */
const ACTIONS: Record<ClaimStatus, ClaimAction[]> = {
  candidate: ['correct', 'archive'],
  confirmed: ['correct', 'retire', 'archive'],
  rejected: ['correct', 'archive'],
  retired: ['restore', 'correct', 'archive'],
  archived: ['restore'],
}
const LIVE: ClaimStatus[] = ['candidate', 'confirmed']

const ACT_ERRORS = ['stale_version', 'bad_transition', 'duplicate_of', 'text_empty', 'text_too_long']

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
  if (e.counted === 'mismatch') return `${t('library.claim.bucket.mismatch')} · ${t(`library.claim.note.${e.set_by === 'source' ? 'mismatchSource' : e.model_label ? 'mismatchModel' : 'mismatchLocal'}`)}`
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

const evidenceOf = (c: TopicClaim) => [...c.support, ...c.counter]

function bySource(list: ClaimEvidenceView[]): ClaimEvidenceView[][] {
  const groups = new Map<string, ClaimEvidenceView[]>()
  for (const e of list) groups.set(e.ref.independence_key, [...(groups.get(e.ref.independence_key) ?? []), e])
  return [...groups.values()]
}

/** The titles of the sources the claim was read from. Research evidence names web pages, kept in 詳細資料. */
function sourceNames(claims: TopicClaim[], title: (id: string) => string): string[] {
  const read = claims.flatMap((c) => c.support).filter((e) => e.current && e.ref.origin !== 'research').map((e) => e.ref.source_id)
  return [...new Set(read.filter((id) => title(id) !== id).map(title))]
}

/** True when a model read the claim's quotes and none of them says it. */
const notInQuotes = (c: TopicClaim) => !c.support_count && !c.quote_only_count &&
  c.support.some((e) => e.current && e.model_label && e.set_by !== 'source' && (e.counted === 'mismatch' || e.counted === 'counter'))

/** Opens the source at the quoted passage. */
function EvidenceSource({ e, title }: { e: ClaimEvidenceView; title: (id: string) => string }) {
  const { t } = useTranslation('saiShell')
  const key = useKeptKey(e.id)
  const found = title(e.ref.source_id)
  // Research evidence names a web page, not a source of the Library. Without an address it holds an internal code.
  if (e.ref.origin === 'research') return /^https?:/.test(found) ? found : t('library.crumb.source')
  const listed = found !== e.ref.source_id
  const name = listed ? found : t('library.crumb.source')
  // Without a recorded version the runtime cannot say that a source is gone, so only a listed one is a link.
  if (e.source_check?.reason === 'source_missing' || (e.source_check?.state === 'unknown' && !listed)) return name
  return <Link data-go={sourceRoute(e.ref.source_id, e.ref.segment_id)} data-kept={key} onClick={(event) => keepLeft(key, event.currentTarget)}>{name}</Link>
}

function Evidence({ e, title }: { e: ClaimEvidenceView; title: (id: string) => string }) {
  const { t } = useTranslation('saiShell')
  const freshness = freshnessText(e, t)
  return (
    <blockquote data-testid="v85-claim-evidence" data-counted={e.counted ?? ''}>
      <b><EvidenceSource e={e} title={title} />{DEV_MODE && e.ref.source_rev && ` · ${t('library.claim.sourceRev', { rev: e.ref.source_rev.slice(0, 8) })}`}</b>
      {freshness && <span data-testid="v85-claim-freshness">{freshness}</span>}
      {e.ref.quote && t('library.quote', { text: e.ref.quote })}
      <em>{evidenceNote(e, t)}{modelName(e.model) && ` · ${t('library.claim.checkedBy', { model: modelName(e.model) })}`}</em>
    </blockquote>
  )
}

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
  onDone: (now: TopicClaim, action: ClaimAction) => void
  onStale: () => void
  /** The other wordings of the same claim. */
  wordings?: TopicClaim[]
  /** This card is one of those other wordings. */
  folded?: boolean
}

function useClaimAct({ c, onDone, onStale }: Pick<CardProps, 'c' | 'onDone' | 'onStale'>) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const act = async (action: ClaimAction, text?: string): Promise<boolean> => {
    setBusy(true); setError(null)
    try {
      onDone(await runtimeClaimAct(c.id, action, c.version, text), action)
      return true
    } catch (err) {
      const code = errorCode(err)
      setError(ACT_ERRORS.includes(code) ? code : 'failed')
      if (code === 'stale_version' || code === 'bad_transition') onStale()
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, act }
}

/** 不對 takes every wording of the claim away, so the button says how many. */
function RejectLabel({ wordings }: { wordings: number }) {
  const { t } = useTranslation('saiShell')
  return wordings > 1 ? t('library.claim.rejectAll', { count: wordings }) : t('library.claim.action.reject')
}

/** Moves the focus once the list is read again, because the pressed button is gone: to the first match of the selector, else to the heading. */
function useFocusNext(read: unknown) {
  const ref = useRef<HTMLElement>(null)
  const next = useRef<string | null>(null)
  useEffect(() => {
    if (next.current === null || !ref.current) return
    const target = ref.current.querySelector<HTMLElement>(next.current) ?? ref.current.querySelector('h3')
    next.current = null
    target?.focus()
  }, [read])
  const focusNext = useCallback((selector: string) => { next.current = selector }, [])
  return { ref, focusNext }
}

function ClaimCard(props: CardProps) {
  const { t } = useTranslation('saiShell')
  const { c, title, wordings = [], folded = false } = props
  const [open, setOpen] = useKeptFlag(`claim:${c.id}`)
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(c.text)
  const { busy, error, act } = useClaimAct(props)
  const names = sourceNames([c, ...wordings], title)
  const origin = c.status !== 'candidate' ? t(`library.claim.status.${c.status}`)
    : names.length ? t('library.claim.from', { list: names.map((name) => t('library.claim.book', { name })).join(t('library.listSep')) }) : ''
  const counts = BUCKETS.filter(([field]) => c[field] > 0)
  const counter = evidenceOf(c).filter((e) => e.counted === 'counter')
  const notCounter = evidenceOf(c).filter((e) => e.counted !== 'counter')
  return (
    <div className={`claim lclaim${c.status === 'candidate' ? ' pencil' : ' ink'}`} data-testid="v85-claim" data-claim-id={c.id} data-wordings={wordings.map((w) => w.id).join(' ')} data-status={c.status} data-review={c.review} tabIndex={-1}>
      <p>{c.text}</p>
      {origin && <small data-testid="v85-claim-origin">{origin}</small>}
      {wordings.length > 0 && !open && <small data-testid="v85-claim-more-wordings">{t('library.claim.otherWordings', { count: wordings.length })}</small>}
      {notInQuotes(c) && <small data-testid="v85-claim-not-in-quotes">{t('library.claim.notInQuotes')}</small>}
      {editing
        ? <div className="lconsent">
          <label><small>{t('library.claim.correctedWording')}</small><Textarea data-testid="v85-claim-text" value={text} maxLength={400} rows={3} onChange={(e) => setText(e.target.value)} /></label>
          <div className="opts">
            <Button variant="primary" disabled={busy} onClick={() => void act('correct', text).then((saved) => { if (saved) setEditing(false) })}>{t('library.claim.saveNew')}</Button>
            <Button variant="text" onClick={() => { setEditing(false); setText(c.text) }}>{t('library.cancel')}</Button>
          </div>
        </div>
        : <div className="opts">
          {LIVE.includes(c.status) && <Button data-action="reject" disabled={busy} onClick={() => void act('reject')}><RejectLabel wordings={wordings.length + 1} /></Button>}
          {folded && <Button data-action="split" disabled={busy} onClick={() => void act('split')}>{t('library.claim.action.split')}</Button>}
          <Button variant="text" data-action="evidence" aria-expanded={open} onClick={() => setOpen(!open)}>{t(open ? 'library.claim.hideDetails' : 'library.claim.details')}</Button>
        </div>}
      {error && <p className="lerr" role="alert">{t(`library.claim.error.${error}`)}</p>}
      {open && <div className="lwhy" data-testid="v85-claim-details">
        <small>{t(`library.claim.status.${c.status}`)} · {t('library.versionN', { n: c.version })}</small>
        {counts.length > 0 && <small className="lcounts" data-testid="v85-claim-counts">{counts.map(([field, key]) => (
          <span key={key} data-testid={`v85-claim-${key}`}>{t(`library.claim.bucket.${key}`)} {c[field]}</span>))}
        </small>}
        {c.conditions.length > 0 && <small>{t('library.claim.conditions', { list: c.conditions.join(t('library.listSep')) })}</small>}
        <small>{t('library.claim.sideSupport')}</small>
        {notCounter.length ? notCounter.map((e) => <Evidence key={e.id} e={e} title={title} />) : <em>{t('library.claim.none')}</em>}
        <small>{t('library.claim.sideCounter')}</small>
        {counter.length ? bySource(counter).map((g) => <div key={g[0].ref.independence_key} data-testid="v85-claim-counter-source">
          {g.map((e) => <Evidence key={e.id} e={e} title={title} />)}
        </div>) : <em>{t('library.claim.none')}</em>}
        {c.version > 1 && <History id={c.id} />}
        {wordings.length > 0 && <div data-testid="v85-claim-wordings">
          <small>{t('library.claim.otherWordings', { count: wordings.length })}</small>
          {wordings.map((w) => <ClaimCard key={`${w.id}:${w.version}`} {...props} c={w} wordings={[]} folded />)}
        </div>}
        <div className="opts"><Menu label={t('library.claim.moreActions')} disabled={busy} testId="v85-claim-menu"
          items={ACTIONS[c.status].map((a) => ({ key: a, label: t(`library.claim.action.${a}`), onSelect: () => { if (a === 'correct') setEditing(true); else void act(a) } }))}>
          {t('library.claim.moreActions')}
        </Menu></div>
      </div>}
    </div>
  )
}

const errorCode = (err: unknown) => (err instanceof RuntimeHttpError ? err.code ?? '' : '')

const CHECK_ID: Record<ClaimCheckKind, string> = { support: 'v85-support', contradiction: 'v85-contra' }
const OUTCOMES: ClaimCheckOutcome[] = ['supports', 'not_supported', 'opposite', 'same', 'different', 'unclear', 'no_answer']
const POLL_MS = 1000

function when(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const two = (n: number) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}/${d.getDate()} ${two(d.getHours())}:${two(d.getMinutes())}`
}

function jumpToClaim(claimId: string): boolean {
  const card = [...document.querySelectorAll<HTMLElement>('[data-testid="v85-claim"]')].find((el) => el.dataset.claimId === claimId || el.dataset.wordings?.split(' ').includes(claimId))
  if (!card) return false
  card.scrollIntoView?.({ block: 'center' })
  card.classList.remove('flash')
  void card.offsetWidth  // restarts the animation on a second click
  card.classList.add('flash')
  window.setTimeout(() => card.classList.remove('flash'), 1600)
  return true
}

function CheckResult({ rec, kind }: { rec: ClaimCheckRecord; kind: ClaimCheckKind }) {
  const { t } = useTranslation('saiShell')
  const id = CHECK_ID[kind]
  const label = (o: ClaimCheckOutcome) => t(`library.check.outcome.${o}`)
  const list = OUTCOMES.map((o) => [o, rec.results.filter((r) => r.outcome === o).length] as const)
    .filter(([, n]) => n > 0).map(([o, n]) => t('library.check.outcomeN', { label: label(o), count: n })).join(t('library.listSep'))
  const unit = t(`library.check.${kind}.unit`, { count: rec.asked })
  const noLabel = rec.error === 'EMPTY_ANSWER' || rec.error === 'not_json'
  const ownText = ({ named_too_many: 'named_too_many', host_changed: 'host_changed', collection_busy: 'record_taken' } as Record<string, string>)[rec.error ?? '']
  return (
    <div className="lcheck" data-testid={`${id}-result`}>
      <p className="why" data-testid={`${id}-last`}>{rec.asked
        ? t('library.check.last', { when: when(rec.at), count: rec.asked, unit, list })
        : t('library.check.lastNone', { when: when(rec.at), unit })}</p>
      {rec.cancelled && <p className="why" data-testid={`${id}-cancelled`}>{t('library.check.cancelled', { n: rec.calls, total: rec.planned_calls })}</p>}
      {kind === 'contradiction' && !rec.error && !rec.cancelled && !rec.not_checked && !rec.results.some((r) => r.outcome === 'opposite') &&
        <p className="why" data-testid={`${id}-none-found`}>{t('library.check.contradiction.noneFound')}</p>}
      {rec.error && !(rec.labelled && noLabel) && <p className="lerr" role="alert">{ownText
        ? t(`library.check.error.${ownText}`)
        : rec.labelled
          ? t('library.check.stopped', { n: rec.calls, total: rec.planned_calls })
          : t('library.check.error.model_failed')}</p>}
      {Boolean(rec.not_checked) && <p className="why" role="status" data-testid={`${id}-not-checked`}>{t('library.check.notChecked', { count: rec.not_checked, unit: t(`library.check.${kind}.unit`, { count: rec.not_checked }) })}</p>}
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
  const [unread, setUnread] = useState('')
  const [asking, setAsking] = useState(false)
  const [agree, setAgree] = useState(false)
  const [busy, setBusy] = useState(false)
  const [job, setJob] = useState<ClaimCheckJob | null>(null)
  const [stopping, setStopping] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const fetchState = useCallback(() => {
    runtimeClaimCheckState(regionId, kind).then((s) => { setState(s); if (s.job) setJob(s.job) }, (err) => { setUnread(errorCode(err)); setState(null) })
  }, [regionId, kind])
  const load = useCallback(() => {
    setAgree(false)
    fetchState()
  }, [fetchState])
  useEffect(() => { fetchState() }, [fetchState])
  useJobPoll(job, (jobId) => runtimeClaimCheckJob(jobId, kind), {
    every: POLL_MS, running: (j) => j.state === 'running', setJob,
    onDone: (j) => {
      if (j.error && !j.check) setError('failed')
      onChecked()
      load()
    },
    onStop: (gone) => { if (gone) load(); else setError('failed') },
  })

  const send = async () => {
    const shown = state?.preview
    if (!shown) return
    setBusy(true); setError(null)
    try {
      setJob(await runtimeStartClaimCheck(regionId, shown, kind))
      setAsking(false)
    } catch (err) {
      const code = errorCode(err)
      setError(['model_failed', 'consent_mismatch', 'check_running', 'collection_busy'].includes(code) ? code : 'failed')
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
      if (next.state !== 'running') { onChecked(); load() }
    } catch (err) {
      setStopping(null)
      if (err instanceof RuntimeHttpError && err.status === 404) { setJob(null); load() }
      else setError('cancelFailed')
    }
  }

  const shown = state?.preview
  const to = providerName(shown?.provider, undefined, shown?.models[0], shown?.local)
  const running = job?.state === 'running' ? job : null
  const nothing = shown?.error === 'nothing_to_check'
  const last = state?.last ?? null
  const noPreview = <p className="lerr" role="alert">{t(unread === 'collection_busy' ? 'library.check.error.collection_busy' : 'library.check.previewFailed')}</p>
  const held = shown && shown.held_back > 0 && (kind === 'support' || nothing) && <p className="why" data-testid={`${id}-held`}>{t('library.check.heldBack', { count: shown.held_back })}</p>
  // The line in place of the preview already gives this reason.
  const problem = error && !(state === null && error === unread) && <p className="lerr" role="alert">{t(`library.check.error.${error}`)}</p>
  if (!asking) return (
    <div className="lcheckbox" data-testid={`${id}-box`}>
      <div className="opts">
        <Button data-testid={`${id}-ask`} disabled={nothing || Boolean(running) || state === undefined}
          onClick={() => { setAsking(true); setError(null); load() }}>
          {nothing && !held ? t('library.check.allDone') : shown && !nothing ? t(`library.check.${kind}.askN`, { count: shown.evidence }) : t(`library.check.${kind}.ask`)}
        </Button>
      </div>
      <p className="why" data-testid={`${id}-explain`}>{t(`library.check.${kind}.explain`)}</p>
      {held}
      {state === null && noPreview}
      {running && <div className="lprog" data-testid={`${id}-progress`} role="status">
        <progress max={Math.max(running.total, 1)} value={running.done} />
        <span>{t('library.check.progress', { n: Math.min(running.done + 1, running.total), total: running.total, seconds: running.elapsed_s })}</span>
      </div>}
      {running && <div className="opts">
        <Button variant="text" data-testid={`${id}-stop`} disabled={stopping === running.id} onClick={() => void stop(running.id)}>
          {stopping === running.id ? t('library.check.stopping') : t('library.cancel')}
        </Button>
      </div>}
      {problem}
      {!running && last && <CheckResult rec={last} kind={kind} />}
    </div>
  )
  const body = () => {
    if (state === undefined) return <p className="lnone" role="status">{t('library.check.preparing')}</p>
    if (!shown) return noPreview
    if (shown.error === 'no_model') return <p className="why" data-testid={`${id}-nomodel`}>{t('library.check.noModel')}</p>
    if (nothing) return held || <p className="why">{t(`library.check.${kind}.none`)}</p>
    return <>
      <p>{t(`library.check.${kind}.what`, { count: shown.evidence, to })}</p>
      {shown.asked_again > 0 && <p className="why" data-testid={`${id}-again`}>{t('library.check.again', { count: shown.asked_again })}</p>}
      {held}
      <p className="why">{t('library.check.plan', { count: shown.calls, models: shown.models.map(modelName).filter(Boolean).join(' → ') || t('library.check.defaultModel', { provider: to }), tokens: shown.tokens_est.toLocaleString() })}</p>
      <label className="tg"><Checkbox data-testid={`${id}-agree`} checked={agree} onChange={setAgree} /> {t('library.check.agree', { provider: to })}</label>
    </>
  }
  const ready = Boolean(shown && shown.ok && agree && !busy)
  return (
    <div className="lconsent" data-testid={`${id}-consent`}>
      <small data-testid={`${id}-where`}>{t(`library.check.${kind}.title`)}{shown?.ok && ` · ${whereTo(shown.local)}`}</small>
      {body()}
      {problem}
      <div className="opts">
        <Button variant="primary" data-testid={`${id}-go`} disabled={!ready} onClick={() => void send()}>{busy ? t('library.check.checking') : t('library.check.send')}</Button>
        <Button variant="text" onClick={() => { setAsking(false); setAgree(false) }}>{t('library.cancel')}</Button>
      </div>
    </div>
  )
}

/** One question at a time: what each of the two sources says, and whether the claim Sai kept is right. */
function Question({ asked, kept, wordings, title, onDone, onStale, children }: {
  asked: TopicClaim
  /** The listed claim that `asked` is a wording of. The answer goes to it, so every wording goes along. */
  kept: TopicClaim
  /** How many wordings `kept` stands for. */
  wordings: number
  title: (id: string) => string
  onDone: () => void
  onStale: () => void
  children?: ReactNode
}) {
  const { t } = useTranslation('saiShell')
  // Confirming a claim that is confirmed and not disputed writes nothing, so then the wording in question takes the answer.
  const settled = kept.status === 'confirmed' && kept.review !== 'disputed'
  const right = useClaimAct({ c: settled ? asked : kept, onDone, onStale })
  const wrong = useClaimAct({ c: kept, onDone, onStale })
  const busy = right.busy || wrong.busy
  const error = right.error || wrong.error
  const sides = [asked.question?.said, asked.question?.against].map((id) => evidenceOf(asked).find((e) => e.id === id))
  return (
    <div className="claim red" data-testid="v85-contradiction" data-claim-id={asked.id} tabIndex={-1}>
      {sides.map((e) => e && <blockquote key={e.id} data-testid="v85-contradiction-side">
        <b><EvidenceSource e={e} title={title} /></b>{t('library.claim.says', { text: e.ref.quote })}
      </blockquote>)}
      <small>{t('library.claim.asks', { text: kept.text })}</small>
      <div className="opts">
        <Button data-action="confirm" disabled={busy} onClick={() => void right.act('confirm')}>{t('library.claim.right')}</Button>
        <Button data-action="reject" disabled={busy} onClick={() => void wrong.act('reject')}><RejectLabel wordings={wordings} /></Button>
        {children}
      </div>
      {error && <p className="lerr" role="alert">{t(`library.claim.error.${error}`)}</p>}
    </div>
  )
}

function OpenQuestion({ open, claims, title, onDone, onStale }: { open: TopicClaim[]; claims: TopicClaim[]; title: (id: string) => string; onDone: () => void; onStale: () => void }) {
  const { t } = useTranslation('saiShell')
  const [at, setAt] = useState(0)
  const asked = open[at % open.length]
  const kept = claims.find((c) => c.id === asked.fold_into) ?? asked
  return <>
    <p className="why">{t('library.claim.contraNote')}{open.length > 1 && ` ${t('library.claim.contraPair', { n: (at % open.length) + 1, total: open.length })}`}</p>
    <Question key={asked.id} asked={asked} kept={kept} wordings={claims.filter((c) => c.fold_into === kept.id).length + 1} title={title} onDone={onDone} onStale={onStale}>
      {open.length > 1 && <Button variant="text" data-testid="v85-contradiction-next" onClick={() => setAt(at + 1)}>{t('library.claim.later')}</Button>}
    </Question>
  </>
}

function Contradictions({ regionId, stamp, claims, title, onStale }: {
  regionId: string
  stamp?: string
  claims: TopicClaim[]
  title: (id: string) => string
  onStale: () => void
}) {
  const { t } = useTranslation('saiShell')
  const open = claims.filter((c) => c.question)
  const { ref, focusNext } = useFocusNext(claims)
  const done = () => { focusNext('[data-testid="v85-contradiction"]'); onStale() }
  if (!claims.length) return null
  return (
    <section className="sec" data-n="lcontra" data-testid="v85-contradictions" ref={ref}>
      <h3 tabIndex={-1}>{t('library.claim.contraHeading')}</h3>
      {open.length
        ? <OpenQuestion open={open} claims={claims} title={title} onDone={done} onStale={onStale} />
        : <p className="lnone">{t('library.claim.contraNone')}</p>}
      <SupportCheck key={`${regionId}|${stamp}`} regionId={regionId} onChecked={onStale} kind="contradiction" />
    </section>
  )
}

type ClaimRows = { claims: TopicClaim[]; integrity: ClaimIntegrity; hidden?: number }

function useClaimList(fetch: ((all: boolean) => Promise<ClaimRows>) | null, list: string, stamp?: string) {
  const [all, setAll] = useKeptFlag(`all:${list}`)
  const [data, setData] = useState<ClaimRows | null | undefined>(undefined)
  const latest = useRef(0)
  const load = useCallback(() => {
    if (!fetch) return
    const mine = ++latest.current
    fetch(all).then((d) => { if (mine === latest.current) setData(d) }, () => { if (mine === latest.current) setData(null) })
  }, [fetch, all])
  useEffect(() => { load() }, [load, stamp])
  useReturnToLeft(Boolean(data))
  return { all, setAll, data, load }
}

function groupClaims(claims: TopicClaim[]): { head: TopicClaim; rest: TopicClaim[] }[] {
  const byId = new Map(claims.map((c) => [c.id, c]))
  const restOf = new Map<string, TopicClaim[]>()
  const hidden = new Set<string>()
  for (const claim of claims) {
    const head = claim.fold_into
    if (head && head !== claim.id && byId.has(head)) {
      hidden.add(claim.id)
      restOf.set(head, [...(restOf.get(head) ?? []), claim])
    }
  }
  return claims.filter((claim) => !hidden.has(claim.id)).map((claim) => ({ head: claim, rest: restOf.get(claim.id) ?? [] }))
}

function ClaimList({ list, n, testId, heading, note, allTestId, title, limit, children }: {
  list: ReturnType<typeof useClaimList>
  n: string
  testId: string
  heading: 'library.claim.heading' | 'library.claim.libraryHeading'
  note: string
  allTestId: string
  title: (id: string) => string
  limit?: number
  children?: ReactNode
}) {
  const { t } = useTranslation('saiShell')
  const [more, setMore] = useKeptFlag('more')
  const [removed, setRemoved] = useState('')
  const { all, setAll, data, load } = list
  const { ref, focusNext } = useFocusNext(data)
  const head = <h3>{t(heading)}</h3>
  const counted = heading === 'library.claim.heading' ? 'library.claim.headingN' : 'library.claim.libraryHeadingN'
  if (data === undefined) return <section className="sec" data-n={n} data-testid={testId}>{head}<p className="lnone" role="status">{t('library.claim.loading')}</p></section>
  if (data === null) {
    return (
      <section className="sec" data-n={n} data-testid={testId}>
        {head}
        <p className="lerr" role="alert">{t('library.claim.failed')}</p>
        <div className="opts"><Button onClick={load}>{t('library.retry')}</Button></div>
      </section>
    )
  }
  const integrity = data.integrity ?? { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 }
  const lost = integrity.skipped_lines + integrity.invalid_ops
  const groups = groupClaims(data.claims)
  const shown = more || limit === undefined ? groups.length : limit
  const done = (now: TopicClaim, at: number, action: ClaimAction) => {
    setRemoved(now.status === 'rejected' ? now.text : '')
    const to = action === 'split' ? now.id : now.id === groups[at].head.id ? groups[at + 1]?.head.id : groups[at].head.id
    if (action === 'reject' || action === 'split') focusNext(`[data-claim-id="${to}"]`)
    load()
  }
  return (
    <section className="sec" data-n={n} data-testid={testId} ref={ref}>
      <h3 tabIndex={-1}>{groups.length ? t(counted, { count: groups.length }) : t(heading)}</h3>
      <p className="why">{note}</p>
      <div role="status" data-testid={`${testId}-removed`}>{removed && <p className="why">{t('library.claim.removed', { text: removed })}</p>}</div>
      {lost > 0 && <p className="lerr" role="status">{t('library.claim.lost', { count: lost })}</p>}
      {groups.length
        ? groups.slice(0, shown).map((group, at) => (
          <ClaimCard key={`${group.head.id}:${group.head.version}`} c={group.head} wordings={group.rest} title={title} onDone={(now, action) => done(now, at, action)} onStale={load} />
        ))
        : !data.hidden && <p className="lnone">{all ? t('library.claim.noneAll') : t('library.claim.noneOpen')}</p>}
      <div className="opts">
        {groups.length > (limit ?? Infinity) && <Button variant="text" data-testid={`${testId}-more`} aria-expanded={more} onClick={() => setMore(!more)}>
          {more ? t('library.claim.showFewer') : t('library.claim.showMore', { count: groups.length })}
        </Button>}
        <Button variant="text" data-testid={allTestId} aria-pressed={all} onClick={() => setAll(!all)}>
          {all ? t('library.claim.onlyOpen') : t('library.claim.showAll')}
        </Button>
      </div>
      {children}
    </section>
  )
}

/** Another `stamp` reads the claims and what a check would send again. */
export function TopicClaims({ regionId, title, stamp }: { regionId: string | null; title: (id: string) => string; stamp?: string }) {
  const { t } = useTranslation('saiShell')
  const fetch = useMemo(() => (regionId ? (all: boolean) => runtimeRegionClaims(regionId, all) : null), [regionId])
  const list = useClaimList(fetch, regionId ?? '', stamp)
  const { data, load } = list
  if (!regionId) return <section className="sec" data-n="lclaims" data-testid="v85-claims"><h3>{t('library.claim.heading')}</h3><p className="lnone">{t('library.claim.noneYet')}</p></section>
  return (<KeptScope value={regionId}>
    {data && <KeptScope value={`${regionId}/contradictions`}><Contradictions regionId={regionId} stamp={stamp} claims={data.claims} title={title} onStale={load} /></KeptScope>}
    <ClaimList list={list} n="lclaims" testId="v85-claims" heading="library.claim.heading" note={t('library.claim.supportNote')} allTestId="v85-claims-all" title={title}>
      {Boolean(data?.hidden) && <p className="lerr" role="alert">{t('library.claim.hidden', { count: data?.hidden })}</p>}
      {data && data.claims.length > 0 && <SupportCheck key={`${regionId}|${stamp}`} regionId={regionId} onChecked={load} />}
    </ClaimList>
  </KeptScope>)
}

/** File-library claim list so every claim, research saves included, can be taken away (SAI-320). */
export function LibraryClaims({ title, stamp, limit }: { title: (id: string) => string; stamp?: string; limit?: number }) {
  const { t } = useTranslation('saiShell')
  const list = useClaimList(runtimeLibraryClaims, 'library', stamp)
  return <ClaimList list={list} n="llibclaims" testId="v85-library-claims" heading="library.claim.libraryHeading" note={t('library.claim.libraryNote')} allTestId="v85-library-claims-all" title={title} limit={limit} />
}
