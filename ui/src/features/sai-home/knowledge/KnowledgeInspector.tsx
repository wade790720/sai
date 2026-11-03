import { useEffect, useState, type ReactNode } from 'react'
import type { TFunction } from 'i18next'
import { runtimeKnowledgeMerge, runtimeReflexSettings, runtimeReviseCandidate, runtimeSetDomainDisplayName, runtimeSuggestDomainNames, type Excerpt } from '../../../lib/runtimeApi'
import { Select } from '../../../components/Listbox'
import { DomainReportPanel } from './DomainReport'
import { moveTargets, TYPE_ORDER, type Counts, type KnowledgeIndex } from './model'
import { COLORS, conceptsShown, domainsShown, MORE_DOMAINS, relatedConcepts, trunc, TYPE_COLOR } from './scenes'

export const UNFILED = 'unfiled'

interface Props {
  id: string
  ix: KnowledgeIndex
  /** The level key now on screen (universe | domain:<id> | concept:<id>). */
  here: string
  t: TFunction
  onClose: () => void
  /** Go to where an object is drawn, then select it. */
  onReveal: (id: string) => void
  onOpen: (id: string) => void
  onHighlight: (id: string) => void
  /** A rename landed: re-read the map. */
  onChanged: () => void
  /** "Move to domain…": ask to move this concept (the page shows the confirm bar). */
  onMove: (conceptId: string, domainId: string) => void
}

type Rel = { id: string; label: string; note?: string; color: string }

