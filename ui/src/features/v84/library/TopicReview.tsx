/**
 * The topic page's own record: every version of its summary, and its claims for the Owner to review (ADR-112).
 * Reading this page never calls a model. The semantic support check runs only when the Owner sends it.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  RuntimeHttpError, runtimeClaimAct, runtimeClaimVersions, runtimeSummaryVersions, runtimeSupportCheck, runtimeSupportCheckPreview, runtimeTopicClaims,
  type ClaimAction, type ClaimEvidenceView, type ClaimVersionRow, type ClaimIntegrity, type ClaimStatus, type SummaryVersion, type SupportCheckPreview,
  type SupportCheckResult, type TopicClaim,
} from '../../../lib/runtimeApi'
import { diff } from '../replica/engine'
import { monthDay } from './model'

const WHY: Record<string, string> = {
  first: '第一次萃取。',
  regenerated: '你重新萃取。',
  membership_changed: '書架上的來源有增減，所以重新萃取。',
  source_changed: '來源的內容改了，所以重新萃取。',
  pipeline_changed: 'Sai 的萃取方法更新了，所以重新萃取。',
  unknown_sources: '舊的結果沒有記下來源，所以重新萃取。',
}

export function SummaryVersions({ topic, language, stamp }: { topic: string; language: string; stamp?: string }) {
  const [versions, setVersions] = useState<SummaryVersion[] | null | undefined>(undefined)
  const [sel, setSel] = useState(0)
  useEffect(() => {
    let live = true
    runtimeSummaryVersions(`topic:${topic}`, language).then(
      (rows) => { if (live) { setVersions(rows); setSel(rows.length) } },
      () => { if (live) setVersions(null) })
    return () => { live = false }
  }, [topic, language, stamp])

  const body = () => {
    if (versions === undefined) return <p className="lnone" role="status">正在讀取版本⋯</p>
    if (versions === null) return <p className="lerr" role="alert">讀取版本失敗。請確認 Sai 已啟動。</p>
    if (!versions.length) return <p className="lnone">還沒有版本。萃取精華後，每次改寫都會留一版。</p>
    const cur = versions[sel - 1] ?? versions[versions.length - 1]
    const prev = versions[cur.n - 2]
    return <>
      <div className="vers">{versions.map((v) => (
        <button key={v.id} type="button" aria-pressed={v.n === cur.n} data-testid="v85-version" onClick={() => setSel(v.n)}>
          <b>第 {v.n} 版</b><span>{monthDay(v.at)}</span>
        </button>))}
      </div>
      {prev
        ? <p className="ess" data-testid="v85-version-diff" dangerouslySetInnerHTML={{ __html: diff(prev.text, cur.text) }} />
        : <p className="ess">{cur.text}</p>}
      <p className="why">{prev ? <><b>第 {prev.n} → {cur.n} 版</b>為什麼改：</> : <b>第 1 版　</b>}{WHY[cur.why] ?? cur.why}</p>
    </>
  }
  return <section className="sec" data-n="lvers" data-testid="v85-versions"><h3>你的理解 · 版本</h3>{body()}</section>
}

const STATUS: Record<ClaimStatus, string> = {
  candidate: 'Sai 提出，你還沒表態',
  confirmed: '你已確認',
  rejected: '你說這句不成立',
  retired: '以前成立，現在不適用',
  archived: '已收起',
}

/** r3 §5: the Owner actions each status allows. A disputed confirmed claim also takes confirm (still holds). */
const ACTIONS: Record<ClaimStatus, ClaimAction[]> = {
  candidate: ['confirm', 'correct', 'reject', 'archive'],
  confirmed: ['correct', 'reject', 'retire', 'archive'],
  rejected: ['correct', 'archive'],
  retired: ['restore', 'correct', 'archive'],
  archived: ['restore'],
}
const actionsFor = (c: TopicClaim): ClaimAction[] =>
  c.status === 'confirmed' && c.review === 'disputed' ? ['confirm', ...ACTIONS.confirmed] : ACTIONS[c.status]

