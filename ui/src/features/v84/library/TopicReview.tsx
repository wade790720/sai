/**
 * The region page's own record: every version of its summary, and its claims for the Owner to review (ADR-112).
 * Keyed by region id (SAI-383): a rename keeps both. A claim is in a region when one of its evidence sources is.
 * Reading this page never calls a model. The semantic support check runs only when the Owner sends it.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import {
  RuntimeHttpError, runtimeClaimAct, runtimeClaimVersions, runtimeLibraryClaims, runtimeSummaryVersions, runtimeRegionClaims, runtimeSupportCheck, runtimeSupportCheckPreview,
  type ClaimAction, type ClaimCheckKind, type ClaimEvidenceView, type ClaimVersionRow, type ClaimIntegrity, type ClaimStatus, type SummaryVersion, type SupportCheckPreview,
  type SupportCheckResult, type TopicClaim,
} from '../../../lib/runtimeApi'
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
      <div className="vers">{versions.map((v) => (
        <button key={v.id} type="button" aria-pressed={v.n === cur.n} data-testid="v85-version" onClick={() => setSel(v.n)}>
          <b>{t('library.versionN', { n: v.n })}</b><span>{monthDay(v.at)}</span>
        </button>))}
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

function Evidence({ e, title }: { e: ClaimEvidenceView; title: (id: string) => string }) {
  const { t } = useTranslation('saiShell')
  const freshness = freshnessText(e, t)
  return (
    <blockquote data-testid="v85-claim-evidence" data-counted={e.counted ?? ''}>
      <b>{title(e.ref.source_id)}{e.ref.source_rev && ` · ${t('library.claim.sourceRev', { rev: e.ref.source_rev.slice(0, 8) })}`}</b>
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
  return (
    <div className={`claim${disputed ? ' red' : c.status === 'candidate' ? ' pencil' : ' ink'}`} data-testid="v85-claim" data-status={c.status} data-review={c.review}>
      <p>{c.text}</p>
      <small>{t(`library.claim.status.${c.status}`)} · {t('library.versionN', { n: c.version })}{disputed && ` · ${t('library.claim.disputed')}`}</small>
      <small className="lcounts">{BUCKETS.map(([field, key]) => (
        <span key={key} data-testid={`v85-claim-${key}`}>{t(`library.claim.bucket.${key}`)} {c[field]}</span>))}
      </small>
      {c.conditions.length > 0 && <small>{t('library.claim.conditions', { list: c.conditions.join(t('library.listSep')) })}</small>}
      {editing
        ? <div className="lconsent">
          <label><small>{t(editing === 'edit' ? 'library.claim.editedWording' : 'library.claim.correctedWording')}</small><textarea data-testid="v85-claim-text" value={text} maxLength={400} rows={3} onChange={(e) => setText(e.target.value)} /></label>
          <div className="opts">
            <button type="button" className="opt pri" disabled={busy} onClick={() => void act(editing)}>{t(editing === 'edit' ? 'library.claim.saveEdit' : 'library.claim.saveNew')}</button>
            <button type="button" className="opt quiet" onClick={() => { setEditing(null); setText(c.text) }}>{t('library.cancel')}</button>
          </div>
        </div>
        : <div className="opts">
          {actionsFor(c).map((a) => (
            <button key={a} type="button" className="opt" data-action={a} disabled={busy}
              onClick={() => { if (a === 'correct' || a === 'edit') setEditing(a); else void act(a) }}>
              {a === 'confirm' && disputed ? t('library.claim.stillHolds') : t(`library.claim.action.${a}`)}
            </button>))}
          <button type="button" className="opt quiet" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? t('library.claim.hideEvidence') : t('library.claim.seeEvidence', { count: c.support.length + c.counter.length })}
          </button>
        </div>}
      {error && <p className="lerr" role="alert">{t(`library.claim.error.${error}`)}</p>}
      {open && <div className="lwhy">
        <small>{t('library.claim.sideSupport')}</small>
        {c.support.length ? c.support.map((e) => <Evidence key={e.id} e={e} title={title} />) : <p>{t('library.claim.none')}</p>}
        <small>{t('library.claim.sideCounter')}</small>
        {c.counter.length ? c.counter.map((e) => <Evidence key={e.id} e={e} title={title} />) : <p>{t('library.claim.none')}</p>}
        {c.version > 1 && <History id={c.id} />}
      </div>}
    </div>
  )
}

const CHECK_ID: Record<ClaimCheckKind, string> = { support: 'v85-support', contradiction: 'v85-contra' }

function SupportCheck({ regionId, onChecked, kind = 'support' }: { regionId: string; onChecked: () => void; kind?: ClaimCheckKind }) {
  const { t } = useTranslation('saiShell')
  const T = { id: CHECK_ID[kind] }
  const [shown, setShown] = useState<SupportCheckPreview | null | undefined>(undefined)
  const [asking, setAsking] = useState(false)
  const [agree, setAgree] = useState(false)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<SupportCheckResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const look = useCallback(() => {
    setShown(undefined); setAgree(false)
    runtimeSupportCheckPreview(regionId, kind).then(setShown, () => setShown(null))
  }, [regionId, kind])
  const send = async () => {
    if (!shown) return
    setBusy(true); setError(null)
    try {
      const result = await runtimeSupportCheck(regionId, shown, kind)
      setDone(result); setAsking(false)
      onChecked()
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code ?? '' : ''
      setError(code === 'model_failed' || code === 'consent_mismatch' ? code : 'failed')
      if (code !== 'model_failed') look()
    } finally {
      setBusy(false)
    }
  }
  if (!asking) return (
    <div className="opts">
      <button type="button" className="opt" data-testid={`${T.id}-ask`} onClick={() => { setAsking(true); setDone(null); look() }}>{t(`library.check.${kind}.ask`)}</button>
      {done && <p className="why" data-testid={`${T.id}-done`} role="status">{t('library.check.used', { provider: done.provider, model: done.model, summary: t(`library.check.${kind}.done`, { count: done.asked, got: done.labelled }) })}</p>}
    </div>
  )
  const body = () => {
    if (shown === undefined) return <p className="lnone" role="status">{t('library.check.preparing')}</p>
    if (shown === null) return <p className="lerr" role="alert">{t('library.check.previewFailed')}</p>
    if (shown.error === 'no_model') return <p className="why" data-testid={`${T.id}-nomodel`}>{t('library.check.noModel')}</p>
    if (shown.error === 'nothing_to_check') return <p className="why">{t(`library.check.${kind}.none`)}</p>
    return <>
      <p>{t(`library.check.${kind}.what`, { count: shown.evidence, to: shown.provider ?? '' })}</p>
      <p className="why">{t('library.check.plan', { count: shown.calls, models: shown.models.length ? shown.models.join(' → ') : t('library.check.defaultModel', { provider: shown.provider }), tokens: shown.tokens_est.toLocaleString() })}</p>
      <label className="tg"><input type="checkbox" data-testid={`${T.id}-agree`} checked={agree} onChange={(e) => setAgree(e.target.checked)} /> {t('library.check.agree', { provider: shown.provider })}</label>
    </>
  }
  const ready = Boolean(shown && shown.ok && agree && !busy)
  return (
    <div className="lconsent" data-testid={`${T.id}-consent`}>
      <small>{t(`library.check.${kind}.title`)}</small>
      {body()}
      {error && <p className="lerr" role="alert">{t(`library.check.error.${error}`)}</p>}
      <div className="opts">
        <button type="button" className="opt pri" data-testid={`${T.id}-go`} disabled={!ready} onClick={() => void send()}>{busy ? t('library.check.checking') : t('library.check.send')}</button>
        <button type="button" className="opt quiet" onClick={() => { setAsking(false); setAgree(false) }}>{t('library.cancel')}</button>
      </div>
    </div>
  )
}

/** Why a counter counts: the local check that found the two sides opposite, or the model. */
const COUNTER_BY = new Set(['numbers', 'negation', 'direction', 'unit', 'condition', 'hedge', 'model'])