/** The V2 inspector on real objects. Lifecycle is said as it is: candidate or confirmed, never more. */
export function KnowledgeInspector({ id, ix, here, t, onClose, onReveal, onOpen, onHighlight, onChanged, onMove }: Props) {
  let kind = ''
  let title = ''
  // Rename in place: a domain any time; a concept only while it is still a candidate (a confirmed one is final, KNOWLEDGE-GOV-001).
  let rename: ((label: string) => Promise<unknown>) | undefined
  let maxLength = 120
  let color = COLORS.neutral
  let chip: string | null = null
  let origin = t('insp.fromRuntime')
  const body: ReactNode[] = []
  const related: Rel[] = []
  const actions: ReactNode[] = []
  let yours: Excerpt[] = []
  const relConcept = (cid: string, note?: string): Rel => ({ id: cid, label: ix.concept.get(cid)?.label ?? cid, note, color: COLORS.concept })
  const counts = (c: Partial<Counts>) => (
    <div className="i-counts" key="counts">
      {TYPE_ORDER.filter((k) => k in c).map((k) => <div key={k}><i style={{ background: TYPE_COLOR[k] }} /><span>{t(`counts.${k}`)}</span><b>{c[k] ?? 0}</b></div>)}
    </div>
  )
  const hint = (lc: string) => body.push(<p key="lc" className="i-hint">{t(lc === 'CONFIRMED' ? 'insp.confirmedHint' : 'insp.candidateHint')}</p>)

  const domainMatch = ix.domain.get(id)
  const domainOfMore = id.startsWith('more:') ? ix.domain.get(id.slice(5)) : undefined
  if (id === 'core') {
    kind = t('kinds.core'); title = 'Sai Core'
    body.push(<p key="core" className="i-text">{t('insp.core')}</p>, <div key="shown" className="i-sub">{t('insp.shown')}</div>)
    body.push(counts({ concepts: ix.totals.concepts, claims: ix.totals.claims, evidence: ix.totals.evidence, relations: ix.totals.relations }))
  } else if (id === UNFILED) {
    kind = t('kinds.unfiled'); title = t('insp.unfiledTitle'); color = COLORS.amber
    body.push(<p key="u" className="i-hint">{t('insp.unfiledHint')}</p>)
    yours = ix.unfiled
  } else if (domainMatch) {
    const d = domainMatch
    kind = t('kinds.domain'); title = d.label
    origin = t(d.unplaced ? 'insp.fromUnplaced' : 'insp.fromDomain')
    chip = d.unplaced ? t('states.unplaced') : t(`states.${d.lifecycle.toLowerCase()}`)
    body.push(counts(ix.counts(id)))
    if (!d.unplaced && !d.galaxy) {
      // ADR-074: the pencil sets the plain name; label stays the stable key.
      rename = (label) => saveDomainName(id, label)
      maxLength = DOMAIN_NAME_MAX
      if (d.formal) body.push(<p key="formal" className="i-hint">{t('insp.formalName', { name: d.formal })}</p>)
      body.push(<DomainNames key={`names:${id}`} id={id} t={t} onChanged={onChanged} />)
      body.push(<DomainReportPanel key={`report:${id}`} domainId={id} t={t} />)
    }
    if (d.unplaced) for (const c of ix.looseClaims) related.push({ id: c.id, label: c.statement, note: t('insp.loose'), color: COLORS.claim })
    if (here !== `domain:${id}`) actions.push(<button type="button" key="open" className="primary" onClick={() => onOpen(id)}>{t('actions.open')}</button>)
    yours = d.concepts.flatMap((c) => ix.highlightsOf.get(c.id) ?? [])
  } else if (id === MORE_DOMAINS) {
    kind = t('kinds.more'); title = t('insp.hidden')
    for (const d of domainsShown(ix).rest) related.push({ id: d.id, label: d.label, note: `${d.concepts.length}`, color: COLORS.neutral })
  } else if (domainOfMore) {
    kind = t('kinds.more'); title = t('insp.hidden')
    for (const c of conceptsShown(ix, domainOfMore.id).rest) related.push(relConcept(c.id, t(`states.${c.lifecycle.toLowerCase()}`)))
  } else if (ix.concept.has(id)) {
    const c = ix.concept.get(id)!
    kind = t('kinds.concept'); title = c.label; color = COLORS.concept
    chip = t(`states.${c.lifecycle.toLowerCase()}`)
    if (c.lifecycle === 'CANDIDATE') rename = (label) => runtimeReviseCandidate(id, { canonical_name: label }, c.revision)
    if (c.description) body.push(<p key="desc" className="i-text">{c.description}</p>)
    const claims = ix.claimsOf.get(id) ?? []
    body.push(counts({
      claims: claims.length, relations: ix.relationsOf.get(id)?.length ?? 0,
      evidence: (ix.evidenceOf.get(id)?.length ?? 0) + claims.reduce((n, cl) => n + (ix.evidenceOf.get(cl.id)?.length ?? 0), 0),
    }))
    hint(c.lifecycle)
    for (const { other, rel } of relatedConcepts(ix, id)) related.push(relConcept(other, rel.type.toLowerCase().replace(/_/g, ' ')))
    if (here !== `concept:${id}`) actions.push(<button type="button" key="open" className="primary" onClick={() => onOpen(id)}>{t('actions.open')}</button>)
    const dom = ix.domainOf.get(id)!
    if (here !== `domain:${dom}`) actions.push(<button type="button" key="dom" onClick={() => onOpen(dom)}>{t('actions.focus')}</button>)
    // The keyboard way to change a placement: the same confirm bar a drag would show.
    const targets = moveTargets(ix, id)
    if (targets.length) actions.push(
      <Select key="move" className="i-move" value="" label={t('actions.moveTo')} onChange={(v) => { if (v) onMove(id, v) }}
        options={[{ value: '', label: t('actions.moveTo') }, ...targets.map((d) => ({ value: d.id, label: d.label }))]} />,
    )
    const mergeTargets = [...ix.concept.values()].filter((c) => c.id !== id)
    if (mergeTargets.length) actions.push(
      <MergeInto key="merge" current={id} t={t} onChanged={onChanged} onReveal={onReveal}
        options={mergeTargets.map((c) => ({ value: c.id, label: c.label }))} />,
    )
    yours = ix.highlightsOf.get(id) ?? []
  } else if (ix.claim.has(id)) {
    const c = ix.claim.get(id)!
    const evs = ix.evidenceOf.get(id) ?? []
    kind = t('kinds.claim'); title = c.statement; color = COLORS.claim
    chip = t(`states.${c.lifecycle.toLowerCase()}`)
    hint(c.lifecycle)
    for (const cid of c.conceptIds) related.push(relConcept(cid))
    for (const e of evs) related.push({ id: e.id, label: e.summary, note: t(`stance.${e.stance}`, { defaultValue: e.stance.toLowerCase() }), color: COLORS.stance[e.stance] ?? COLORS.neutral })
    for (const s of c.sources) related.push({ id: `src:${s.id}`, label: s.label, note: t('kinds.source'), color: COLORS.source })
  } else if (ix.evidence.has(id)) {
    const e = ix.evidence.get(id)!
    kind = `${t('kinds.evidence')}${e.evidenceType ? ` · ${e.evidenceType}` : ''}`; title = t(`stance.${e.stance}`, { defaultValue: e.stance.toLowerCase() }); color = COLORS.stance[e.stance] ?? COLORS.neutral
    chip = t(`states.${e.lifecycle.toLowerCase()}`)
    body.push(<p key="s" className="i-text">{e.summary}</p>)
    hint(e.lifecycle)
    const target = ix.claim.get(e.targetId)
    if (target) related.push({ id: target.id, label: target.statement, note: t('kinds.claim'), color: COLORS.claim })
    else if (ix.concept.has(e.targetId)) related.push(relConcept(e.targetId))
    for (const s of e.sources) related.push({ id: `src:${s.id}`, label: s.label, note: t('kinds.source'), color: COLORS.source })
  } else if (id.startsWith('src:')) {
    const ref = id.slice(4)
    kind = t('kinds.source'); title = ref; color = COLORS.source; origin = t('insp.fromSource')
    body.push(<p key="cred" className="i-hint">{t('insp.noCredibility')}</p>)
    title = sourceTitle(ix, ref)
    for (const e of ix.evidence.values()) if (e.sources.some((s) => s.id === ref)) related.push({ id: e.id, label: e.summary, note: t('kinds.evidence'), color: COLORS.evidence })
    for (const c of ix.claim.values()) if (c.sources.some((s) => s.id === ref)) related.push({ id: c.id, label: c.statement, note: t('kinds.claim'), color: COLORS.claim })
  } else if (id.startsWith('more:') || id.startsWith('direct:')) {
    // A "+N" node at L2: the whole list lives here.
    const cid = here.slice('concept:'.length)
    kind = t('kinds.more'); title = t('insp.hidden')
    if (id.startsWith('more:cl:')) for (const c of ix.claimsOf.get(cid) ?? []) related.push({ id: c.id, label: c.statement, color: COLORS.claim })
    else if (id.startsWith('more:ev:') || id.startsWith('direct:')) {
      const owner = id.startsWith('direct:') ? cid : id.slice('more:ev:'.length)
      for (const e of ix.evidenceOf.get(owner.startsWith('direct:') ? cid : owner) ?? []) related.push({ id: e.id, label: e.summary, note: t(`stance.${e.stance}`, { defaultValue: e.stance.toLowerCase() }), color: COLORS.stance[e.stance] ?? COLORS.neutral })
    } else if (id.startsWith('more:src:')) {
      const claims = ix.claimsOf.get(cid) ?? []
      const evs = [...(ix.evidenceOf.get(cid) ?? []), ...claims.flatMap((c) => ix.evidenceOf.get(c.id) ?? [])]
      const seen = new Set<string>()
      for (const s of [...claims.flatMap((c) => c.sources), ...evs.flatMap((e) => e.sources)]) if (!seen.has(s.id)) { seen.add(s.id); related.push({ id: `src:${s.id}`, label: s.label, color: COLORS.source }) }
    }
  } else {
    return null
  }

  return (
    <div style={{ ['--c' as string]: color }}>
      <div className="i-head">
        <span className="i-kind">{kind}</span>
        <button type="button" className="i-close" aria-label={t('actions.close')} onClick={onClose}>×</button>
      </div>
      <Title key={id} title={title} t={t} maxLength={maxLength} rename={rename && ((label) => rename!(label).then(onChanged))} />
      {chip && <div className="i-chips"><span className="chip">{chip}</span></div>}
      {id !== UNFILED && <div className="i-sec"><span>{t('insp.origin')}</span>{origin}</div>}
      {body}
      {yours.length > 0 && (
        <div className="sn-k-yours">
          {id !== UNFILED && <div className="i-sub">{t('insp.yours')} · {yours.length}</div>}
          {yours.map((e) => (
            <button type="button" key={e.id} className={`i-${e.intent.toLowerCase()}`} onClick={() => onHighlight(e.id)}>
              <i />“{trunc(e.quote, 90)}”<span>{e.created_at.slice(0, 10)}</span>
            </button>
          ))}
        </div>
      )}
      {related.length > 0 && (
        <>
          <div className="i-sub">{t('insp.related')}</div>
          <ul className="i-rel">
            {related.map((r) => (
              <li key={r.id + (r.note ?? '')} style={{ ['--c' as string]: r.color }}>
                <button type="button" onClick={() => onReveal(r.id)}><i /><span className="r-label">{trunc(r.label, 44)}</span>{r.note && <span className="r-note">{r.note}</span>}</button>
              </li>
            ))}
          </ul>
        </>
      )}
      {actions.length > 0 && <div className="i-actions">{actions}</div>}
    </div>
  )
}

