import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MoreHorizontal, Pencil } from 'lucide-react'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Dialog } from '../../../components/Dialog'
import { IconButton } from '../../../components/IconButton'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { Menu, type MenuItem } from '../../../components/Menu'
import { Tooltip } from '../../../components/Tooltip'
import {
  RuntimeHttpError, runtimeStanding, runtimeEssenceSaved, runtimeLibraryDeactivate, runtimeLibraryDelete,
  runtimeLibraryOriginal, runtimeLibraryRefine, runtimeLibraryRefineGet, runtimeLibraryRename, runtimeLibrarySource,
  type LibraryDeleteImpact, type RefinePreview, type RefinedDocument, type StandingState,
} from '../../../lib/runtimeApi'
import { autoGrowthReason } from '../../sai-home/knowledge/library/autoGrowth'
import { type LibraryCitedBy, type LibraryPage, type RegionRef } from '../../sai-home/knowledge/library/model'
import { EssenceProse } from './EssenceProse'
import { OriginalBody } from './OriginalMarkdown'
import { useOriginalText } from './originalText'
import { isWorking, inPlace, kindLabel, placeName, placeOf, regionsOf, routeId, routeSegment, sourceRoute } from './model'
import { QuotedPassage } from './QuotedPassage'
import type { LibraryContext } from './LibraryScreens'
import { RemoveRefined } from './RefinedScreen'
import { SourceStatus } from './SourceStatus'
import { StandingPaused } from './Standing'
import { KeepAsIs, Loading, MoveToRegion, type RefinedFlag, SourceRow } from './rows'
import { useKeepAsIs } from './useKeepAsIs'
import { engineName, modelName, providerName, whereTo } from '../../../lib/engineName'

function OcrText({ ocr }: { ocr: NonNullable<LibraryPage['ocr']> }) {
  const { t } = useTranslation('saiShell')
  const empty = (ocr.pages ?? []).filter((p) => !p.text).map((p) => p.page)
  return (
    <div data-testid="v85-source-ocr">
      <p className="why">{t('library.ocr.by', { route: engineName(ocr.provider, ocr.model, ocr.local) })}</p>
      {empty.length > 0 && <p className="why" data-testid="v85-original-no-text-pages">{t('library.src.textNoPages', { pages: empty.join(t('library.src.pageComma')) })}</p>}
      {ocr.pages?.length
        ? ocr.pages.map((p) => (
          <div key={p.page} data-testid="v85-source-ocr-page">
            <h4>{t('library.ocr.page', { n: p.page })}</h4>
            <p className={p.text ? 'locr' : 'lnone'}>{p.text || t('library.ocr.pageEmpty')}</p>
          </div>
        ))
        : <p className="locr">{ocr.text}</p>}
      {ocr.uncertain && <p className="why">{t('library.ocr.uncertain', { text: ocr.uncertain })}</p>}
      {ocr.description && <p className="why">{t('library.ocr.description', { text: ocr.description })}</p>}
    </div>
  )
}

const CONCEPTS_SHOWN = 8
const SIBLINGS_SHOWN = 4

/** What Sai took from this source, as names that open the concept. No 對/不對 here: Sai acts, the concept page corrects. */
function ConceptLinks({ concepts }: { concepts: LibraryPage['concepts'] }) {
  const { t } = useTranslation('saiShell')
  const shown = concepts.filter((c) => c.status !== 'REJECTED')
  return (
    <p className="lconcepts" data-testid="v85-source-concepts">
      {shown.slice(0, CONCEPTS_SHOWN).map((c) => (
        <Link key={c.id} className="lconcept" title={c.title} data-go={`concept:${c.id}`}>{c.title}</Link>
      ))}
      {shown.length > CONCEPTS_SHOWN && <span className="why">{t('library.src.moreConcepts', { count: shown.length - CONCEPTS_SHOWN })}</span>}
    </p>
  )
}