const ACTION_LABEL: Record<ClaimAction, string> = { confirm: '確認', correct: '更正', reject: '拒絕', retire: '停用', archive: '收起', restore: '恢復' }

const ACT_ERROR: Record<string, string> = {
  stale_version: '這條主張剛被改過。我重新讀取了，請再看一次。',
  bad_transition: '這個動作不適用於它現在的狀態。我重新讀取了，請再看一次。',
  duplicate_of: '更正後的文字和另一條主張相同，所以沒有存。',
  text_empty: '更正的文字不能是空的。',
  text_too_long: '更正的文字最多 400 字。',
}

/** The four counts, never merged: only the first one is support. */
const BUCKETS = [
  ['support_count', '支持', 'support'],
  ['quote_only_count', '引文對得上、還沒檢查意思', 'quote_only'],
  ['mismatch_count', '引文和主張不完全一致', 'mismatch'],
  ['counter_count', '反例', 'counter'],
] as const

function evidenceNote(e: ClaimEvidenceView): string {
  if (!e.current) return '寫給舊的寫法，不再計數'
  if (e.quote_check.label !== 'SUPPORTED') return '引文檢查沒有通過，不計數'
  const hit = BUCKETS.find(([, , key]) => key === e.counted)
  return hit ? hit[1] : '不計數'
}

function Evidence({ e, title }: { e: ClaimEvidenceView; title: (id: string) => string }) {
  return (
    <blockquote data-testid="v85-claim-evidence" data-counted={e.counted ?? ''}>
      <b>{title(e.ref.source_id)}{e.ref.source_rev && ` · 來源版本 ${e.ref.source_rev.slice(0, 8)}`}</b>
      {e.ref.quote && `「${e.ref.quote}」`}
      <em>{evidenceNote(e)}{e.model && ` · 由 ${e.model} 檢查`}</em>
    </blockquote>
  )
}

const EVENT: Record<string, string> = {
  proposed: 'Sai 提出', confirmed: '你確認', corrected: '你更正', rejected: '你拒絕', retired: '你停用', archived: '你收起',
  restored: '你恢復', reviewed: '你看過反例，仍然成立',
}

/** The claim's earlier wordings and decisions; read only when the Owner opens the evidence. */
function History({ id }: { id: string }) {
  const [rows, setRows] = useState<ClaimVersionRow[] | null | undefined>(undefined)
  useEffect(() => {
    let live = true
    runtimeClaimVersions(id).then((r) => { if (live) setRows(r) }, () => { if (live) setRows(null) })
    return () => { live = false }
  }, [id])
  return <>
    <small>這條主張的歷史</small>
    {rows === undefined ? <p>正在讀取⋯</p> : rows === null ? <p>讀取歷史失敗。</p>
      : rows.map((v) => <p key={v.version} data-testid="v85-claim-version">第 {v.version} 版 · {EVENT[v.event] ?? v.event} · {monthDay(v.at)}：{v.text}</p>)}
  </>
}