/** Explicit merge. The list is the suggestion; nothing merges until a person picks one.
 *  The label is "merge into", so the picked concept is kept and this one is dropped. */
/** Owner 2026-10-28: a source card shows the library name, whether evidence or a claim cites it. */
export function sourceTitle(ix: Pick<KnowledgeIndex, 'evidence' | 'claim'>, ref: string): string {
  for (const item of [...ix.evidence.values(), ...ix.claim.values()]) {
    const found = item.sources.find((s) => s.id === ref)
    if (found && found.label !== ref) return found.label
  }
  return ref
}

export async function commitMerge(
  current: string,
  chosen: string,
  hooks: { onChanged: () => void; onReveal: (id: string) => void },
): Promise<void> {
  await runtimeKnowledgeMerge(chosen, [current])
  hooks.onChanged()
  hooks.onReveal(chosen)
}

function MergeInto({ current, options, t, onChanged, onReveal }: {
  current: string
  options: { value: string; label: string }[]
  t: TFunction
  onChanged: () => void
  onReveal: (id: string) => void
}) {
  const [failed, setFailed] = useState(false)
  return (
    <>
      <Select
        className="i-move"
        value=""
        label={t('actions.mergeInto')}
        testId="k-merge"
        onChange={(v) => {
          if (!v) return
          setFailed(false)
          void commitMerge(current, v, { onChanged, onReveal }).catch(() => setFailed(true))
        }}
        options={[{ value: '', label: t('actions.mergeInto') }, ...options]}
      />
      {failed && <p className="i-hint i-err">{t('insp.mergeFailed')}</p>}
    </>
  )
}