function CitedBy({ rows, total, onOpen }: { rows: readonly LibraryCitedBy[]; total: number; onOpen: LibraryContext['onOpenAnswer'] }) {
  const { t, i18n } = useTranslation('saiShell')
  const when = (iso: string) => {
    const d = new Date(iso)
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(i18n.language, { dateStyle: 'medium', timeStyle: 'short' })
  }
  return (
    <>
      <ol className="lcited" data-testid="v85-cited-by">
        {rows.map((r) => (
          <li key={r.message_id}>
            {r.deleted
              ? <span className="gone">{t('library.src.citedDeleted')}</span>
              : <Link onClick={() => onOpen(r.thread_id, r.message_id)}>{r.title || t('library.src.citedUntitled')}</Link>}
            <time dateTime={r.created_at}>{when(r.created_at)}</time>
          </li>
        ))}
      </ol>
      {total > rows.length && <p className="why">{t('library.src.citedShown', { shown: rows.length, count: total })}</p>}
    </>
  )
}

/** One closed line above the original. Open, it takes the full width. */
function More({ title, children, ...rest }: { title: string; children: ReactNode; 'data-n'?: string; 'data-testid'?: string }) {
  return <details className="lmore" {...rest}><summary>{title}</summary>{children}</details>
}

function Details({ page, leftOut }: { page: LibraryPage; leftOut: number }) {
  const { t, i18n } = useTranslation('saiShell')
  const date = (iso: string | null) => {
    const d = new Date(iso ?? '')
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(i18n.language, { dateStyle: 'medium' })
  }
  const rows: [string, ReactNode][] = [
    [t('library.src.detail.kind'), kindLabel(t, page.source_kind)],
    [t('library.src.detail.imported'), date(page.imported_at)],
    [t('library.src.detail.originalTitle'), page.original_title !== page.title && page.original_title],
    [t('library.src.detail.folder'), page.source_folder],
    [t('library.src.detail.versions'), !!page.revisions?.length && page.revisions.map((r) => {
      const name = [t('library.versionN', { n: r.revision }), date(r.imported_at)].filter(Boolean).join(' · ')
      return <div key={r.id}>{r.current ? `${name} · ${t('library.src.detail.thisVersion')}` : <Link data-go={sourceRoute(r.id)}>{name}</Link>}</div>
    })],
    [t('library.src.detail.leftOut'), leftOut > 0 && t('library.src.detail.leftOutLines', { count: leftOut })],
  ]
  return (
    <More title={t('library.src.details')} data-testid="v85-source-details">
      <dl className="lfacts">{rows.filter(([, value]) => value).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    </More>
  )
}

export function SourceScreen({ sourceKey: key, ctx }: { sourceKey: string | null; ctx: LibraryContext }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib } = ctx
  const id = key ? routeId(key) : null
  const segment = key ? routeSegment(key) : null
  const [revision, setRevision] = useState(0)
  const [page, setPage] = useState<LibraryPage | null>(null)
  const loadKey = `${id}|${revision}|${i18n.language}`
  const [failedKey, setFailedKey] = useState<string | null>(null)
  const failed = failedKey === loadKey
  const summaryKey = `${id}|${i18n.language}`
  const [saved, setSaved] = useState<{ key: string; summary: string | null } | null>(null)
  const summary = saved?.key === summaryKey ? saved.summary : null
  const [deleted, setDeleted] = useState<LibraryDeleteImpact | null>(null)
  const { notePage, refresh } = lib

  useEffect(() => {
    if (!id) return
    let live = true
    runtimeLibrarySource(id).then((next) => {
      if (!live) return
      setPage(next)
      setFailedKey(null)
      notePage(next)
    }, () => { if (live) { setPage(null); setFailedKey(loadKey) } })
    runtimeEssenceSaved({ source_ids: [id], language: i18n.language })
      .then((found) => { if (live) setSaved({ key: summaryKey, summary: found?.summary || null }) }, () => undefined)
    return () => { live = false; setFailedKey(null) }
  }, [id, loadKey, summaryKey, i18n.language, notePage])

  const reload = useCallback(() => { setRevision((n) => n + 1); refresh() }, [refresh])
  const refine = useRefine(id, revision, reload, refresh, Boolean(page?.active))
  const original = useOriginalText(id, page !== null && page.id === id && !page.ocr)
  const waiting = isWorking(page)
  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => setRevision((n) => n + 1), 10_000)
    return () => window.clearInterval(timer)
  }, [waiting])

  if (!id) return <p className="lnone" role="alert">{t('library.src.notFound')}</p>
  if (deleted) {
    return (
      <div data-testid="v85-source-deleted">
        <div className="over">{t('library.paneLibrary')}</div>
        <p className="why" role="status">{deleted.already_deleted ? t('library.src.deleteAlready') : t('library.src.deleteDone', { title: deleted.title ?? '' })}</p>
        <div className="opts"><Button data-go="doc:lib">{t('library.src.backToLibrary')}</Button></div>
      </div>
    )
  }
  if (failed) return <><div className="over">{t('library.paneLibrary')}</div><p className="lnone" role="alert">{t('library.failed')} <Link onClick={() => setRevision((n) => n + 1)}>{t('library.retry')}</Link></p></>
  if (!page) return <p className="lnone" role="status">{t('library.src.loading')}</p>

  const place = placeOf(lib.tree, page)
  const siblings = lib.sources ? inPlace(lib.sources, page.primary_region).filter((s) => s.id !== page.id) : []
  const refined = Boolean(refine.note && !refine.note.stale)

  return (
    <div data-testid="v85-lib-source-page" data-source-id={page.id}>
      <RenameTitle page={page} onRenamed={reload} />
      <div className="meta" data-testid="v85-source-meta">
        <span data-testid="v85-source-region" data-region-id={page.primary_region?.id ?? ''}>
          {place ? <Link data-go={`shelf:${place.key}`}>{placeName(t, place)}</Link> : placeName(t, { region: page.primary_region })}
        </span>
        {(page.off || !page.active) && ` · ${t(page.off ? 'library.off' : 'library.staged')}`}
      </div>
      <div className="libacts" data-n="lacts">
        {!page.off && <Button variant="primary" data-testid="v85-ask" onClick={() => ctx.onAsk({ id: page.id, title: page.title, summary: page.summary })}>{t('library.ask')}</Button>}
        {refined
          ? <Button data-testid="v85-open-refined" data-go={`refined:${refine.note?.id}`}>{t('library.src.openRefined')}</Button>
          : !page.off && !refine.originalOnly && <Button data-testid="v85-refine-open" disabled={refine.busy} onClick={refine.open}>{t('library.src.refine')}</Button>}
        <SourceMore page={page} regions={lib.tree ? regionsOf(lib.tree) : []} refine={refine} refined={refined}
          onChanged={reload} onDeleted={(impact) => { setDeleted(impact); refresh() }} />
      </div>
      <RefinePanel refine={refine} page={page} onKept={reload} />
      <SourceStatus page={page} onChanged={reload} />
      {segment && <QuotedPassage id={page.id} segmentId={segment} markdown={page.original.markdown} />}
      {summary && (
        <section className="sec" data-n="lsum">
          <h3>{t('library.summary')}</h3>
          <EssenceProse text={summary} />
        </section>
      )}
      {page.concepts.length > 0 && (
        <section className="sec" data-n="lgrow">
          <h3>{t('library.src.learned')}</h3>
          <ConceptLinks concepts={page.concepts} />
        </section>
      )}
      <div className="lmores">
        {page.citation_count > 0 && (
          <More title={t('library.src.citedBy', { count: page.citation_count })} data-n="lcite">
            <CitedBy rows={page.cited_by ?? []} total={page.citation_count} onOpen={ctx.onOpenAnswer} />
          </More>
        )}
        {siblings.length > 0 && (
          <More title={t('library.src.siblings')} data-n="lsibs">
            <div className="lrows">{siblings.slice(0, SIBLINGS_SHOWN).map((s) => <SourceRow key={s.id} s={s} />)}</div>
            {place && siblings.length > SIBLINGS_SHOWN && <p className="why"><Link data-go={`shelf:${place.key}`}>{t('library.src.siblingsMore', { count: siblings.length - SIBLINGS_SHOWN })}</Link></p>}
          </More>
        )}
        <Details page={page} leftOut={original.text?.left_out ?? 0} />
      </div>
      {!!page.unread_chars && <p className="why" data-testid="v85-source-unread">{t('library.unread', { n: page.unread_chars })}</p>}
      {original.text?.hidden_text && <p className="why" data-testid="v85-original-hidden">{t('library.src.textHidden')}</p>}
      <OriginalBody load={page.ocr ? null : original}>
        {page.ocr && <OcrText ocr={page.ocr} />}
      </OriginalBody>
    </div>
  )
}