function ClaimCard({ c, title, onDone, onStale }: {
  c: TopicClaim
  title: (id: string) => string
  onDone: (next: TopicClaim) => void
  onStale: () => void
}) {
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(c.text)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const act = async (action: ClaimAction) => {
    setBusy(true); setError(null)
    try {
      onDone(await runtimeClaimAct(c.id, action, c.version, action === 'correct' ? text : undefined))
      setEditing(false)
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code ?? '' : ''
      setError(ACT_ERROR[code] ?? '沒有存成功。請再試一次。')
      if (code === 'stale_version' || code === 'bad_transition') onStale()
    } finally {
      setBusy(false)
    }
  }
  const disputed = c.status === 'confirmed' && c.review === 'disputed'
  return (
    <div className={`claim${disputed ? ' red' : c.status === 'candidate' ? ' pencil' : ' ink'}`} data-testid="v85-claim" data-status={c.status} data-review={c.review}>
      <p>{c.text}</p>
      <small>{STATUS[c.status]} · 第 {c.version} 版{disputed && ' · 確認之後出現了新的反例，請再看一次'}</small>
      <small className="lcounts">{BUCKETS.map(([field, label, key]) => (
        <span key={key} data-testid={`v85-claim-${key}`}>{label} {c[field]}</span>))}
      </small>
      {c.conditions.length > 0 && <small>成立條件：{c.conditions.join('、')}</small>}
      {editing
        ? <div className="lconsent">
          <label><small>更正後的寫法</small><textarea data-testid="v85-claim-text" value={text} maxLength={400} rows={3} onChange={(e) => setText(e.target.value)} /></label>
          <div className="opts">
            <button type="button" className="opt pri" disabled={busy} onClick={() => void act('correct')}>存成新版</button>
            <button type="button" className="opt quiet" onClick={() => { setEditing(false); setText(c.text) }}>取消</button>
          </div>
        </div>
        : <div className="opts">
          {actionsFor(c).map((a) => (
            <button key={a} type="button" className="opt" data-action={a} disabled={busy}
              onClick={() => { if (a === 'correct') setEditing(true); else void act(a) }}>
              {a === 'confirm' && disputed ? '仍然成立' : ACTION_LABEL[a]}
            </button>))}
          <button type="button" className="opt quiet" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? '收起證據' : `看證據（${c.support.length + c.counter.length}）`}
          </button>
        </div>}
      {error && <p className="lerr" role="alert">{error}</p>}
      {open && <div className="lwhy">
        <small>支持這一側</small>
        {c.support.length ? c.support.map((e) => <Evidence key={e.id} e={e} title={title} />) : <p>沒有。</p>}
        <small>反例這一側</small>
        {c.counter.length ? c.counter.map((e) => <Evidence key={e.id} e={e} title={title} />) : <p>沒有。</p>}
        {c.version > 1 && <History id={c.id} />}
      </div>}
    </div>
  )
}

function SupportCheck({ topicId, onChecked }: { topicId: string; onChecked: () => void }) {
  const [shown, setShown] = useState<SupportCheckPreview | null | undefined>(undefined)
  const [asking, setAsking] = useState(false)
  const [agree, setAgree] = useState(false)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<SupportCheckResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const look = useCallback(() => {
    setShown(undefined); setAgree(false)
    runtimeSupportCheckPreview(topicId).then(setShown, () => setShown(null))
  }, [topicId])
  const send = async () => {
    if (!shown) return
    setBusy(true); setError(null)
    try {
      const result = await runtimeSupportCheck(topicId, shown)
      setDone(result); setAsking(false)
      onChecked()
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code ?? '' : ''
      setError(code === 'model_failed' ? '模型沒有回答，標籤維持原樣。可以稍後再試。'
        : code === 'consent_mismatch' ? '預覽之後內容變了。我重新整理了預覽，請再看一次。'
          : '沒有完成檢查。請再試一次。')
      if (code !== 'model_failed') look()
    } finally {
      setBusy(false)
    }
  }
  if (!asking) return (
    <div className="opts">
      <button type="button" className="opt" data-testid="v85-support-ask" onClick={() => { setAsking(true); setDone(null); look() }}>檢查語意支持…</button>
      {done && <p className="why" data-testid="v85-support-done" role="status">用 {done.provider}/{done.model} 檢查了 {done.asked} 段引文，{done.labelled} 段有結果。</p>}
    </div>
  )
  const body = () => {
    if (shown === undefined) return <p className="lnone" role="status">正在準備預覽⋯</p>
    if (shown === null) return <p className="lerr" role="alert">讀取預覽失敗。請確認 Sai 已啟動。</p>
    if (shown.error === 'no_model') return <p className="why" data-testid="v85-support-nomodel">現在沒有可以回答的模型服務，所以不能檢查。到「設定 → 模型」加上一個服務商的金鑰，再回來這裡。</p>
    if (shown.error === 'nothing_to_check') return <p className="why">沒有要檢查的引文：每一段都檢查過了，或本機檢查已經有結論。</p>
    return <>
      <p>Sai 會把 {shown.evidence} 段引文和它們的主張，送給 {shown.provider}，問引文的意思是否支持主張。只用在這一次檢查。</p>
      <p className="why">模型依序：{shown.models.length ? shown.models.join(' → ') : `${shown.provider} 的預設模型`}。呼叫 {shown.calls} 次，預估最多約 {shown.tokens_est.toLocaleString()} token。Sai 沒有價格表，實際費用依服務商計價。</p>
      <label className="tg"><input type="checkbox" data-testid="v85-support-agree" checked={agree} onChange={(e) => setAgree(e.target.checked)} /> 我同意把上面寫的內容送給 {shown.provider}</label>
    </>
  }
  const ready = Boolean(shown && shown.ok && agree && !busy)
  return (
    <div className="lconsent" data-testid="v85-support-consent">
      <small>檢查語意支持</small>
      {body()}
      {error && <p className="lerr" role="alert">{error}</p>}
      <div className="opts">
        <button type="button" className="opt pri" data-testid="v85-support-go" disabled={!ready} onClick={() => void send()}>{busy ? '檢查中⋯' : '送出並檢查'}</button>
        <button type="button" className="opt quiet" onClick={() => { setAsking(false); setAgree(false) }}>取消</button>
      </div>
    </div>
  )
}

