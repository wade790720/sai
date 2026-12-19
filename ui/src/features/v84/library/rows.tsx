import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MoreHorizontal } from 'lucide-react'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Dialog } from '../../../components/Dialog'
import { Link } from '../../../components/Link'
import { Menu, type MenuItem } from '../../../components/Menu'
import { RowButton } from '../../../components/RowButton'
import { Select } from '../../../components/Select'
import { Skeleton } from '../../../components/Skeleton'
import {
  RuntimeHttpError, runtimeConfirmCandidate, runtimeLibraryMoveRegion, runtimeLibraryRefinedDelete, runtimeLibraryKeepAsIs, runtimeRejectCandidate, type EssenceResult,
} from '../../../lib/runtimeApi'
import type { LibraryGrown, LibrarySource, RegionRef } from '../../sai-home/knowledge/library/model'
import { ESSENCE_TAG, essenceState, routeKey, sharedMeta, sourceMeta } from './model'

export function Loading({ failed, onRetry }: { failed: boolean; onRetry: () => void }) {
  const { t } = useTranslation('saiShell')
  return failed
    ? <p className="lnone" role="alert">{t('library.failed')} <Link onClick={onRetry}>{t('library.retry')}</Link></p>
    : <div className="lload" aria-busy="true"><p className="lnone" role="status">{t('library.home.loading')}</p><Skeleton width="60%" /><Skeleton width="90%" /><Skeleton width="40%" /></div>
}

function GrownDecide({ c, dashed, title }: { c: LibraryGrown; dashed?: boolean; title: string }) {
  const { t } = useTranslation('saiShell')
  const [failed, setFailed] = useState(false)
  const decide = (action: 'confirm' | 'reject') => {
    setFailed(false)
    const job = action === 'confirm' ? runtimeConfirmCandidate(c.id, c.revision ?? 0) : runtimeRejectCandidate(c.id, 'rejected in the library')
    return job.then(() => { window.dispatchEvent(new Event('sai:library')) }).catch(() => { setFailed(true) })
  }
  return (
    <span data-testid={dashed ? undefined : 'v85-concept-unconfirmed'}>
      <Badge tone={dashed ? undefined : 'accent'} dashed>{title}</Badge>
      <Button variant="text" onClick={() => void decide('reject')}>{t('library.src.wrong')}</Button>
      <Button variant="primary" onClick={() => void decide('confirm')}>{t('library.src.right')}</Button>
      {failed && <span className="lerr" role="alert">{t('library.src.decideFailed')}</span>}
    </span>
  )
}

export function Concepts({ concepts }: { concepts: LibraryGrown[] }) {
  return concepts.map((c) => c.status === 'CANDIDATE'
    ? <GrownDecide key={c.id} c={c} title={c.title} />
    : <Badge key={c.id} tone="accent">{c.title}</Badge>)
}

export function GrownLinks({ items, label }: { items: LibraryGrown[]; label: (c: LibraryGrown) => string }) {
  return items.map((c) => c.status === 'CANDIDATE'
    ? <GrownDecide key={c.id} c={c} dashed title={label(c)} />
    : <Badge key={c.id} dashed>{label(c)}</Badge>)
}

export function SourceRow({ s, omit }: { s: LibrarySource; omit?: ReadonlySet<string> }) {
  const { t } = useTranslation('saiShell')
  const meta = sourceMeta(s, t).filter(([key]) => !omit?.has(key)).map(([, text]) => text).join(' · ')
  return (
    <RowButton className="lrow" data-go={`src:${routeKey(s.id)}`} data-testid="v85-source-row" data-source-id={s.id}>
      <span className="lt">
        <b>{s.title}</b>
        {meta && <small>{meta}</small>}
      </span>
      {!s.active && <Badge dot tone="neutral" dashed>{t('library.staged')}</Badge>}
    </RowButton>
  )
}

export function MoveToRegion({ source, regions, onMoved }: {
  source: Pick<LibrarySource, 'id' | 'title' | 'primary_region'>
  regions: readonly RegionRef[]
  onMoved: () => void
}) {
  const { t } = useTranslation('saiShell')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const [choice, setChoice] = useState('')
  const others = regions.filter((r) => r.id !== source.primary_region?.id)
  if (!others.length) return null
  const move = async (regionId: string) => {
    if (!regionId) return
    setBusy(true); setFailed(null)
    try {
      await runtimeLibraryMoveRegion(source.id, regionId)
      setChoice('')
      window.dispatchEvent(new Event('sai:library'))
      onMoved()
    } catch (err) {
      setFailed(err instanceof RuntimeHttpError && err.code === 'region_not_found' ? 'library.move.gone' : 'library.move.failed')
    } finally { setBusy(false) }
  }
  return (
    <span className="lmove">
      <Select testId="v85-move-region" label={t('library.move.label', { title: source.title })} value={choice} disabled={busy}
        placeholder={t('library.move.menu')} options={others.map((r) => ({ value: r.id, label: r.name }))} onChange={setChoice} />
      <Button data-testid="v85-move-go" aria-label={t('library.move.goLabel', { title: source.title })} disabled={busy || !choice} onClick={() => void move(choice)}>{t('library.move.go')}</Button>
      {failed && <span className="lerr" role="alert">{t(failed)}</span>}
    </span>
  )
}

export type RefinedFlag = LibrarySource['refined']