function RenameTitle({ page, onRenamed }: { page: LibraryPage; onRenamed: () => void }) {
  const { t } = useTranslation('saiShell')
  const [renaming, setRenaming] = useState<string | null>(null)
  const [renameError, setRenameError] = useState(false)
  const rename = async () => {
    if (renaming === null || !renaming.trim()) return
    if (renaming.trim() === page.title) { setRenaming(null); return }
    setRenameError(false)
    try { await runtimeLibraryRename(page.id, renaming); setRenaming(null); onRenamed() } catch { setRenameError(true) }
  }
  return <>
    {renaming !== null
      ? (
        <form onSubmit={(e) => { e.preventDefault(); void rename() }}>
          <h1 className="ttl"><Input className="lrn" data-testid="v85-rename-input" aria-label={t('library.renameLabel')} value={renaming} maxLength={80} autoFocus
            onChange={(e) => setRenaming(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setRenaming(null) } }} /></h1>
          <div className="opts opts--under-title">
            <Button variant="primary" type="submit" data-testid="v85-rename-save" disabled={!renaming.trim()}>{t('library.renameSave')}</Button>
            <Button variant="text" onClick={() => setRenaming(null)}>{t('library.cancel')}</Button>
          </div>
        </form>
      )
      : (
        <h1 className="ttl">
          {page.title}
          <Tooltip label={t('library.rename')}>
            <IconButton data-testid="v85-rename" label={t('library.rename')} onClick={() => setRenaming(page.title)}><Pencil size={16} aria-hidden="true" /></IconButton>
          </Tooltip>
        </h1>
      )}
    {renameError && <p className="lerr" role="alert">{t('library.renameFailed')}</p>}
  </>
}