/** A counted counter the Owner has not decided on: a candidate, or a confirmed claim disputed since its review. */
const unresolved = (c: TopicClaim) => c.counter_count > 0 && (c.status === 'candidate' || c.review === 'disputed')

function Contradiction(props: CardProps) {
  const { t } = useTranslation('saiShell')
  const { c, title } = props
  const { busy, error, act } = useClaimAct(props)
  const mine = c.support.filter((e) => e.current && e.quote_check.label === 'SUPPORTED')
  const theirs = c.counter.filter((e) => e.counted === 'counter')
  return (
    <div className="claim red" data-testid="v85-contradiction" data-status={c.status}>
      <p>{c.text}</p>
      <small>{t(`library.claim.status.${c.status}`)} · {t('library.claim.counterN', { count: c.counter_count })}{c.conditions.length > 0 && ` · ${t('library.claim.conditions', { list: c.conditions.join(t('library.listSep')) })}`}</small>
      <div className="lwhy">
        <small>{t('library.claim.thisSide')}</small>
        {mine.map((e) => <Evidence key={e.id} e={e} title={title} />)}
        <small>{t('library.claim.otherSide')}</small>
        {theirs.map((e) => <div key={e.id}>
          <Evidence e={e} title={title} />
          {e.set_by && COUNTER_BY.has(e.set_by) && <small data-testid="v85-contradiction-by">{t(`library.claim.counterBy.${e.set_by}`)}</small>}
          {e.ref.context && e.ref.context.replace(e.ref.quote, '').replace(/[\s。．.!?！？]/g, '') && <small data-testid="v85-contradiction-context">{t('library.claim.context', { text: e.ref.context })}</small>}
        </div>)}
      </div>
      <small>{t('library.claim.decideNote')}</small>
      <div className="opts">
        <button type="button" className="opt" data-action="confirm" disabled={busy} onClick={() => void act('confirm')}>{t('library.claim.holds')}</button>
        <button type="button" className="opt" data-action="reject" disabled={busy} onClick={() => void act('reject')}>{t('library.claim.doesNotHold')}</button>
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
  if (data === null) return <section className="sec" data-n="lclaims" data-testid="v85-claims">{head}<p className="lerr" role="alert">{t('library.claim.failed')}</p><div className="opts"><button type="button" className="opt" onClick={load}>{t('library.retry')}</button></div></section>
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
        <button type="button" className="opt quiet" data-testid="v85-claims-all" aria-pressed={all} onClick={() => setAll(!all)}>
          {all ? t('library.claim.onlyOpen') : t('library.claim.showAll')}
        </button>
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
        <div className="opts"><button type="button" className="opt" onClick={load}>{t('library.retry')}</button></div>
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
        <button type="button" className="opt quiet" data-testid="v85-library-claims-all" aria-pressed={all} onClick={() => setAll(!all)}>
          {all ? t('library.claim.onlyOpen') : t('library.claim.showAll')}
        </button>
      </div>
    </section>
  )
}