/** set_display_name refuses longer names. */
export const DOMAIN_NAME_MAX = 40

/** ADR-074: save the plain name the person picked from Sai's list or typed by hand. Nothing changes before that click. */
export async function saveDomainName(id: string, name: string): Promise<void> {
  const plain = name.trim()
  if (!plain || plain.length > DOMAIN_NAME_MAX) throw new Error('domain name must be 1-40 characters')
  await runtimeSetDomainDisplayName(id, plain)
}

/** Sai proposes three plain names on request. Hidden while Settings reflex.domain_names is off: the request sends text out. */
function DomainNames({ id, t, onChanged }: { id: string; t: TFunction; onChanged: () => void }) {
  const [on, setOn] = useState<boolean | null>(null)
  const [names, setNames] = useState<string[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let live = true
    runtimeReflexSettings().then((s) => { if (live) setOn(s.domain_names) }, () => { if (live) setOn(false) })
    return () => { live = false }
  }, [])
  if (on === null) return null
  if (!on) return <p className="i-hint" data-testid="k-names-off">{t('insp.namesOff')}</p>
  const run = async (job: () => Promise<void>) => {
    setBusy(true)
    setFailed(false)
    try { await job() } catch { setFailed(true) }
    setBusy(false)
  }
  return (
    <div data-testid="k-names">
      {names === null ? (
        <div className="i-actions">
          <button type="button" disabled={busy} onClick={() => void run(async () => setNames(await runtimeSuggestDomainNames(id)))}>
            {t(busy ? 'insp.suggesting' : 'insp.suggestNames')}
          </button>
        </div>
      ) : (
        <>
          <p className="i-hint">{t(names.length ? 'insp.pickName' : 'insp.noNames')}</p>
          <div className="i-actions">
            {names.map((n) => (
              <button type="button" key={n} disabled={busy} onClick={() => void run(() => saveDomainName(id, n).then(onChanged))}>{n}</button>
            ))}
          </div>
        </>
      )}
      {failed && <p className="i-hint i-err">{t('insp.namesFailed')}</p>}
    </div>
  )
}

/** The object's name, with a pencil that turns it into a one-line editor: Enter saves, Esc cancels. */
function Title({ title, t, rename, maxLength }: { title: string; t: TFunction; rename?: (label: string) => Promise<unknown>; maxLength: number }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(title)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  if (!editing || !rename) {
    return (
      <h2 className={title.length > 60 ? 'long' : ''}>
        {title}
        {rename && <button type="button" className="i-rename" aria-label={t('actions.rename')} title={t('actions.rename')} onClick={() => { setDraft(title); setFailed(false); setEditing(true) }}>&#9998;</button>}
      </h2>
    )
  }
  const save = async () => {
    const label = draft.trim()
    if (!label || label === title) { setEditing(false); return }
    setBusy(true)
    try {
      await rename(label)
      setEditing(false)
    } catch {
      setFailed(true)
    }
    setBusy(false)
  }
  return (
    <form className="i-rename-form" onSubmit={(e) => { e.preventDefault(); void save() }}>
      <input
        autoFocus
        type="text"
        maxLength={maxLength}
        value={draft}
        disabled={busy}
        aria-label={t('actions.rename')}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setEditing(false) } }}
      />
      {failed && <p className="i-hint i-err">{t('insp.renameFailed')}</p>}
    </form>
  )
}