function SourceMore({ page, regions, refine, refined, onChanged, onDeleted }: {
  page: LibraryPage
  regions: readonly RegionRef[]
  refine: ReturnType<typeof useRefine>
  refined: boolean
  onChanged: () => void
  onDeleted: (impact: LibraryDeleteImpact) => void
}) {
  const { t } = useTranslation('saiShell')
  const keep = useKeepAsIs(page.id, refine.flag, onChanged)
  const [moving, setMoving] = useState(false)
  const [deleteImpact, setDeleteImpact] = useState<LibraryDeleteImpact | null>(null)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [deleteFailed, setDeleteFailed] = useState<{ unreadFile: string | null } | null>(null)
  const [originalFailed, setOriginalFailed] = useState(false)
  const [offFailed, setOffFailed] = useState(false)
  const [askingOff, setAskingOff] = useState(false)
  const [same, setSame] = useState<string[]>([])
  const copies = page.maybe_copies ?? []
  const copiesInUse = copies.filter((c) => !c.off)
  const [copiesChanged, setCopiesChanged] = useState(false)
  const deleteCancel = useRef<HTMLButtonElement>(null)
  useEffect(() => { if (deleteImpact) deleteCancel.current?.focus() }, [deleteImpact])
  const showDeleteError = (err: unknown) => setDeleteFailed({ unreadFile: err instanceof RuntimeHttpError ? err.file : null })
  const downloadOriginal = async () => {
    setOriginalFailed(false)
    try {
      const { blob, name } = await runtimeLibraryOriginal(page.id)
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = name
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
    } catch { setOriginalFailed(true) }
  }
  /** A ticked file is no longer in question: nothing was taken away, and the open dialog shows the list as it is now. */
  const askAgain = (err: unknown) => {
    const changed = err instanceof RuntimeHttpError && err.code === 'copies_changed'
    if (changed) { setCopiesChanged(true); setSame([]); onChanged() }
    return changed
  }
  const turnOff = async () => {
    setOffFailed(false); setCopiesChanged(false)
    try {
      await runtimeLibraryDeactivate(page.id, same)
      setAskingOff(false); onChanged()
    } catch (err) { if (!askAgain(err)) { setAskingOff(false); setOffFailed(true) } }
  }
  const askOff = () => { setSame([]); setCopiesChanged(false); if (copiesInUse.length) setAskingOff(true); else void turnOff() }
  const askDelete = async () => {
    setDeleteFailed(null); setDeleteBusy(true); setSame([])
    try {
      const impact = await runtimeLibraryDelete(page.id)
      if (impact.already_deleted) onDeleted(impact); else setDeleteImpact(impact)
    } catch (err) { showDeleteError(err) } finally { setDeleteBusy(false) }
  }
  const confirmDelete = async () => {
    setDeleteFailed(null); setDeleteBusy(true); setCopiesChanged(false)
    try {
      const result = await runtimeLibraryDelete(page.id, true, same)
      setDeleteImpact(null); onDeleted({ ...result, title: page.title })
    } catch (err) { if (askAgain(err)) await askDelete(); else showDeleteError(err) } finally { setDeleteBusy(false) }
  }
  const items: MenuItem[] = []
  const { uri, file } = page.original
  if (uri) items.push({ key: 'original', label: t('library.openOriginal'), onSelect: () => { window.open(uri, '_blank', 'noopener') } })
  else if (file) items.push({ key: 'original', label: t('library.downloadOriginal'), onSelect: () => void downloadOriginal() })
  if (regions.some((r) => r.id !== page.primary_region?.id)) items.push({ key: 'move', label: t('library.move.menu'), onSelect: () => setMoving(true) })
  if ((refined || refine.originalOnly) && !page.off) items.push({ key: 'refine', label: t(refined ? 'library.src.reRefine' : 'library.src.refine'), onSelect: refine.open, disabled: refine.busy })
  if (keep.shown) items.push({ key: keep.valid ? 'keep-as-is-undo' : 'keep-as-is', label: t(keep.label), onSelect: () => void keep.run(), disabled: keep.busy })
  if (page.active && !page.off) items.push({ key: 'off', label: t('library.src.turnOff'), onSelect: askOff })
  items.push({ key: 'delete', label: t('library.src.delete'), onSelect: () => { setCopiesChanged(false); void askDelete() }, danger: true, disabled: deleteBusy || deleteImpact !== null })
  return <>
    <Menu icon label={t('library.src.more')} items={items} testId="v85-source-more">
      <MoreHorizontal size={16} aria-hidden="true" />
    </Menu>
    {keep.error && <span className="lerr" role="alert">{t(keep.error)}</span>}
    {originalFailed && <span className="lerr" role="alert">{t('library.originalFailed')}</span>}
    {offFailed && <span className="lerr" role="alert">{t('library.src.turnOffFailed')}</span>}
    {deleteFailed && <span className="lerr" role="alert">{t('library.src.deleteFailed')}{deleteFailed.unreadFile && <><br />{t('library.home.unreadFiles', { files: deleteFailed.unreadFile })}</>}</span>}
    <Dialog open={moving} onClose={() => setMoving(false)} title={t('library.move.label', { title: page.title })} closeLabel={t('library.cancel')}>
      <MoveToRegion source={page} regions={regions} onMoved={() => { setMoving(false); onChanged() }} />
    </Dialog>
    <Dialog open={deleteImpact !== null} onClose={() => setDeleteImpact(null)} closeLabel={t('library.cancel')}
      title={t('library.src.deleteTitle', { title: deleteImpact?.title ?? page.title })}
      footer={<>
        <Button variant="text" ref={deleteCancel} data-testid="v85-delete-cancel" onClick={() => setDeleteImpact(null)}>{t('library.cancel')}</Button>
        <Button variant="danger" data-testid="v85-delete-send" disabled={deleteBusy} onClick={() => void confirmDelete()}>{t('library.src.deleteConfirm')}</Button>
      </>}>
      {deleteImpact && <div data-testid="v85-delete-confirm">
        <ul>
          <li>{(deleteImpact.ids?.length ?? 1) > 1 ? t('library.src.deleteWholeMany', { count: deleteImpact.ids?.length }) : t('library.src.deleteWhole')}</li>
          <li data-testid="v85-delete-refined">{t('library.src.deleteRefined', { count: deleteImpact.refined ?? 0 })}</li>
          <li data-testid="v85-delete-claims">{t('library.src.deleteClaims', { count: deleteImpact.claims ?? 0 })}</li>
          <li data-testid="v85-delete-concepts">{t('library.src.deleteConcepts', { count: deleteImpact.concepts ?? 0 })}</li>
        </ul>
        {copiesChanged && <p className="lerr" role="alert">{t('library.src.copiesChanged')}</p>}
        {copies.length > 0 && <MaybeCopies ask={t('library.src.copiesDelete', { count: copies.length })} copies={copies} same={same} onSame={setSame} />}
        <p>{t('library.src.deleteKeep')}</p>
      </div>}
    </Dialog>
    <Dialog open={askingOff} onClose={() => setAskingOff(false)} closeLabel={t('library.cancel')} title={t('library.src.turnOffTitle', { title: page.title })}
      footer={<>
        <Button variant="text" onClick={() => setAskingOff(false)}>{t('library.cancel')}</Button>
        <Button variant="primary" data-testid="v85-off-send" onClick={() => void turnOff()}>{t('library.src.turnOff')}</Button>
      </>}>
      {copiesChanged && <p className="lerr" role="alert">{t('library.src.copiesChanged')}</p>}
      {copiesInUse.length > 0 && <MaybeCopies ask={t('library.src.copiesOff', { count: copiesInUse.length })} copies={copiesInUse} same={same} onSame={setSame} />}
    </Dialog>
  </>
}