export function TopicClaims({ topicId, title, stamp }: { topicId: string | null; title: (id: string) => string; stamp?: string }) {
  const [all, setAll] = useState(false)
  const [data, setData] = useState<{ claims: TopicClaim[]; integrity: ClaimIntegrity } | null | undefined>(undefined)
  const latest = useRef(0)
  const load = useCallback(() => {
    if (!topicId) return
    const mine = ++latest.current
    runtimeTopicClaims(topicId, all).then((d) => { if (mine === latest.current) setData(d) }, () => { if (mine === latest.current) setData(null) })
  }, [topicId, all])
  useEffect(() => { load() }, [load, stamp])
  const replace = (next: TopicClaim) => setData((prev) => prev && { ...prev, claims: prev.claims.map((c) => c.id === next.id ? next : c) })

  const head = <h3>主張</h3>
  if (!topicId) return <section className="sec" data-n="lclaims" data-testid="v85-claims">{head}<p className="lnone">這個主題還沒有主張。萃取精華後，有引文的句子會成為候選主張，等你確認。</p></section>
  if (data === undefined) return <section className="sec" data-n="lclaims" data-testid="v85-claims">{head}<p className="lnone" role="status">正在讀取主張⋯</p></section>
  if (data === null) return <section className="sec" data-n="lclaims" data-testid="v85-claims">{head}<p className="lerr" role="alert">讀取主張失敗。請確認 Sai 已啟動。</p><div className="opts"><button type="button" className="opt" onClick={load}>再試一次</button></div></section>
  const lost = data.integrity.skipped_lines + data.integrity.invalid_ops
  return (
    <section className="sec" data-n="lclaims" data-testid="v85-claims">
      {head}
      <p className="why">「支持」只算模型檢查過意思的引文。另外三種分開列，不算支持。</p>
      {lost > 0 && <p className="lerr" role="status">主張紀錄有 {lost} 筆讀不到，已略過。</p>}
      {data.claims.length
        ? data.claims.map((c) => <ClaimCard key={`${c.id}:${c.version}`} c={c} title={title} onDone={replace} onStale={load} />)
        : <p className="lnone">{all ? '這個主題還沒有主張。' : '沒有候選或已確認的主張。'}</p>}
      <div className="opts">
        <button type="button" className="opt quiet" data-testid="v85-claims-all" aria-pressed={all} onClick={() => setAll(!all)}>
          {all ? '只看候選和已確認' : '也看已拒絕、已停用、已收起的'}
        </button>
      </div>
      {data.claims.length > 0 && <SupportCheck topicId={topicId} onChecked={load} />}
    </section>
  )
}