function useKeepAsIs(sourceId: string, refined: RefinedFlag, onDone?: () => void) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const valid = !!refined && !refined.stale
  const run = async () => {
    setBusy(true); setFailed(false)
    try {
      if (valid) await runtimeLibraryRefinedDelete(refined.id)
      else {
        const got = await runtimeLibraryKeepAsIs([sourceId])
        if (!got.sources[sourceId]?.ok) throw new Error(got.sources[sourceId]?.error ?? 'failed')
      }
      window.dispatchEvent(new Event('sai:library'))
      onDone?.()
    } catch { setFailed(true) } finally { setBusy(false) }
  }
  return {
    shown: !(valid && !refined.as_is), valid, busy, run,
    label: valid ? 'library.src.undoKeepAsIs' : 'library.src.keepAsIs',
    error: failed ? (valid ? 'library.src.removeRefinedFailed' : 'library.src.keepAsIsFailed') : null,
  }
}

export function KeepAsIs({ sourceId, refined, onDone }: { sourceId: string; refined: RefinedFlag; onDone?: () => void }) {
  const { t } = useTranslation('saiShell')
  const keep = useKeepAsIs(sourceId, refined, onDone)
  if (!keep.shown) return null
  return (
    <span className="lkeep">
      <Button variant="text" data-testid={keep.valid ? 'v85-keep-as-is-undo' : 'v85-keep-as-is'} disabled={keep.busy} onClick={() => void keep.run()}>
        {t(keep.label)}
      </Button>
      {keep.error && <span className="lerr" role="alert">{t(keep.error)}</span>}
    </span>
  )
}

function RowActions({ source, regions, onMoved }: { source: LibrarySource; regions: readonly RegionRef[]; onMoved: () => void }) {
  const { t } = useTranslation('saiShell')
  const keep = useKeepAsIs(source.id, source.refined)
  const [moving, setMoving] = useState(false)
  const items: MenuItem[] = []
  if (keep.shown) items.push({ key: keep.valid ? 'keep-as-is-undo' : 'keep-as-is', label: t(keep.label), onSelect: () => void keep.run(), disabled: keep.busy })
  if (regions.some((r) => r.id !== source.primary_region?.id)) items.push({ key: 'move', label: t('library.move.menu'), onSelect: () => setMoving(true) })
  if (!items.length) return null
  return (
    <span className="lacts">
      {keep.error && <span className="lerr" role="alert">{t(keep.error)}</span>}
      <Menu icon label={t('library.rowActions', { title: source.title })} items={items} testId="v85-row-actions">
        <MoreHorizontal size={16} aria-hidden="true" />
      </Menu>
      <Dialog open={moving} onClose={() => setMoving(false)} title={t('library.move.label', { title: source.title })} closeLabel={t('library.cancel')}>
        <MoveToRegion source={source} regions={regions} onMoved={() => { setMoving(false); onMoved() }} />
      </Dialog>
    </span>
  )
}

/** `folderShown`: the group heading above already names the folder, so the shared line leaves it out. */
export function SourceRows({ list, regions, onMoved, folderShown }: { list: readonly LibrarySource[]; regions?: readonly RegionRef[]; onMoved?: () => void; folderShown?: boolean }) {
  const { t } = useTranslation('saiShell')
  const shared = sharedMeta(list.map((s) => sourceMeta(s, t)))
  const omit = new Set<string>(shared.map(([key]) => key))
  const line = shared.filter(([key]) => !(folderShown && key === 'folder')).map(([, text]) => text).join(' · ')
  return (
    <div className="lrows">
      {line && <p className="lshared" data-testid="v85-rows-shared">{line}</p>}
      {list.map((s) => regions
        ? <div key={s.id} className="lrow-line"><SourceRow s={s} omit={omit} /><RowActions source={s} regions={regions} onMoved={onMoved ?? (() => undefined)} /></div>
        : <SourceRow key={s.id} s={s} omit={omit} />)}
    </div>
  )
}

export function KeepPlaceAsIs({ list }: { list: readonly LibrarySource[] }) {
  const { t } = useTranslation('saiShell')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<{ done: number } | 'failed' | null>(null)
  const open = list.filter((s) => !s.refined || s.refined.stale)
  if (!open.length && !note) return null
  const run = async () => {
    setBusy(true); setNote(null)
    try {
      const got = await runtimeLibraryKeepAsIs(open.map((s) => s.id))
      setNote({ done: got.marked })
      window.dispatchEvent(new Event('sai:library'))
    } catch { setNote('failed') } finally { setBusy(false) }
  }
  return (
    <div className="libacts">
      {open.length > 0 && <Button data-testid="v85-region-keep-as-is" disabled={busy} onClick={() => void run()}>{t('library.src.regionKeepAsIs', { count: open.length })}</Button>}
      {note === 'failed' && <span className="lerr" role="alert">{t('library.src.keepAsIsFailed')}</span>}
      {note && note !== 'failed' && <span className="why" role="status">{t('library.src.regionKeepAsIsDone', { count: note.done })}</span>}
    </div>
  )
}

export function EssenceTag({ essence }: { essence: EssenceResult | null | undefined }) {
  const { t } = useTranslation('saiShell')
  if (essence === undefined) return <Badge dashed aria-hidden="true">…</Badge>
  const state = essenceState(essence)
  if (state === 'none') return null
  const [label, tone] = ESSENCE_TAG[state]
  return <Badge data-testid="v85-essence-tag" tone={tone === 'ok' ? 'accent' : tone === 'conf' ? 'error' : 'neutral'} dashed={tone === 'stale'}>{t(label)}</Badge>
}