/** Sai cannot tell whether these are the same file as the one that leaves, so nothing is ticked for the person. */
function MaybeCopies({ ask, copies, same, onSame }: {
  ask: string
  copies: NonNullable<LibraryPage['maybe_copies']>
  same: string[]
  onSame: (ids: string[]) => void
}) {
  const { t, i18n } = useTranslation('saiShell')
  const asking = useId()
  const date = (iso: string | null) => new Date(iso ?? '').toLocaleDateString(i18n.language, { dateStyle: 'medium' })
  return (
    <div role="group" aria-labelledby={asking} data-testid="v85-maybe-copies">
      <p id={asking}>{ask}</p>
      {copies.map((c) => (
        <label key={c.id} className="tg">
          <Checkbox checked={same.includes(c.id)} onChange={(on) => onSame(on ? [...same, c.id] : same.filter((id) => id !== c.id))} />
          {c.imported_at ? t('library.src.copyRow', { title: c.title, date: date(c.imported_at) }) : c.title}
        </label>
      ))}
    </div>
  )
}

/** On an active source the standing grant, read when 整理成筆記 is pressed, starts the run at once or shows why it is paused. */
function useRefine(id: string | null, revision: number, reload: () => void, refresh: () => void, active: boolean) {
  const [open, setOpen] = useState(false)
  const [preview, setPreview] = useState<RefinePreview | null>(null)
  const [result, setResult] = useState<RefinedDocument | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // What 整理成筆記 had to read or send before it could show a panel failed; pressing it again is the retry.
  const [openFailed, setOpenFailed] = useState(false)
  const [agree, setAgree] = useState(false)
  const [override, setOverride] = useState(false)
  const [stopped, setStopped] = useState<string | null>(null)
  const [standing, setStanding] = useState<StandingState | null>(null)

  useEffect(() => {
    if (!id) return
    let live = true
    runtimeLibraryRefineGet(id).then((body) => {
      if (!live) return
      setPreview(body.preview)
      setResult(body.result)
    }, () => undefined)
    return () => { live = false }
  }, [id, revision])

  const flag: RefinedFlag = result ? { id: result.id, stale: Boolean(result.stale), as_is: result.mode === 'as_is' } : null
  const note = flag?.as_is ? null : result
  const originalOnly = !note && (preview?.mode === 'skipped' || Boolean(result && !result.stale))
  const send = (withOverride = override, covered = Boolean(standing), shown = preview) => {
    if (!id || !shown) return
    setBusy(true); setError(null); setStopped(null)
    void runtimeLibraryRefine(id, shown, withOverride, covered).then((doc) => {
      setBusy(false)
      if (doc.mode === 'skipped') {
        setPreview({ ...shown, mode: 'skipped', calls: 0, override_calls: shown.calls, rule: doc.rule, outline: doc.outline })
        setOverride(false)
        return
      }
      if (doc.ok === false) { setError(doc.error ?? 'failed'); return }
      setResult(doc); setOpen(false); refresh()
    }, (err) => {
      const code = err instanceof RuntimeHttpError ? String(err.code || 'failed') : 'failed'
      setBusy(false)
      // The grant went off, or does not cover this source: this run asks for its own consent.
      if (code === 'standing_off' || code === 'standing_uncovered') { setStanding(null); return }
      setError(code)
      // The consent goes with what it was given for, so the next one is asked on what the runtime would send now.
      if (code === 'consent_mismatch') {
        setAgree(false)
        void runtimeLibraryRefineGet(id).then((body) => setPreview(body.preview), () => undefined)
      }
      if (err instanceof RuntimeHttpError && code === 'standing_stopped') {
        setStopped(err.reason ?? 'other')
        window.dispatchEvent(new Event('sai:library'))
        // This run may be the one that paused the grant: then the paused line replaces the error.
        void runtimeStanding().then((now) => { if (now.on && now.paused) setStanding(now) }, () => undefined)
      }
    })
  }
  const openPanel = async () => {
    if (!id) return
    setAgree(false); setError(null); setOverride(false); setOpenFailed(false)
    let shown = preview
    let current = Boolean(flag && !flag.stale)
    if (!shown) {
      setBusy(true)
      const body = await runtimeLibraryRefineGet(id).catch(() => null)
      setBusy(false)
      if (!body) { setOpenFailed(true); return }
      shown = body.preview
      current = Boolean(body.result && !body.result.stale)
      setPreview(shown)
      setResult(body.result)
    }
    if (shown.mode === 'skipped' && !current) {
      setOpen(true)
      void runtimeLibraryRefine(id, shown).then(() => {
        window.dispatchEvent(new Event('sai:library'))
        reload()
      }, () => setOpenFailed(true))
      return
    }
    const now = active ? await runtimeStanding().catch(() => null) : null
    const covered = now?.on ? now : null
    setStanding(covered)
    setOpen(true)
    if (covered && !covered.paused && shown.mode !== 'skipped') send(false, true, shown)
  }
  return {
    isOpen: open, close: () => { setOpen(false); setOpenFailed(false) }, open: () => { void openPanel() }, openFailed, preview, flag, note, originalOnly, busy, error, stopped, agree, setAgree, override, standing,
    startOverride: () => {
      setOverride(true); setAgree(false); setError(null)
      if (standing && !standing.paused) send(true)
    },
    send: () => send(),
    removed: (now: RefinedDocument | null) => { setResult(now); refresh() },
  }
}

