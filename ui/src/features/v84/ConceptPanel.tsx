import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeAttachPlacement, runtimeConfirmCandidate, runtimeDetachPlacement, runtimeKnowledgeMerge, runtimeRejectCandidate } from '../../lib/runtimeApi'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { RowButton } from '../../components/RowButton'
import { Select } from '../../components/Select'
import { useHighlights } from '../sai-home/highlight/useHighlights'
import type { KnowledgeIndex } from '../sai-home/knowledge/model'
import { attachTargets, conceptRegions, conceptRoute, highlightsFor, mergeTargets } from './conceptActions'

const QUOTE_MAX = 90
const cut = (s: string) => (s.length > QUOTE_MAX ? `${s.slice(0, QUOTE_MAX - 1)}…` : s)

export function ConceptPanel({ cid, ix, canon, notice, onChanged, onHold }: {
  cid: string
  ix: KnowledgeIndex
  canon: ReadonlyMap<string, string>
  notice: string | null
  onChanged: (next: string, done: string, gone?: string) => void
  onHold: (held: boolean) => void
}) {
  const { t } = useTranslation('saiWorkspace')
  const { items, loaded, inspect, reloadConcepts } = useHighlights()
  const [busy, setBusy] = useState<string | null>(null)
  const [failed, setFailed] = useState<'region' | 'merge' | 'decide' | null>(null)
  const [merge, setMerge] = useState<{ id: string; label: string } | null>(null)
  const [waiting, setWaiting] = useState(false)
  useEffect(() => { onHold((busy !== null && !waiting) || merge !== null) }, [busy, waiting, merge, onHold])
  const [readFrom, setReadFrom] = useState(ix)
  if (readFrom !== ix) { setReadFrom(ix); setWaiting(false); setBusy(null) }
  useEffect(() => () => onHold(false), [onHold])
  const concept = ix.concept.get(cid)
  if (!concept) return null

  const regions = conceptRegions(ix, cid)
  const targets = attachTargets(ix, cid)
  const others = mergeTargets(ix, cid)
  const mine = highlightsFor(items, canon, cid)

  const run = async (key: string, kind: 'region' | 'merge' | 'decide', job: () => Promise<unknown>, done: string, next = cid, gone?: string) => {
    setBusy(key)
    setFailed(null)
    try {
      await job()
    } catch (error) {
      if (kind === 'decide' && (error as { status?: number }).status === 409) {
        setWaiting(true)
        if ((error as { code?: string }).code === 'already_decided') onChanged(cid, t('concept.decidedElsewhere'), conceptRoute(ix, new Set(), cid))
        else onChanged(cid, t('concept.decideStale'))
        return false
      }
      setFailed(kind)
      setBusy(null)
      return false
    }
    setWaiting(true)
    if (kind === 'merge') void reloadConcepts()
    if (gone) onChanged(next, done, gone)
    else onChanged(next, done)
    return true
  }
  const add = (domainId: string) => {
    const label = ix.domain.get(domainId)?.label ?? ''
    // The first placement replaces the 區域 the concept showed in through its sources (SAI-554), so the line names them.
    const derived = regions.filter((r) => !r.placementIds.length)
    const pinned = derived.some((r) => r.domainId === domainId)
    const left = derived.filter((r) => r.domainId !== domainId).map((r) => t('concept.regionName', { region: r.label }))
    const key = pinned ? (left.length ? 'concept.pinnedLeavesSources' : 'concept.pinned') : (left.length ? 'concept.addedLeavesSources' : 'concept.added')
    void run(`add:${domainId}`, 'region', () => runtimeAttachPlacement(cid, domainId),
      t(key, { region: label, from: left.join(t('concept.listSep')) }))
  }
  const remove = (r: { placementIds: string[]; domainId: string; label: string }) => {
    const last = regions.length === 1
    void run(`remove:${r.domainId}`, 'region', () => Promise.all(r.placementIds.map((id) => runtimeDetachPlacement(id, 'removed from the region on the star map by the user'))),
      t(last ? 'concept.removedLast' : 'concept.removed', { region: r.label }))
  }
  const confirmMerge = async () => {
    if (!merge) return
    const ok = await run('merge', 'merge', () => runtimeKnowledgeMerge(merge.id, [cid]), t('concept.merged', { to: merge.label }), merge.id)
    if (ok) setMerge(null)
  }

  return <div className="v84r-concept" data-testid="v84-concept" aria-busy={busy !== null || undefined}>
    {waiting && <p className="why" role="status" data-testid="v84-concept-updating">{t('concept.updating')}</p>}
    {notice && busy === null && !failed && <p className="why" role="status" data-testid="v84-concept-done">{notice}</p>}
    {concept.lifecycle !== 'CONFIRMED' && <section className="sec" data-testid="v84-concept-decide">
      <h3>{t('concept.decide')}</h3>
      <p className="why">{t('concept.decideHint')}</p>
      <div className="v84r-cdecide">
        <Button variant="primary" busy={busy === 'confirm'} disabled={busy !== null && busy !== 'confirm'}
          onClick={() => void run('confirm', 'decide', () => runtimeConfirmCandidate(cid, concept.revision), t('concept.confirmed', { name: concept.label }))}>{t('concept.confirm')}</Button>
        <Button variant="text" busy={busy === 'reject'} disabled={busy !== null && busy !== 'reject'}
          onClick={() => void run('reject', 'decide', () => runtimeRejectCandidate(cid, 'rejected on the concept page'), t('concept.rejected', { name: concept.label }), cid, conceptRoute(ix, new Set(), cid))}>{t('concept.reject')}</Button>
      </div>
      {failed === 'decide' && <p className="lerr" role="alert">{t('concept.decideFailed')}</p>}
    </section>}
    <section className="sec" data-testid="v84-concept-regions">
      <h3>{t('concept.regions')}</h3>
      {regions.length
        ? <ul className="v84r-crow">{regions.map((r) => <li key={r.domainId}>
            <b>{r.label}</b>
            {r.placementIds.length
              ? <Button variant="text" busy={busy === `remove:${r.domainId}`} disabled={busy !== null && busy !== `remove:${r.domainId}`}
                  aria-label={t('concept.removeAria', { region: r.label })} onClick={() => remove(r)}>{t('concept.remove')}</Button>
              : <span className="why" data-testid="v84-concept-from-sources">{t('concept.fromSources')}</span>}
          </li>)}</ul>
        : <p className="why" data-testid="v84-concept-unplaced">{t('concept.unplaced')}</p>}
      {targets.length
        ? <Select value="" placeholder={t('concept.add')} label={t('concept.add')} testId="v84-concept-add" disabled={busy !== null}
            search={{ label: t('concept.searchRegion') }} emptyText={t('concept.noMatch')}
            options={targets.map((d) => ({ value: d.id, label: d.label }))} onChange={add} />
        : <p className="why" data-testid="v84-concept-no-target">{t('concept.noTarget')}</p>}
      {failed === 'region' && <p className="lerr" role="alert">{t('concept.regionFailed')}</p>}
    </section>
    <section className="sec" data-testid="v84-concept-merge">
      <h3>{t('concept.merge')}</h3>
      {others.length
        ? <>
            <p className="why">{t('concept.mergeHint')}</p>
            <Select value="" placeholder={t('concept.mergeInto')} label={t('concept.mergeInto')} testId="v84-concept-merge-pick" disabled={busy !== null}
              search={{ label: t('concept.searchConcept') }} emptyText={t('concept.noMatch')}
              options={others.map((c) => ({ value: c.id, label: c.label }))}
              onChange={(id) => { setFailed(null); setMerge(others.find((c) => c.id === id) ?? null) }} />
          </>
        : <p className="why">{t('concept.noMerge')}</p>}
    </section>
    <section className="sec" data-testid="v84-concept-highlights">
      <h3>{t('concept.highlights')}</h3>
      {!loaded ? <p className="why">{t('concept.highlightsLoading')}</p>
        : mine.length ? <ul className="v84r-chl">{mine.map((h) => <li key={h.id}>
            <RowButton className="v84r-chlrow" onClick={() => inspect(h.id)}><span>"{cut(h.quote)}"</span><small>{h.created_at.slice(0, 10)}</small></RowButton>
          </li>)}</ul>
        : <p className="why" data-testid="v84-concept-no-highlights">{t('concept.noHighlights')}</p>}
    </section>
    <Dialog open={merge !== null} onClose={() => { if (busy === null) setMerge(null) }} closeLabel={t('concept.cancel')} title={t('concept.mergeTitle')}
      footer={<>
        <Button variant="text" disabled={busy !== null} onClick={() => setMerge(null)}>{t('concept.cancel')}</Button>
        <Button variant="primary" busy={busy === 'merge'} data-testid="v84-concept-merge-confirm" onClick={() => void confirmMerge()}>{t('concept.mergeConfirm')}</Button>
      </>}>
      {merge && <div data-testid="v84-concept-merge-dialog">
        <p>{t('concept.mergeBody', { from: concept.label, to: merge.label })}</p>
        <p>{t('concept.mergeKeep', { from: concept.label, to: merge.label })}</p>
        {failed === 'merge' && <p className="lerr" role="alert">{t('concept.mergeFailed')}</p>}
      </div>}
    </Dialog>
  </div>
}