function RefinePanel({ refine, page, onKept }: { refine: ReturnType<typeof useRefine>; page: LibraryPage; onKept: () => void }) {
  const { t, i18n } = useTranslation('saiShell')
  const { preview, flag, note, override } = refine
  return <>
    {refine.openFailed && <Loading failed onRetry={refine.open} />}
    {refine.isOpen && preview && preview.mode === 'skipped' && !override && (
      <section className="lconsent" data-testid="v85-refine-skip">
        <h4>{t('library.src.refineSkipTitle')}</h4>
        <p>{t('library.src.refineSkipWhy', {
          headings: preview.rule?.headings ?? 0,
          tables: preview.rule?.tables ?? 0,
          chars: preview.rule?.chars ?? 0,
        })}</p>
        <h4>{t('library.src.outline')}</h4>
        <ol className="lrev" data-testid="v85-refine-outline">
          {(preview.outline ?? []).map((o) => <li key={o.segment_id} data-segment-id={o.segment_id}><span>{o.text}</span></li>)}
        </ol>
        {!refine.standing && <p>{t('library.src.refineOverrideNote')}</p>}
        {!(flag && !flag.stale) && <p>{t('library.src.keepAsIsNote')}</p>}
        <div className="opts">
          <Button data-testid="v85-refine-override"
            disabled={!preview.provider || !preview.windows}
            onClick={refine.startOverride}>{t('library.src.refineOverride')}</Button>
          <KeepAsIs sourceId={page.id} refined={flag} onDone={() => { refine.close(); onKept() }} />
          <Button variant="text" onClick={refine.close}>{t('library.cancel')}</Button>
        </div>
      </section>
    )}
    {refine.isOpen && refine.standing?.paused && (preview?.mode !== 'skipped' || override) && <StandingPaused problem={refine.standing.problem} />}
    {refine.isOpen && refine.standing && !refine.standing.paused && (refine.busy || refine.error) && (
      <div data-testid="v85-refine-standing">
        {refine.busy && <p className="why" role="status">{t('library.src.refineRunning')}</p>}
        {refine.error && <p className="lerr" role="alert">{refine.error === 'standing_stopped'
          ? autoGrowthReason(t, i18n.language, { reason: refine.stopped ?? 'other', until: null })
          : t(`library.src.refineError.${refine.error}`, { defaultValue: t('library.src.refineFailed') })}</p>}
      </div>
    )}
    {refine.isOpen && !refine.standing && preview && (preview.mode !== 'skipped' || override) && (
      <div className="lconsent" data-testid="v85-refine-consent">
        <small>{whereTo(preview.local)}</small>
        <p>{t('library.src.refineConsent', {
          title: preview.title || page.title,
          provider: providerName(preview.provider, undefined, preview.model, preview.local) || '—',
          chain: (preview.chain || []).map(modelName).filter(Boolean).join(t('library.listSep')) || modelName(preview.model) || '—',
          calls: override ? preview.override_calls ?? preview.calls : preview.calls,
        })}</p>
        <label className="tg">
          <Checkbox checked={refine.agree} onChange={refine.setAgree} data-testid="v85-refine-agree" />
          {t('library.src.refineAgree')}
        </label>
        {refine.error && <p className="lerr" role="alert">{t(`library.src.refineError.${refine.error}`, { defaultValue: t('library.src.refineFailed') })}</p>}
        <div className="opts">
          <Button variant="primary" data-testid="v85-refine-send"
            disabled={!refine.agree || refine.busy || !(override ? preview.provider && preview.windows : preview.ok)}
            onClick={refine.send}>{t('library.src.refineSend')}</Button>
          <Button variant="text" onClick={refine.close} disabled={refine.busy}>{t('library.cancel')}</Button>
        </div>
      </div>
    )}
    {note?.stale && (
      <div className="lstale" data-testid="v85-refined-stale">
        <p role="status">{t('library.src.refineStale')}</p>
        <div className="opts">
          <Button data-testid="v85-refined-again" disabled={refine.busy} onClick={refine.open}>{t('library.src.reRefine')}</Button>
          <RemoveRefined id={note.id} onRemoved={refine.removed} />
        </div>
      </div>
    )}
    {note?.partial && <p className="why" role="status">{t('library.src.refinePartial')}</p>}
  </>
}
